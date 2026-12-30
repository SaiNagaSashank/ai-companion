import { type FormEvent, useEffect, useRef, useState } from "react";

export function RenameChatDialog({ title, busy, onCancel, onSave }: {
  title: string;
  busy: boolean;
  onCancel: () => void;
  onSave: (title: string) => Promise<string | null>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(title);
  const [error, setError] = useState("");

  useEffect(() => {
    const current = dialog.current;
    current?.showModal();
    return () => current?.close();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const cleaned = draft.trim();
    if (!cleaned || cleaned === title || busy) return;
    setError((await onSave(cleaned)) || "");
  }

  return (
    <dialog className="chat-rename-dialog" ref={dialog} aria-labelledby="chat-rename-heading" onCancel={(event) => {
      event.preventDefault();
      if (!busy) onCancel();
    }}>
      <form onSubmit={submit}>
        <h2 id="chat-rename-heading">Rename chat</h2>
        <label htmlFor="chat-rename-title">Chat title</label>
        <input id="chat-rename-title" autoFocus value={draft} maxLength={120} disabled={busy} required onChange={(event) => setDraft(event.target.value)} />
        {error && <p className="chat-edit-error" role="alert">{error}</p>}
        <div className="chat-dialog-actions">
          <button type="button" className="secondary-btn" onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="submit" className="primary-btn" disabled={busy || !draft.trim() || draft.trim() === title}>{busy ? "Saving…" : "Rename"}</button>
        </div>
      </form>
    </dialog>
  );
}
