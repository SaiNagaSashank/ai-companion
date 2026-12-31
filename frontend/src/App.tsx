import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { AssistantMarkdown } from "./components/AssistantMarkdown";
import { DataSourcesView } from "./components/DataSourcesView";
import { MemoryExplorer, type MemoryOverview } from "./components/MemoryExplorer";
import { RenameChatDialog } from "./components/RenameChatDialog";
import { maskChatSecrets } from "./secretMasking";

type AppView = "chat" | "memory" | "sources";

type ChatStatus = {
  llm_configured: boolean;
};

type Message = {
  role: "user" | "assistant";
  text: string;
  failed?: boolean;
  attachments?: string[];
  turn_id?: string | null;
  can_rate?: boolean;
  memory_node_ids?: string[];
  feedback_score?: number;
};

type ChatResponse = {
  reply: string;
  session_id: string;
  history_saved?: boolean;
  session_memory_saved?: boolean;
  memory_update_queued?: boolean;
  turn_id?: string | null;
  can_rate?: boolean;
  user_message?: string;
};

function AnswerFeedback({ sessionId, turnId, initialScore }: {
  sessionId: string; turnId: string; initialScore?: number;
}) {
  const [score, setScore] = useState(initialScore);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function rate(value: 1 | 5) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`/api/conversations/${sessionId}/turns/${turnId}/rating`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ score: value }),
      });
      if (!response.ok) throw new Error(await getErrorMessage(response, "Could not save feedback."));
      setScore(value);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save feedback.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="answer-feedback" aria-label="Memory feedback">
      {score === undefined ? <>
        <button className="chat-edit-button" type="button" disabled={busy} onClick={() => void rate(5)}>Helpful</button>
        <button className="chat-edit-button" type="button" disabled={busy} onClick={() => void rate(1)}>Not helpful</button>
      </> : <span role="status">Feedback saved</span>}
      {error && <span className="message-text failed" role="alert">{error}</span>}
    </div>
  );
}

type AuthUser = { id: string; email: string };
type ConversationSummary = {
  session_id: string;
  title: string;
  updated_at: string | null;
  message_count: number;
};
type StoredConversation = { session_id: string; messages: Message[] };
type StoredDocument = { id: string; filename: string; size: number; uploaded_at: string | null };
type UploadResponse = {
  status: string;
  files: StoredDocument[];
  cognee_processed?: boolean;
  cognee_error?: string | null;
};

async function getErrorMessage(response: Response, fallback: string): Promise<string> {
  const payload = (await response.json().catch(() => ({}))) as { detail?: unknown };
  if (typeof payload.detail === "string") return payload.detail;
  if (Array.isArray(payload.detail)) {
    const messages = payload.detail
      .map((item) => (typeof item === "object" && item !== null && "msg" in item ? String(item.msg) : ""))
      .filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return fallback;
}

function AuthScreen({ apiOnline, onAuthenticated }: { apiOnline: boolean; onAuthenticated: (user: AuthUser) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !apiOnline) return;
    setBusy(true);
    setError("");
    const normalizedEmail = email.trim().toLowerCase();

    try {
      if (mode === "register") {
        const registration = await fetch("/api/auth/register", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: normalizedEmail, password }),
        });
        if (!registration.ok) throw new Error(await getErrorMessage(registration, "Could not create the account."));
      }

      const login = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ username: normalizedEmail, password }),
      });
      if (!login.ok) throw new Error(await getErrorMessage(login, "Email or password was not accepted."));

      const currentUser = await fetch("/api/account", { credentials: "include" });
      if (!currentUser.ok) throw new Error("Login succeeded, but the account session could not be read.");
      onAuthenticated((await currentUser.json()) as AuthUser);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not sign in. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-shell">
      <a className="brand auth-brand" href="/" aria-label="Companion home">
        <span className="brand-mark" aria-hidden="true">c</span><span>companion</span>
      </a>
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="auth-emblem" aria-hidden="true">c</div>
        <p className="welcome-kicker">YOUR PRIVATE SPACE</p>
        <h1 id="auth-title">{mode === "login" ? "Welcome back." : "Make it yours."}</h1>
        <p className="auth-intro">{mode === "login" ? "Sign in to continue with your companion." : "Create an account for a private companion space."}</p>
        <form className="auth-form" onSubmit={submit}>
          <label htmlFor="auth-email">Email</label>
          <input id="auth-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required maxLength={254} disabled={busy} />
          <label htmlFor="auth-password">Password</label>
          <input id="auth-password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} required minLength={8} maxLength={256} disabled={busy} />
          {error && <p className="auth-error" role="alert">{error}</p>}
          {!apiOnline && <p className="auth-offline" role="status">The local API is offline. Start the backend, then try again.</p>}
          <button className="auth-submit" type="submit" disabled={busy || !apiOnline}>
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
        <p className="auth-switch">
          {mode === "login" ? "New to your companion?" : "Already have an account?"}{" "}
          <button type="button" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }}>
            {mode === "login" ? "Create an account" : "Sign in"}
          </button>
        </p>
      </section>
      <p className="auth-footnote">Your account and knowledge are scoped to you.</p>
    </main>
  );
}

const starterPrompts = [
  "Help me sort through today",
  "I have a lot on my mind",
  "Help me make a small plan",
];

function formatFileSize(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export default function App() {
  const [chatStatus, setChatStatus] = useState<ChatStatus | null>(null);
  const [statusChecked, setStatusChecked] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [loadedSessionKey, setLoadedSessionKey] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [documents, setDocuments] = useState<StoredDocument[]>([]);
  const [sidebarNotice, setSidebarNotice] = useState("");
  const [libraryOpen, setLibraryOpen] = useState<"browse" | "attach" | false>(false);
  const [loadingConversationId, setLoadingConversationId] = useState<string | null>(null);
  const [chatMenu, setChatMenu] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<ConversationSummary | null>(null);
  const [editing, setEditing] = useState<{ index: number; text: string } | null>(null);
  const [uploading, setUploading] = useState(false);
  const [activityLabel, setActivityLabel] = useState("");
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [pendingLibraryFiles, setPendingLibraryFiles] = useState<StoredDocument[]>([]);
  const pendingAttachmentCount = pendingFiles.length + pendingLibraryFiles.length;
  const [activeView, setActiveView] = useState<AppView>("chat");
  const [overview, setOverview] = useState<MemoryOverview | null>(null);
  const [memoryError, setMemoryError] = useState("");
  const [memoryRevision, setMemoryRevision] = useState(0);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const endOfMessagesRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/chat/status", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Backend unavailable");
        setChatStatus((await response.json()) as ChatStatus);
        setStatusChecked(true);
      })
      .catch((reason: unknown) => {
        if (reason instanceof Error && reason.name !== "AbortError") {
          setChatStatus(null);
          setStatusChecked(true);
        }
      });
    fetch("/api/account", { signal: controller.signal, credentials: "include" })
      .then(async (response) => {
        if (response.status === 401) {
          const refreshed = await fetch("/api/auth/refresh", {
            method: "POST",
            signal: controller.signal,
            credentials: "include",
          });
          if (refreshed.ok) response = await fetch("/api/account", { signal: controller.signal, credentials: "include" });
        }
        if (response.ok) setUser((await response.json()) as AuthUser);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!controller.signal.aborted) setAuthChecked(true);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!authChecked || !user) {
      setLoadedSessionKey(null);
      return;
    }
    const key = `companion.session.${user.email.trim().toLowerCase()}`;
    const saved = window.localStorage.getItem(key);
    setSessionId(saved);
    setLoadedSessionKey(key);
    if (!saved) return;
    const controller = new AbortController();
    setLoadingConversationId(saved);
    void fetch(`/api/conversations/${saved}`, { credentials: "include", signal: controller.signal })
      .then(async (response) => {
        if (response.status === 404 || response.status === 422) {
          setSessionId(null);
          return;
        }
        if (!response.ok) throw new Error("Could not restore your last conversation.");
        const record = (await response.json()) as StoredConversation;
        setMessages(record.messages);
      })
      .catch(() => {
        if (!controller.signal.aborted) setSidebarNotice("Could not restore your last conversation.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingConversationId(null);
      });
    return () => controller.abort();
  }, [authChecked, user?.email]);

  useEffect(() => {
    if (!user || !loadedSessionKey) return;
    const expectedKey = `companion.session.${user.email.trim().toLowerCase()}`;
    if (loadedSessionKey !== expectedKey) return;
    if (sessionId) window.localStorage.setItem(expectedKey, sessionId);
    else window.localStorage.removeItem(expectedKey);
  }, [loadedSessionKey, sessionId, user?.email]);

  useEffect(() => {
    setConversations([]);
    setDocuments([]);
    setSidebarNotice("");
    if (!authChecked || !user) return;
    const controller = new AbortController();
    Promise.all([
      fetch("/api/conversations", { credentials: "include", signal: controller.signal }),
      fetch("/api/documents", { credentials: "include", signal: controller.signal }),
    ])
      .then(async ([historyResponse, documentsResponse]) => {
        if (!historyResponse.ok || !documentsResponse.ok) throw new Error("SeaweedFS is unavailable.");
        setConversations((await historyResponse.json()) as ConversationSummary[]);
        setDocuments((await documentsResponse.json()) as StoredDocument[]);
        setSidebarNotice("");
      })
      .catch((reason: unknown) => {
        if (reason instanceof Error && reason.name !== "AbortError") {
          setSidebarNotice("History and files are unavailable. Check SeaweedFS.");
        }
      });
    return () => controller.abort();
  }, [authChecked, user?.email]);

  useEffect(() => {
    if (!user || sending) return;
    const controller = new AbortController();
    const overviewUrl = sessionId ? `/api/memory/overview?session_id=${encodeURIComponent(sessionId)}` : "/api/memory/overview";
    let nextRefresh: number | undefined;
    setMemoryError("");

    async function loadOverview() {
      try {
        let response = await fetch(overviewUrl, { credentials: "include", signal: controller.signal });
        if (response.status === 401) {
          const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", signal: controller.signal });
          if (refreshed.ok) response = await fetch(overviewUrl, { credentials: "include", signal: controller.signal });
        }
        if (!response.ok) throw new Error("Could not load stored memory.");
        const result = (await response.json()) as MemoryOverview;
        if (controller.signal.aborted) return;
        setOverview(result);
        if (result.pending_updates > 0 || activeView === "memory") {
          nextRefresh = window.setTimeout(() => void loadOverview(), result.pending_updates > 0 ? 5000 : 30000);
        }
      } catch {
        if (!controller.signal.aborted) setMemoryError("Could not load stored memory.");
      }
    }

    void loadOverview();
    return () => {
      controller.abort();
      window.clearTimeout(nextRefresh);
    };
  }, [user, sending, sessionId, memoryRevision, activeView]);

  useEffect(() => {
    endOfMessagesRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  useEffect(() => {
    if (!chatMenu) return;
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Element && !event.target.closest(".chat-history-actions")) setChatMenu(null);
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setChatMenu(null);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [chatMenu]);

  const apiOnline = chatStatus !== null;
  const modelReady = Boolean(apiOnline && chatStatus?.llm_configured);
  const connectionLabel = !statusChecked
    ? "Connecting to your local API"
    : !apiOnline
      ? "Backend is offline"
      : modelReady
        ? "Ready when you are"
        : "Add your Bedrock model settings to start chatting";

  if (!authChecked) {
    return <main className="auth-shell auth-loading"><div className="auth-emblem" aria-hidden="true">c</div><p>Opening your private space…</p></main>;
  }
  if (!user) return <AuthScreen apiOnline={Boolean(apiOnline)} onAuthenticated={setUser} />;

  const currentSessionTokens = sessionId === null ? 0
    : overview?.current_session_id === sessionId && !memoryError ? overview.tokens.current_session ?? null : null;
  const totalMemoryTokens = overview && !memoryError ? overview.tokens.session + overview.tokens.permanent : null;

  async function refreshSidebar() {
    const [historyResponse, documentsResponse] = await Promise.all([
      fetch("/api/conversations", { credentials: "include" }),
      fetch("/api/documents", { credentials: "include" }),
    ]);
    if (!historyResponse.ok || !documentsResponse.ok) throw new Error("SeaweedFS is unavailable.");
    setConversations((await historyResponse.json()) as ConversationSummary[]);
    setDocuments((await documentsResponse.json()) as StoredDocument[]);
    setSidebarNotice("");
  }

  async function openConversation(id: string, editLatest = false) {
    if (sending || loadingConversationId) return;
    setLoadingConversationId(id);
    setSidebarNotice("");
    try {
      const response = await fetch(`/api/conversations/${id}`, { credentials: "include" });
      if (!response.ok) throw new Error(await getErrorMessage(response, "Could not open this conversation."));
      const record = (await response.json()) as StoredConversation;
      if (record.session_id !== sessionId) void endCurrentSession();
      setSessionId(record.session_id);
      setMessages(record.messages);
      setPendingFiles([]);
      setPendingLibraryFiles([]);
      setDraft("");
      const lastUser = editLatest ? record.messages.map((item) => item.role).lastIndexOf("user") : -1;
      setEditing(lastUser < 0 ? null : { index: lastUser, text: record.messages[lastUser].text });
      setActiveView("chat");
    } catch (reason: unknown) {
      setSidebarNotice(reason instanceof Error ? reason.message : "Could not open this conversation.");
    } finally {
      setLoadingConversationId(null);
    }
  }

  async function endCurrentSession() {
    if (!sessionId) return;
    await fetch(`/api/conversations/${sessionId}/end`, {
      method: "POST", credentials: "include", keepalive: true, signal: AbortSignal.timeout(3000),
    }).catch(() => undefined);
  }

  async function renameChat(conversation: ConversationSummary, title: string): Promise<string | null> {
    setLoadingConversationId(conversation.session_id);
    try {
      const response = await fetch(`/api/conversations/${conversation.session_id}`, {
        method: "PATCH", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });
      if (!response.ok) throw new Error(await getErrorMessage(response, "Could not rename this chat."));
      const updated = (await response.json()) as ConversationSummary;
      setConversations((current) => [updated, ...current.filter((item) => item.session_id !== updated.session_id)]);
      setRenaming(null);
      return null;
    } catch (reason) {
      return reason instanceof Error ? reason.message : "Could not rename this chat.";
    } finally {
      setLoadingConversationId(null);
    }
  }

  async function deleteChat(conversation: ConversationSummary) {
    setChatMenu(null);
    if (!window.confirm(`Delete “${conversation.title}” from chat history? Saved memories will be kept.`)) return;
    setLoadingConversationId(conversation.session_id);
    setSidebarNotice("");
    try {
      const response = await fetch(`/api/conversations/${conversation.session_id}?confirm=true`, {
        method: "DELETE", credentials: "include",
      });
      if (!response.ok && response.status !== 404) {
        throw new Error(await getErrorMessage(response, "Could not delete this chat."));
      }
      setConversations((current) => current.filter((item) => item.session_id !== conversation.session_id));
      if (sessionId === conversation.session_id) resetChat();
    } catch (reason) {
      setSidebarNotice(reason instanceof Error ? reason.message : "Could not delete this chat.");
    } finally {
      setLoadingConversationId(null);
    }
  }

  async function saveMessageEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing || !sessionId || sending || loadingConversationId || !modelReady) return;
    const original = messages[editing.index];
    const editedText = maskChatSecrets(editing.text.trim());
    if (!original || !editedText || original.text === editedText) return;
    setEditing({ ...editing, text: editedText });
    setSending(true);
    setActivityLabel("Regenerating reply…");
    setSidebarNotice("");
    try {
      const response = await fetch(`/api/conversations/${sessionId}/edit`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ index: editing.index, original: maskChatSecrets(original.text), message: editedText }),
      });
      if (!response.ok) {
        if (response.headers.get("X-Conversation-Id")) {
          const saved = await fetch(`/api/conversations/${sessionId}`, { credentials: "include" });
          if (saved.ok) {
            setMessages(((await saved.json()) as StoredConversation).messages);
            setEditing(null);
          }
        }
        throw new Error(await getErrorMessage(response, "Could not edit this message."));
      }
      const result = (await response.json()) as ChatResponse & { conversation: StoredConversation | null };
      if (result.conversation && result.history_saved) setMessages(result.conversation.messages);
      else setMessages([...messages.slice(0, editing.index), { ...original, text: result.user_message ?? editedText }, {
        role: "assistant", text: result.reply, turn_id: result.turn_id, can_rate: result.can_rate,
      }]);
      setEditing(null);
      await refreshSidebar().catch(() => undefined);
      if (result.history_saved === false) setSidebarNotice("The new reply could not be saved to chat history.");
      else if (result.memory_update_queued === false) setSidebarNotice("Could not queue the permanent memory update.");
    } catch (reason) {
      setSidebarNotice(reason instanceof Error ? reason.message : "Could not edit this message.");
    } finally {
      setSending(false);
      setActivityLabel("");
    }
  }

  function stageSelectedFiles(files: FileList | null) {
    if (!files?.length) return;
    const incoming = Array.from(files);
    setPendingFiles((current) => {
      const merged = [...current];
      for (const file of incoming) {
        if (!merged.some((item) => item.name === file.name && item.size === file.size && item.lastModified === file.lastModified)) {
          merged.push(file);
        }
      }
      const remainingSlots = 10 - pendingLibraryFiles.length;
      if (merged.length > remainingSlots) {
        setSidebarNotice("You can attach up to 10 files at once.");
        return merged.slice(0, remainingSlots);
      }
      return merged;
    });
    if (fileInputRef.current) fileInputRef.current.value = "";
    window.setTimeout(() => textareaRef.current?.focus(), 0);
  }

  function removePendingFile(index: number) {
    setPendingFiles((current) => current.filter((_, itemIndex) => itemIndex !== index));
  }

  function toggleLibraryAttachment(file: StoredDocument) {
    if (pendingLibraryFiles.some((item) => item.id === file.id)) {
      setPendingLibraryFiles((current) => current.filter((item) => item.id !== file.id));
    } else if (pendingAttachmentCount < 10) {
      setPendingLibraryFiles((current) => [...current, file]);
    }
  }

  function startNewConversation() {
    if (sending || loadingConversationId) return;
    void endCurrentSession();
    resetChat();
  }

  function resetChat() {
    setActiveView("chat");
    setMessages([]);
    setSessionId(null);
    setDraft("");
    setPendingFiles([]);
    setPendingLibraryFiles([]);
    setEditing(null);
    setChatMenu(null);
    setSidebarNotice("");
    window.setTimeout(() => textareaRef.current?.focus(), 0);
  }

  async function signOut() {
    if (sending || loadingConversationId) return;
    await endCurrentSession();
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" }).catch(() => undefined);
    setUser(null);
    setMessages([]);
    setSessionId(null);
    setDraft("");
    setPendingFiles([]);
    setPendingLibraryFiles([]);
    setOverview(null);
    setLibraryOpen(false);
    setEditing(null);
    setChatMenu(null);
    setRenaming(null);
    setActiveView("chat");
  }

  async function sendMessage(text: string) {
    const trimmed = maskChatSecrets(text.trim());
    const filesToSend = pendingFiles;
    const libraryFilesToSend = pendingLibraryFiles;
    if ((!trimmed && pendingAttachmentCount === 0) || sending || uploading || loadingConversationId || editing || !modelReady) return;

    const attachmentNames = filesToSend.map((file) => maskChatSecrets(file.name));
    const visibleAttachmentNames = [...attachmentNames, ...libraryFilesToSend.map((file) => maskChatSecrets(file.filename))];
    const displayText = trimmed || `Please review the attached file${pendingAttachmentCount > 1 ? "s" : ""} and summarize what you find.`;

    setDraft("");
    setPendingFiles([]);
    setPendingLibraryFiles([]);
    setSending(true);
    setSidebarNotice("");
    setActivityLabel(
      filesToSend.length > 0
        ? `Saving ${filesToSend.length > 1 ? `${filesToSend.length} files` : filesToSend[0].name} to SeaweedFS & indexing with Cognee…`
        : "Thinking…",
    );
    setMessages((current) => [
      ...current,
      { role: "user", text: displayText, attachments: visibleAttachmentNames.length ? visibleAttachmentNames : undefined },
    ]);

    let chatSubmitted = false;
    try {
      let activeSessionId = sessionId;
      if (!activeSessionId && messages.length > 0) {
        setActivityLabel("Saving conversation…");
        const imported = await fetch("/api/conversations/import", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ messages: messages.map(({ role, text: previousText }) => ({ role, text: previousText })) }),
        });
        if (!imported.ok) throw new Error(await getErrorMessage(imported, "Could not save the current conversation."));
        const importedPayload = (await imported.json()) as { session_id: string };
        activeSessionId = importedPayload.session_id;
        setSessionId(activeSessionId);
      }

      let attachmentsIndexed = false;
      if (filesToSend.length > 0) {
        setUploading(true);
        const fileSummary = filesToSend.length > 1 ? `${filesToSend.length} files` : filesToSend[0].name;
        setActivityLabel(`Saving ${fileSummary} to SeaweedFS & indexing with Cognee…`);
        const body = new FormData();
        filesToSend.forEach((file) => body.append("files", file));
        body.append("process_with_cognee", "true");

        let uploadResponse = await fetch("/api/documents/upload", {
          method: "POST",
          credentials: "include",
          body,
        });
        if (uploadResponse.status === 401) {
          setActivityLabel("Refreshing session…");
          const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include" });
          if (refreshed.ok) {
            setActivityLabel(`Saving ${fileSummary} to SeaweedFS & indexing with Cognee…`);
            uploadResponse = await fetch("/api/documents/upload", {
              method: "POST",
              credentials: "include",
              body,
            });
          }
        }
        const uploadPayload = (await uploadResponse.json().catch(() => ({}))) as Partial<UploadResponse> & { detail?: string };
        if (!uploadResponse.ok) {
          throw new Error(uploadPayload.detail || "Could not upload the attached file(s).");
        }
        if (uploadPayload.cognee_error) {
          setSidebarNotice(uploadPayload.cognee_error);
        } else {
          setSidebarNotice("");
        }
        await refreshSidebar().catch(() => undefined);
        if (uploadPayload.cognee_error) setSidebarNotice(uploadPayload.cognee_error);
        setUploading(false);

        attachmentsIndexed = uploadPayload.cognee_processed === true;
      }

      if (!activeSessionId) {
        activeSessionId = crypto.randomUUID();
        setSessionId(activeSessionId);
      }
      setActivityLabel(pendingAttachmentCount > 0 ? "Searching your files & thinking…" : "Thinking…");
      const requestOptions: RequestInit = {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: displayText, session_id: activeSessionId, attachments: attachmentNames,
          attachments_indexed: attachmentsIndexed,
          library_document_ids: libraryFilesToSend.map((file) => file.id),
        }),
      };
      chatSubmitted = true;
      let response = await fetch("/api/chat", requestOptions);
      if (response.status === 401) {
        setActivityLabel("Refreshing session…");
        const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include" });
        if (refreshed.ok) {
          setActivityLabel(pendingAttachmentCount > 0 ? "Searching your files & thinking…" : "Thinking…");
          response = await fetch("/api/chat", requestOptions);
        }
      }
      const payload = (await response.json().catch(() => ({}))) as Partial<ChatResponse> & { detail?: string };
      if (!response.ok) {
        const failedSessionId = response.headers.get("X-Conversation-Id");
        if (failedSessionId) {
          setSessionId(failedSessionId);
          void fetch("/api/conversations", { credentials: "include" })
            .then(async (historyResponse) => {
              if (historyResponse.ok) setConversations((await historyResponse.json()) as ConversationSummary[]);
            })
            .catch(() => undefined);
        }
        throw new Error(payload.detail || "The companion could not reply. Please try again.");
      }
      if (!payload.reply || !payload.session_id) throw new Error("The backend returned an incomplete reply.");

      setSessionId(payload.session_id);
      setMessages((current) => [
        ...current.map((item, index) => index === current.length - 1 && item.role === "user" && payload.user_message
          ? { ...item, text: payload.user_message } : item),
        { role: "assistant", text: maskChatSecrets(payload.reply as string), turn_id: payload.turn_id, can_rate: payload.can_rate },
      ]);
      const saveNotices: string[] = [];
      if (payload.history_saved === false) saveNotices.push("Conversation history is unavailable.");
      if (payload.memory_update_queued === false) saveNotices.push("Could not queue the session and permanent memory update.");
      if (saveNotices.length) setSidebarNotice(saveNotices.join(" "));
      void fetch("/api/conversations", { credentials: "include" })
        .then(async (historyResponse) => {
          if (historyResponse.ok) setConversations((await historyResponse.json()) as ConversationSummary[]);
        })
        .catch(() => undefined);
    } catch (reason: unknown) {
      const text = reason instanceof Error ? reason.message : "The companion could not reply. Please try again.";
      if (chatSubmitted) {
        setMessages((current) => [...current, { role: "assistant", text, failed: true }]);
      } else {
        setMessages((current) => current.slice(0, -1));
        setDraft(trimmed);
        setPendingFiles(filesToSend);
        setPendingLibraryFiles(libraryFilesToSend);
        setSidebarNotice(text);
      }
    } finally {
      setUploading(false);
      setActivityLabel("");
      setSending(false);
    }
  }

  function submitMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage(draft);
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendMessage(draft);
    }
  }

  return (
    <main className="app-shell">
      <aside className="sidebar" aria-label="Conversation sidebar">
        <a className="brand" href="/" aria-label="Companion home">
          <span className="brand-mark" aria-hidden="true">c</span>
          <span>companion</span>
        </a>

        <button className="new-chat-button" onClick={() => startNewConversation()} disabled={sending || Boolean(loadingConversationId)} type="button">
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4v12M4 10h12" /></svg>
          <span>New conversation</span>
        </button>

        <nav className="sidebar-nav" aria-label="Workspace views">
          {([
            ["chat", "Chat"],
            ["memory", "Memory"],
            ["sources", "Data Sources"],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`sidebar-nav-item ${activeView === id ? "active" : ""}`}
              onClick={() => setActiveView(id)}
            >
              {label}
            </button>
          ))}
        </nav>

        <button className="library-card" type="button" onClick={() => setLibraryOpen("browse")}>
          <span className="library-card-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M3.5 6.5h6l2 2h9v9.8a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V6.5Z" /><path d="M3.5 8.5h17" /></svg>
          </span>
          <span className="library-card-copy"><strong>Library</strong><small>Files shared in conversations</small></span>
          <span className="library-count">{documents.length}</span>
        </button>

        <div className="sidebar-content">
          <section className="sidebar-section" aria-labelledby="history-heading">
            <div className="sidebar-section-heading">
              <h2 id="history-heading">CONVERSATION HISTORY</h2>
              <span>{conversations.length}</span>
            </div>
            {sessionId && !conversations.some((item) => item.session_id === sessionId) && (
              <div className="conversation-row active-conversation" aria-current="page">
                <span className="conversation-dot" aria-hidden="true" />
                <span className="conversation-title">Current conversation</span>
              </div>
            )}
            {conversations.length === 0 && !sessionId ? (
              <p className="sidebar-empty">Your saved conversations will appear here.</p>
            ) : conversations.map((conversation) => (
              <div className={`chat-history-row ${conversation.session_id === sessionId ? "active-conversation" : ""}`} key={conversation.session_id}>
                <button
                  className="conversation-row history-item"
                  type="button"
                  onClick={() => { setChatMenu(null); void openConversation(conversation.session_id); }}
                  disabled={loadingConversationId !== null || sending}
                  aria-current={conversation.session_id === sessionId ? "page" : undefined}
                  title={conversation.title}
                >
                  <span className="conversation-dot" aria-hidden="true" />
                  <span className="conversation-title">{conversation.title || "Conversation"}</span>
                  {loadingConversationId === conversation.session_id && <span className="sidebar-loading">…</span>}
                </button>
                <div className="chat-history-actions">
                  <button
                    className="chat-options-button" type="button" disabled={Boolean(loadingConversationId) || sending}
                    aria-label={`Options for ${conversation.title || "conversation"}`}
                    aria-expanded={chatMenu === conversation.session_id}
                    onClick={() => setChatMenu((current) => current === conversation.session_id ? null : conversation.session_id)}
                  >···</button>
                  {chatMenu === conversation.session_id && (
                    <div className="chat-options">
                      <button type="button" onClick={() => { setChatMenu(null); void openConversation(conversation.session_id, true); }}>Edit messages</button>
                      <button type="button" onClick={() => { setChatMenu(null); setRenaming(conversation); }}>Rename</button>
                      <button type="button" className="chat-option-danger" onClick={() => void deleteChat(conversation)}>Delete</button>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </section>

          {sidebarNotice && <p className="sidebar-notice" role="status">{sidebarNotice}</p>}
        </div>

        <div className="sidebar-bottom">
          <div className={`connection-dot ${modelReady ? "connected" : ""}`} aria-hidden="true" />
          <div className="connection-copy">
            <strong title={user.email}>{user.email}</strong>
            <span>{modelReady ? "Companion ready" : "Check backend settings"}</span>
          </div>
        </div>
      </aside>

      <section className="chat-workspace" aria-label="Chat with your companion">
        <header className="workspace-header">
          <div className="mobile-brand"><span className="brand-mark" aria-hidden="true">c</span> companion</div>
          <div className="workspace-context">
            <span>YOUR PRIVATE SPACE</span>
            <span className="context-divider">/</span>
            <strong>
              {activeView === "chat" ? "Conversation" : activeView === "memory" ? "Memory" : "Data Sources"}
            </strong>
          </div>
          <div className={`header-status ${modelReady ? "ready" : ""}`}>
            <span aria-hidden="true" />{connectionLabel}
          </div>
          <div className="header-actions">
            <button className="sign-out-button" onClick={() => void signOut()} disabled={sending || Boolean(loadingConversationId)} type="button">Sign out</button>
          </div>
        </header>

        <DataSourcesView key={user.id} accountId={user.id} visible={activeView === "sources"} onChange={() => {
          setMemoryRevision((value) => value + 1);
          void refreshSidebar().catch(() => undefined);
        }} />

        {activeView === "memory" ? (
          <MemoryExplorer
            overview={overview}
            loadError={memoryError}
            currentTokens={currentSessionTokens}
            currentSessionId={sessionId}
            conversations={conversations}
            onChange={() => setMemoryRevision((value) => value + 1)}
            onDeleted={(id) => {
              setOverview((current) => current && {
                ...current,
                recent: {
                  ...current.recent,
                  episodic: current.recent.episodic.filter((entry) => entry.id !== id),
                  semantic: current.recent.semantic.filter((entry) => entry.id !== id),
                  procedural: current.recent.procedural.filter((entry) => entry.id !== id),
                  general: current.recent.general.filter((entry) => entry.id !== id),
                },
              });
              setMemoryRevision((value) => value + 1);
            }}
            onBack={() => setActiveView("chat")}
          />
        ) : activeView === "chat" && (
        <>
        <div className="conversation-scroll">
          <div className={`conversation-content ${messages.length === 0 ? "is-empty" : ""}`}>
            {messages.length === 0 ? (
              <div className="welcome-panel">
                <div className="welcome-spark" aria-hidden="true">
                  <svg viewBox="0 0 32 32"><path d="M16 3.5c1.2 7 3.5 9.3 12.5 12.5C19.5 19.2 17.2 21.5 16 28.5 14.8 21.5 12.5 19.2 3.5 16 12.5 12.8 14.8 10.5 16 3.5Z" /></svg>
                </div>
                <p className="welcome-kicker">A MOMENT FOR YOU</p>
                <h1>What’s on<br />your mind?</h1>
                <p className="welcome-description">A quiet place to think out loud, find a little clarity, or make a plan together.</p>
                <div className="starter-prompts" aria-label="Suggested messages">
                  {starterPrompts.map((prompt) => (
                    <button key={prompt} type="button" onClick={() => void sendMessage(prompt)} disabled={!modelReady || sending}>
                      {prompt}<span aria-hidden="true">↗</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="message-list" aria-live="polite" aria-relevant="additions">
                {messages.map((item, index) => (
                  <article className={`message-row ${item.role}`} key={`${item.role}-${index}`}>
                    {item.role === "assistant" && <div className="message-avatar" aria-hidden="true">c</div>}
                    <div className="message-body">
                      <div className="message-author">{item.role === "assistant" ? "Companion" : "You"}</div>
                      {item.attachments && item.attachments.length > 0 && (
                        <div className="message-attachments" aria-label="Attached files">
                          {item.attachments.map((name) => (
                            <span className="message-attachment-pill" key={name} title={name}>
                              <span aria-hidden="true">▤</span>
                              {name}
                            </span>
                          ))}
                        </div>
                      )}
                      {editing?.index === index ? (
                        <form className="chat-edit-form" onSubmit={saveMessageEdit}>
                          <textarea aria-label="Edit your message" autoFocus maxLength={20_000} value={editing.text} disabled={sending}
                            onChange={(event) => setEditing({ index, text: event.target.value })}
                            onKeyDown={(event) => { if (event.key === "Escape" && !sending) setEditing(null); }} />
                          <p>Saving replaces the replies and memories from this message onward.</p>
                          <div className="chat-dialog-actions">
                            <button className="secondary-btn" type="button" disabled={sending} onClick={() => setEditing(null)}>Cancel</button>
                            <button className="primary-btn" type="submit" disabled={sending || !modelReady || !editing.text.trim() || editing.text.trim() === item.text}>Save and regenerate</button>
                          </div>
                        </form>
                      ) : (
                        <>
                          {item.role === "assistant" && !item.failed
                            ? <AssistantMarkdown text={item.text} />
                            : <p className={item.failed ? "message-text failed" : "message-text"}>{item.text}</p>}
                          {item.role === "assistant" && !item.failed && sessionId && item.turn_id
                            && (item.can_rate || Boolean(item.memory_node_ids?.length)) && (
                              <AnswerFeedback key={`${sessionId}:${item.turn_id}`} sessionId={sessionId}
                                turnId={item.turn_id} initialScore={item.feedback_score} />
                            )}
                          {item.role === "user" && sessionId && !sending && !loadingConversationId && (
                            <button className="chat-edit-button" type="button" onClick={() => setEditing({ index, text: item.text })}>Edit message</button>
                          )}
                        </>
                      )}
                    </div>
                  </article>
                ))}
                {sending && (
                  <article className="message-row assistant" aria-live="polite" aria-label={activityLabel || "Working"}>
                    <div className="message-avatar" aria-hidden="true">c</div>
                    <div className="message-body">
                      <div className="message-author">Companion</div>
                      <div className="activity-status">
                        <span className="activity-spinner" aria-hidden="true" />
                        <span className="activity-label">{activityLabel || "Thinking…"}</span>
                      </div>
                    </div>
                  </article>
                )}
                <div ref={endOfMessagesRef} />
              </div>
            )}
          </div>
        </div>

        <div className="composer-wrap">
          <input
            ref={fileInputRef}
            className="visually-hidden"
            type="file"
            multiple
            accept=".md,.pdf,.csv,.docx,.xlsx,.xls,.xlsm,.txt"
            onChange={(event) => stageSelectedFiles(event.target.files)}
            aria-label="Attach files to this message"
          />
          <form className="composer" onSubmit={submitMessage}>
            {pendingAttachmentCount > 0 && (
              <div className="composer-attachments" aria-label="Attached files ready to send">
                {pendingFiles.map((file, index) => (
                  <div className="attachment-chip" key={`${file.name}-${file.size}-${file.lastModified}`}>
                    <span className="attachment-chip-icon" aria-hidden="true">▤</span>
                    <span className="attachment-chip-copy">
                      <strong title={file.name}>{file.name}</strong>
                      <small>{formatFileSize(file.size)}</small>
                    </span>
                    <button
                      type="button"
                      className="attachment-remove"
                      onClick={() => removePendingFile(index)}
                      aria-label={`Remove ${file.name}`}
                    >
                      ×
                    </button>
                  </div>
                ))}
                {pendingLibraryFiles.map((file) => (
                  <div className="attachment-chip" key={file.id}>
                    <span className="attachment-chip-icon" aria-hidden="true">▤</span>
                    <span className="attachment-chip-copy">
                      <strong title={file.filename}>{file.filename}</strong>
                      <small>Library · {formatFileSize(file.size)}</small>
                    </span>
                    <button type="button" className="attachment-remove"
                      onClick={() => toggleLibraryAttachment(file)} aria-label={`Remove ${file.filename}`}>×</button>
                  </div>
                ))}
              </div>
            )}
            <div className="composer-row">
              <button
                className="attach-button"
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading || sending}
                aria-label="Attach files to this chat"
                title="Attach files (stored in SeaweedFS & indexed in Cognee)"
              >
                <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m7.2 10.8 5.3-5.3a2.5 2.5 0 0 1 3.5 3.5l-7.6 7.6a4 4 0 0 1-5.7-5.7l7.7-7.7" /></svg>
              </button>
              <button className="attach-button" type="button" onClick={() => setLibraryOpen("attach")}
                disabled={uploading || sending || Boolean(loadingConversationId) || Boolean(editing)}
                aria-label="Attach from Library" title="Attach from Library">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 6.5h6l2 2h9v9.8a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V6.5Z" /><path d="M12 11v6m-3-3h6" /></svg>
              </button>
              <textarea
                ref={textareaRef}
                aria-label="Message your companion"
                placeholder={
                  pendingAttachmentCount > 0
                    ? "Ask a question about the attached file(s)…"
                    : modelReady
                      ? "Write what’s on your mind…"
                      : "Start the backend and check your model settings to chat"
                }
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleComposerKeyDown}
                rows={1}
                maxLength={20_000}
                disabled={!modelReady || sending || uploading || Boolean(loadingConversationId) || Boolean(editing)}
              />
              <button
                type="submit"
                className="send-button"
                disabled={(!draft.trim() && pendingAttachmentCount === 0) || !modelReady || sending || uploading || Boolean(loadingConversationId) || Boolean(editing)}
                aria-label="Send message"
              >
                <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 15V5m-4 4 4-4 4 4" /></svg>
              </button>
            </div>
          </form>
          <div className="composer-meta">
            <button className="memory-token-count" type="button" onClick={() => setActiveView("memory")} title="Estimated tokens in this conversation. Open Memory.">
              <strong>{currentSessionTokens === null ? "—" : `~${currentSessionTokens.toLocaleString()}`}</strong> current session tokens
            </button>
            {totalMemoryTokens !== null && <span className="composer-total" title="Combined estimates for all sessions and permanent memory">~{totalMemoryTokens.toLocaleString()} total memory tokens</span>}
            <div className="composer-hint"><span>Enter to send</span><span>Shift + Enter for a new line</span></div>
          </div>
        </div>
        </>
        )}
      </section>
      {renaming && (
        <RenameChatDialog key={renaming.session_id} title={renaming.title} busy={Boolean(loadingConversationId)}
          onCancel={() => setRenaming(null)} onSave={(title) => renameChat(renaming, title)} />
      )}
      {libraryOpen && (
        <div className="library-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setLibraryOpen(false); }}>
          <section className="library-panel" role="dialog" aria-modal="true" aria-labelledby="library-title">
            <header className="library-panel-header">
              <div><p className="welcome-kicker">YOUR PRIVATE SPACE</p><h2 id="library-title">Library</h2></div>
              <button className="library-close" type="button" onClick={() => setLibraryOpen(false)} aria-label="Close library">×</button>
            </header>
            <p className="library-description">{libraryOpen === "attach"
              ? "Select saved files to attach to this message. Chat can search files that have been indexed."
              : "Files you add from Chat or Data Sources are kept here."}</p>
            <div className="library-panel-list">
              {documents.length === 0 ? (
                <div className="library-empty"><span aria-hidden="true">▱</span><p>No files yet</p><small>Use the paperclip beside the message box to add a document.</small></div>
              ) : documents.map((document) => (
                <div className="library-file" key={document.id}>
                  <span className="library-file-icon" aria-hidden="true">▤</span>
                  <span className="library-file-copy"><strong title={document.filename}>{document.filename}</strong><small>{formatFileSize(document.size)}</small></span>
                  {libraryOpen === "attach" && (
                    <button type="button" className="secondary-btn small"
                      aria-pressed={pendingLibraryFiles.some((item) => item.id === document.id)}
                      disabled={pendingAttachmentCount >= 10 && !pendingLibraryFiles.some((item) => item.id === document.id)}
                      onClick={() => toggleLibraryAttachment(document)}>
                      {pendingLibraryFiles.some((item) => item.id === document.id) ? "Attached" : "Attach"}
                    </button>
                  )}
                </div>
              ))}
            </div>
            {libraryOpen === "attach"
              ? <button className="secondary-btn" type="button" onClick={() => setLibraryOpen(false)}>Done</button>
              : <p className="library-panel-footnote">MD · PDF · CSV · DOCX · Excel · TXT</p>}
          </section>
        </div>
      )}
    </main>
  );
}
