import { useCallback, useEffect, useRef, useState } from "react";
import {
  directoryPicker, fileTypes, isSupported, loadFolder, saveFolder, scanFolder,
  type FolderConnection, type FolderFile,
} from "./sourceFolders";

type ProvenanceItem = {
  document_id: string;
  filename: string;
  cognee_processed: boolean | null;
};

type UploadResult = {
  files: unknown[];
  indexed: number;
  skipped_duplicates: number;
  cognee_error: string | null;
};

const batchSize = 10;
const maxBytes = 25 * 1024 * 1024;
const syncInterval = 30_000;

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error ? reason.message : fallback;
}

async function uploadBatch(accountId: string, files: File[], signal: AbortSignal): Promise<UploadResult> {
  const body = new FormData();
  for (const file of files) body.append("files", file);
  const options: RequestInit = {
    method: "POST", credentials: "include", body, signal,
    headers: { "X-Source-Account": accountId },
  };
  let response = await fetch("/api/sources/ingest-folder", options);
  if (response.status === 401) {
    const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", signal });
    if (refreshed.ok) response = await fetch("/api/sources/ingest-folder", options);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Upload failed.");
  return data;
}

export function DataSourcesView({
  accountId, visible, onChange,
}: { accountId: string; visible: boolean; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(!directoryPicker);
  const [folder, setFolder] = useState<FolderConnection>();
  const [permission, setPermission] = useState<PermissionState>("prompt");
  const [previewName, setPreviewName] = useState("");
  const [files, setFiles] = useState<FolderFile[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [revision, setRevision] = useState(0);
  const [provenance, setProvenance] = useState<ProvenanceItem[]>([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [syncError, setSyncError] = useState("");
  const uploadInput = useRef<HTMLInputElement>(null);
  const working = useRef(false);
  const [deleting, setDeleting] = useState<Set<string>>(() => new Set());
  const lifetime = useRef<AbortController | null>(null);
  const onChangeRef = useRef(onChange);
  useEffect(() => { onChangeRef.current = onChange; }, [onChange]);

  const notifyUpload = useCallback(() => {
    setRevision((value) => value + 1);
    onChangeRef.current();
  }, []);

  const updatePreview = useCallback((entries: FolderFile[]) => {
    setFiles(entries);
    const paths = new Set(entries.map((entry) => entry.path));
    setSelected((current) => new Set([...current].filter((path) => paths.has(path))));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    if (directoryPicker) {
      void (async () => {
        try {
          const saved = await loadFolder(accountId);
          const access = saved ? await saved.handle.queryPermission({ mode: "read" }) : "prompt";
          if (controller.signal.aborted) return;
          setFolder(saved);
          setPermission(access);
        } catch {
          if (!controller.signal.aborted) setError("Could not restore the saved folder connection.");
        } finally {
          if (!controller.signal.aborted) setReady(true);
        }
      })();
    }
    return () => controller.abort();
  }, [accountId]);

  useEffect(() => {
    if (!visible) return;
    const controller = new AbortController();
    void fetch("/api/sources/provenance", { credentials: "include", signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Could not load uploaded files.");
        const entries: ProvenanceItem[] = await response.json();
        if (!controller.signal.aborted) setProvenance(entries);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Could not load uploaded files.");
      });
    return () => controller.abort();
  }, [revision, visible]);

  const run = useCallback(async (operation: (signal: AbortSignal) => Promise<void>, automatic = false) => {
    const signal = lifetime.current?.signal;
    if (working.current || !signal || signal.aborted) return;
    working.current = true;
    setBusy(true);
    if (!automatic) {
      setError("");
      setStatus("");
    }
    try {
      await operation(signal);
    } catch (reason) {
      if (!signal.aborted && !(reason instanceof DOMException && reason.name === "AbortError")) {
        (automatic ? setSyncError : setError)(errorMessage(reason, "Could not access or upload the selected files."));
      }
    } finally {
      working.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }, []);

  const scan = useCallback(async (saved: FolderConnection, signal: AbortSignal) => {
    const access = await saved.handle.queryPermission({ mode: "read" });
    signal.throwIfAborted();
    setPermission(access);
    if (access !== "granted") return;
    const entries = await scanFolder(saved.handle);
    signal.throwIfAborted();
    updatePreview(entries);
    return entries;
  }, [updatePreview]);

  const sync = useCallback(() => {
    if (!folder?.autoSync) return;
    void run(async (signal) => {
      await navigator.locks.request(`companion-folder-${accountId}`, { ifAvailable: true }, async (lock) => {
        if (!lock) return;
        signal.throwIfAborted();
        const saved = await loadFolder(accountId);
        if (!saved?.autoSync || saved.id !== folder.id) return;
        const entries = await scan(saved, signal);
        if (!entries) return;
        const seen = new Set(saved.seenPaths);
        const newEntries = entries.filter(({ path }) => !seen.has(path));
        let failed = false;
        let invalid = false;
        let submitted = 0;
        try {
          for (let start = 0; start < newEntries.length; start += batchSize) {
            const latest = await loadFolder(accountId);
            if (!latest?.autoSync || latest.id !== saved.id) return;
            const batch = await Promise.all(newEntries.slice(start, start + batchSize).map(async (entry) => ({
              path: entry.path,
              file: await (entry.file as FileSystemFileHandle).getFile().catch((reason: unknown) => {
                if (reason instanceof DOMException && reason.name === "NotFoundError") return undefined;
                throw reason;
              }),
            })));
            const valid = batch.filter((entry): entry is { path: string; file: File } =>
              Boolean(entry.file && entry.file.size > 0 && entry.file.size <= maxBytes));
            invalid ||= batch.some(({ file }) => Boolean(file && (!file.size || file.size > maxBytes)));
            if (!valid.length) continue;
            const result = await uploadBatch(accountId, valid.map(({ file }) => file), signal);
            submitted += valid.length;
            if (result.cognee_error) {
              failed = true;
              continue;
            }
            for (const entry of valid) seen.add(entry.path);
            await saveFolder(accountId, { ...saved, seenPaths: [...seen] });
          }
          if (submitted) setStatus(`Autosync checked ${submitted} new ${submitted === 1 ? "file" : "files"}.`);
          setSyncError(failed ? "Some files still need indexing. Autosync will retry."
            : invalid ? "Autosync is waiting for files to be nonempty and at most 25 MiB." : "");
        } finally {
          if (submitted && !signal.aborted) notifyUpload();
        }
      });
    }, true);
  }, [accountId, folder, notifyUpload, run, scan]);

  useEffect(() => {
    if (!folder?.autoSync) return;
    sync();
    const timer = window.setInterval(sync, syncInterval);
    window.addEventListener("focus", sync);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", sync);
    };
  }, [folder?.autoSync, sync]);

  useEffect(() => {
    if (visible && folder && !folder.autoSync) {
      void run(async (signal) => { await scan(folder, signal); });
    }
  }, [folder, run, scan, visible]);

  function connect() {
    const picker = directoryPicker;
    if (!picker) return;
    void run(async (signal) => {
      const handle = await picker({ mode: "read" });
      const entries = await scanFolder(handle);
      signal.throwIfAborted();
      const connection = { id: crypto.randomUUID(), handle, autoSync: false, seenPaths: [] };
      await navigator.locks.request(`companion-folder-${accountId}`, { signal }, () => saveFolder(accountId, connection));
      setSelected(new Set());
      updatePreview(entries);
      setFolder(connection);
      setPermission("granted");
      setSyncError("");
    });
  }

  function resume() {
    if (!folder) return;
    void run(async (signal) => {
      const access = await folder.handle.requestPermission({ mode: "read" });
      setPermission(access);
      if (access === "granted") await scan(folder, signal);
    });
  }

  function toggleAutoSync(enabled: boolean) {
    if (!folder) return;
    void run(async (signal) => {
      await navigator.locks.request(`companion-folder-${accountId}`, { signal }, async () => {
        const saved = await loadFolder(accountId);
        if (saved?.id !== folder.id) throw new Error("The folder changed in another tab. Reload Data Sources.");
        const current = enabled ? await scan(saved, signal) : undefined;
        if (enabled && !current) return;
        const connection = {
          ...saved,
          autoSync: enabled,
          seenPaths: current ? current.map(({ path }) => path) : saved.seenPaths,
        };
        await saveFolder(accountId, connection);
        setFolder(connection);
        setSyncError("");
      });
    });
  }

  function disconnect() {
    void run(async (signal) => {
      await navigator.locks.request(`companion-folder-${accountId}`, { signal }, () => saveFolder(accountId, undefined));
      setFolder(undefined);
      setPermission("prompt");
      setFiles([]);
      setSelected(new Set());
      setSyncError("");
    });
  }

  function upload(entries: FolderFile[]) {
    if (!entries.length) return;
    void run(async (signal) => {
      let stored = 0;
      let indexed = 0;
      let reused = 0;
      let attempted = false;
      const issues = new Set<string>();
      const finished = new Set<string>();
      try {
        for (let start = 0; start < entries.length; start += batchSize) {
          signal.throwIfAborted();
          const batch = await Promise.all(entries.slice(start, start + batchSize).map(async (entry) => {
            try {
              const file = entry.file instanceof File ? entry.file : await entry.file.getFile();
              if (file.size > 0 && file.size <= maxBytes) return { file, path: entry.path };
              issues.add("Empty files and files over 25 MiB were skipped.");
            } catch {
              issues.add("Some files could not be read. Refresh the folder and retry.");
            }
            return undefined;
          }));
          const readable = batch.filter((item) => item !== undefined);
          if (!readable.length) continue;
          setStatus(`Processing ${Math.min(start + batchSize, entries.length)} of ${entries.length} files…`);
          attempted = true;
          const result = await uploadBatch(accountId, readable.map(({ file }) => file), signal);
          stored += result.files.length;
          indexed += result.indexed;
          reused += result.skipped_duplicates;
          if (result.cognee_error) issues.add(result.cognee_error);
          else readable.forEach(({ path }) => finished.add(path));
        }
      } catch (reason) {
        issues.add(errorMessage(reason, "Upload failed."));
      } finally {
        if (!signal.aborted) {
          setStatus(attempted ? `${stored} new originals · ${indexed} indexed · ${reused} existing originals reused` : "");
          setError([...issues].join(" "));
          setSelected((value) => new Set([...value].filter((path) => !finished.has(path))));
          if (attempted) notifyUpload();
        }
      }
    });
  }

  async function deleteDoc(doc: ProvenanceItem) {
    if (deleting.has(doc.document_id) || !window.confirm(`Delete the original “${doc.filename}” from Library? Indexed content stays searchable.`)) return;
    const accountSignal = lifetime.current?.signal;
    if (!accountSignal || accountSignal.aborted) return;
    const signal = AbortSignal.any([accountSignal, AbortSignal.timeout(30_000)]);
    setDeleting((current) => new Set(current).add(doc.document_id));
    setError("");
    try {
      const remove = () => fetch(`/api/sources/documents/${doc.document_id}?confirm=true`, {
        method: "DELETE", credentials: "include", signal, headers: { "X-Source-Account": accountId },
      });
      let response = await remove();
      if (response.status === 401) {
        const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", signal });
        if (refreshed.ok) response = await remove();
      }
      if (accountSignal.aborted) return;
      if (!response.ok && response.status !== 404) {
        const { detail } = await response.json().catch(() => ({}));
        throw new Error(typeof detail === "string" ? detail : "Could not delete the original.");
      }
      setProvenance((current) => current.filter((item) => item.document_id !== doc.document_id));
      setStatus(`Deleted “${doc.filename}”.`);
      notifyUpload();
    } catch (reason) {
      if (!accountSignal.aborted) {
        setError(reason instanceof Error ? reason.message : "Could not delete the original.");
        notifyUpload();
      }
    } finally {
      if (!accountSignal.aborted) setDeleting((current) => {
        const next = new Set(current);
        next.delete(doc.document_id);
        return next;
      });
    }
  }

  if (!visible) return null;

  const name = folder?.handle.name ?? previewName;
  const showPreview = name && (!folder || permission === "granted");
  return (
    <div className="panel-scroll">
      <div className="panel-page">
        <div className="panel-header-block"><h1>Data Sources</h1></div>
        {status && <div className="panel-banner success" role="status">{status}</div>}
        {error && <div className="panel-banner error" role="alert">{error}</div>}
        <section className="panel-card">
          <h2>Upload individual files</h2>
          <p className="muted-text">Files are saved to Library and indexed for chat. Identical files reuse the existing upload.</p>
          <input ref={uploadInput} type="file" hidden accept={fileTypes} multiple disabled={busy} onChange={(event) => {
            const entries = Array.from(event.target.files ?? []).filter((file) => isSupported(file.name));
            event.target.value = "";
            if (entries.length) upload(entries.map((file) => ({ path: file.name, file })));
            else setError("No supported files were selected.");
          }} />
          <div className="panel-actions">
            <button type="button" className="primary-btn source-upload-button" disabled={busy}
              onClick={() => uploadInput.current?.click()}>
              <span aria-hidden="true">+</span>
              Choose files
            </button>
          </div>
        </section>
        <section className="panel-card">
          <div className="source-heading">
            <h2>Folder connection</h2>
            {directoryPicker && <button type="button" className="secondary-btn" disabled={!ready || busy} onClick={connect}>
              {folder ? "Change folder" : "Connect folder"}
            </button>}
          </div>
          {!directoryPicker && <>
            <p className="muted-text">This browser can preview a folder for manual uploads. Saved connections and autosync require a browser with folder access.</p>
            <input type="file" aria-label="Choose folder" {...{ webkitdirectory: "" }} multiple disabled={busy} onChange={(event) => {
              const entries = Array.from(event.target.files ?? []);
              event.target.value = "";
              if (!entries.length) return;
              setPreviewName(entries[0].webkitRelativePath.split("/")[0]);
              setSelected(new Set());
              updatePreview(entries.filter((file) => isSupported(file.name)).map((file) => ({
                path: file.webkitRelativePath.split("/").slice(1).join("/"), file,
              })));
            }} />
          </>}
          {directoryPicker && !folder && <p className="muted-text">Choose a folder to preview supported files and select what to upload.</p>}
          {folder && <>
            <div className="source-heading">
              <strong className="source-path">{name}</strong>
              <div className="panel-actions">
                {permission !== "granted" ? (
                  <button type="button" className="primary-btn" disabled={busy} onClick={resume}>Restore folder access</button>
                ) : (
                  <button type="button" className="secondary-btn" disabled={busy} onClick={() => {
                    if (folder.autoSync) sync();
                    else void run(async (signal) => { await scan(folder, signal); });
                  }}>{folder.autoSync ? "Sync now" : "Refresh files"}</button>
                )}
                <button type="button" className="secondary-btn" disabled={busy} onClick={disconnect}>Disconnect</button>
              </div>
            </div>
            <label className="source-check">
              <input type="checkbox" checked={folder.autoSync} disabled={busy || (!folder.autoSync && permission !== "granted")}
                onChange={(event) => toggleAutoSync(event.target.checked)} />
              Autosync new files
            </label>
            <p className="muted-text">Autosync checks for new files every 30 seconds while Companion is open. Choose existing files below.</p>
            {folder.autoSync && permission !== "granted" && <p className="muted-text">Autosync is paused until folder access is restored.</p>}
            {syncError && <div className="panel-banner error" role="alert">{syncError}</div>}
          </>}
          {showPreview && (
            <div className="source-preview">
              <div className="source-heading">
                <h3>{folder ? "Available files" : name} ({files.length})</h3>
                {!!files.length && <button type="button" className="secondary-btn small" disabled={busy}
                  onClick={() => setSelected(selected.size === files.length ? new Set() : new Set(files.map(({ path }) => path)))}>
                  {selected.size === files.length ? "Clear selection" : "Select all"}
                </button>}
              </div>
              {files.length ? <ul className="compact-list source-files">
                {files.map(({ path }) => (
                  <li key={path} className="list-row">
                    <label className="source-check">
                      <input type="checkbox" disabled={busy} checked={selected.has(path)} onChange={(event) => {
                        const checked = event.target.checked;
                        setSelected((current) => {
                          const next = new Set(current);
                          if (checked) next.add(path);
                          else next.delete(path);
                          return next;
                        });
                      }} />
                      <span className="source-path">{path}</span>
                    </label>
                  </li>
                ))}
              </ul> : <p className="muted-text">No supported files found.</p>}
              <button type="button" className="primary-btn" disabled={busy || !selected.size}
                onClick={() => upload(files.filter(({ path }) => selected.has(path)))}>
                Upload selected ({selected.size})
              </button>
            </div>
          )}
        </section>
        <section className="panel-card">
          <h2>Uploaded sources ({provenance.length})</h2>
          {provenance.length ? (
            <ul className="compact-list">
              {provenance.map((item) => (
                <li key={item.document_id} className="list-row">
                  <div>
                    <strong>{item.filename}</strong>
                    <div className="small-meta">{item.cognee_processed === null ? "Stored · indexing status unknown"
                      : item.cognee_processed ? "Indexed" : "Stored · indexing pending"}</div>
                  </div>
                  <button className="danger-btn small" type="button" disabled={deleting.has(item.document_id)} onClick={() => void deleteDoc(item)}>
                    {deleting.has(item.document_id) ? "Deleting…" : "Delete original"}
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="muted-text">No uploaded files yet.</p>}
        </section>
      </div>
    </div>
  );
}
