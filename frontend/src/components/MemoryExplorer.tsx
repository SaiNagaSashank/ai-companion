import { useState } from "react";

type MemoryEntry = {
  id: string;
  created_at: string | null;
  text: string;
  answer?: string;
  session_id?: string;
  is_recap?: boolean;
};

type MemorySession = { session_id: string; created_at: string; turn_count: number; turns: MemoryEntry[] };

const categories = [
  { id: "session", label: "Sessions", singular: "Session", description: "One session per chat" },
  { id: "episodic", label: "Episodic", singular: "Episodic", description: "Events and decisions" },
  { id: "semantic", label: "Semantic", singular: "Semantic", description: "Facts and preferences" },
  { id: "procedural", label: "Procedural", singular: "Procedural", description: "Routines and instructions" },
  { id: "general", label: "General", singular: "General", description: "Other lasting notes" },
] as const;

type Category = (typeof categories)[number]["id"];
type ActivityItem = { category: (typeof categories)[number]; entry: MemoryEntry; session?: MemorySession };

export type MemoryOverview = {
  recent: Record<Category, MemoryEntry[]>;
  sessions: MemorySession[];
  tokens: { session: number; permanent: number; current_session: number | null };
  current_session_id: string | null;
  session_available: boolean;
  incomplete: boolean;
  pending_updates: number;
};

const numberFormat = new Intl.NumberFormat();
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function TokenCard({ label, count, context, featured = false }: {
  label: string;
  count: number | null;
  context: string;
  featured?: boolean;
}) {
  return (
    <div className={`memory-stat${featured ? " memory-stat-featured" : ""}`}>
      <dt>{label}</dt>
      <dd className="memory-stat-value">{count === null ? "—" : numberFormat.format(count)}</dd>
      <dd className="memory-stat-context" title={context}>{context}</dd>
    </div>
  );
}

export function MemoryExplorer({ overview, loadError, currentTokens, currentSessionId, conversations, onChange, onDeleted, onBack }: {
  overview: MemoryOverview | null;
  loadError: string;
  currentTokens: number | null;
  currentSessionId: string | null;
  conversations: { session_id: string; title: string }[];
  onChange: () => void;
  onDeleted: (id: string) => void;
  onBack: () => void;
}) {
  const [filter, setFilter] = useState<Category | "all">("all");
  const [deletingIds, setDeletingIds] = useState<Set<string>>(() => new Set());
  const [feedback, setFeedback] = useState<{ message: string; error: boolean } | null>(null);
  const titles = new Map(conversations.map((conversation) => [conversation.session_id, conversation.title]));
  const selected = categories.find((category) => category.id === filter);
  const sessions = overview?.sessions ?? [];
  const visibleMemories = (category: Exclude<Category, "session">) =>
    (overview?.recent[category] ?? []).filter((entry) => !deletingIds.has(entry.id));
  const entries = overview ? categories
    .filter((category) => filter === "all" || category.id === filter)
    .flatMap<ActivityItem>((category) => category.id === "session"
      ? sessions.map((session) => ({
        category, entry: { id: session.session_id, created_at: session.created_at, text: "", session_id: session.session_id }, session,
      }))
      : visibleMemories(category.id).map((entry) => ({ category, entry })))
    .sort((a, b) => (Date.parse(b.entry.created_at ?? "") || 0) - (Date.parse(a.entry.created_at ?? "") || 0)) : [];

  async function forgetMemory(id: string) {
    if (deletingIds.has(id) || !window.confirm("Delete this permanent memory?")) return;
    setDeletingIds((current) => new Set(current).add(id));
    setFeedback(null);
    try {
      const signal = AbortSignal.timeout(60_000);
      const remove = () => fetch(`/api/memory/${id}?confirm=true`, {
        method: "DELETE", credentials: "include", signal,
      });
      let response = await remove();
      if (response.status === 401) {
        const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", signal });
        if (refreshed.ok) response = await remove();
      }
      if (!response.ok && response.status !== 404) throw new Error("Could not delete this memory.");
      onDeleted(id);
      setFeedback({ message: "Memory deleted.", error: false });
    } catch (reason) {
      const timedOut = reason instanceof DOMException && reason.name === "TimeoutError";
      if (timedOut) onChange();
      setFeedback({
        message: timedOut ? "Deletion is taking longer than expected. Refreshing memory to check its status."
          : "Could not delete this memory. Try again.",
        error: true,
      });
    } finally {
      setDeletingIds((current) => {
        const next = new Set(current);
        next.delete(id);
        return next;
      });
    }
  }

  return (
    <div className="panel-scroll">
      <section className="memory-page" aria-labelledby="memory-heading">
        <header className="memory-heading">
          <button className="memory-back secondary-btn" type="button" onClick={onBack}>Back to chat</button>
          <div>
            <h1 id="memory-heading">Memory</h1>
            <p>Review what Companion saves as you chat.</p>
          </div>
          {!!overview?.pending_updates && <span className="memory-updating" role="status">Updating memory</span>}
        </header>

        <dl className="memory-stats" aria-label="Estimated memory tokens">
          <TokenCard
            label="Current session tokens"
            count={currentTokens}
            context={currentSessionId ? (titles.get(currentSessionId) || "Current conversation") : "No conversation selected"}
            featured
          />
          <TokenCard label="All session tokens" count={overview?.session_available ? overview.tokens.session : null} context="Across saved sessions" />
          <TokenCard label="Permanent memory tokens" count={overview?.tokens.permanent ?? null} context="Facts, events, routines and notes" />
        </dl>
        <p className="memory-estimate">Token counts are estimates.</p>

        {loadError && <div className="panel-banner error" role="alert">{loadError} <button className="secondary-btn small" type="button" onClick={onChange}>Retry</button></div>}
        {deletingIds.size > 0 && <p className="memory-notice" role="status">
          {deletingIds.size === 1 ? "Deleting 1 memory…" : `Deleting ${deletingIds.size} memories…`}
        </p>}
        {feedback && <div className={`panel-banner ${feedback.error ? "error" : "success"}`} role={feedback.error ? "alert" : "status"}>{feedback.message}</div>}
        {overview?.incomplete && <p className="memory-notice">Some stored memories could not be read. The totals may be incomplete.</p>}

        <div className="memory-layout">
          <nav className="memory-filters" aria-label="Filter recent memories">
            <button type="button" className="memory-filter" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
              <span><strong>All memories</strong><small>Recent activity</small></span>
            </button>
            {categories.map(({ id, label, description }) => (
              <button key={id} type="button" className="memory-filter" aria-pressed={filter === id} onClick={() => setFilter(id)} data-category={id}>
                <span className="memory-dot" aria-hidden="true" />
                <span><strong>{label}</strong><small>{description}</small></span>
                {overview && <span className="memory-filter-count" aria-label={`${id === "session" ? sessions.length : visibleMemories(id).length} recent ${id === "session" ? "sessions" : "entries"}`}>
                  {id === "session" ? sessions.length : visibleMemories(id).length}
                </span>}
              </button>
            ))}
          </nav>

          <section className="memory-activity" aria-labelledby="memory-activity-heading">
            <header>
              <h2 id="memory-activity-heading">{filter === "session" ? "Recent chat sessions" : selected ? `Recent ${selected.singular.toLowerCase()} memory` : "Recent activity"}</h2>
            </header>
            {entries.length ? (
              <ol className="memory-entries">
                {entries.map(({ category, entry, session }) => (
                  <li className="memory-entry" key={`${category.id}:${entry.id}`} data-category={category.id}>
                    <div className="memory-entry-meta">
                      <span className="memory-category"><span className="memory-dot" aria-hidden="true" />{entry.is_recap ? "Session recap" : category.singular}</span>
                      {!session && entry.session_id && titles.has(entry.session_id) && <span className="memory-entry-source">{titles.get(entry.session_id)}</span>}
                      {entry.created_at && Number.isFinite(Date.parse(entry.created_at)) && (
                        <time dateTime={entry.created_at}>{dateFormat.format(new Date(entry.created_at))}</time>
                      )}
                    </div>
                    {session ? (
                      <details className="memory-session-details">
                        <summary><strong>{titles.get(session.session_id) || "Conversation"}</strong><span>{session.turn_count} {session.turn_count === 1 ? "turn" : "turns"}</span></summary>
                        <p className="memory-session-id">Session ID <code>{session.session_id}</code></p>
                        <ol className="memory-session-turns">
                          {session.turns.map((turn) => (
                            <li className="memory-preview" key={turn.id}>
                              {turn.text && <p>{turn.text}</p>}
                              {turn.answer && <p className="memory-answer">{turn.answer}</p>}
                            </li>
                          ))}
                        </ol>
                      </details>
                    ) : <div className="memory-entry-body">
                      <div className="memory-preview">
                        {entry.text && <p>{entry.text}</p>}
                        {entry.answer && <p className="memory-answer">{entry.answer}</p>}
                      </div>
                      {category.id !== "session" && (
                        <button className="memory-delete" type="button" onClick={() => void forgetMemory(entry.id)}>Delete</button>
                      )}
                    </div>}
                  </li>
                ))}
              </ol>
            ) : (
              <div className="memory-empty" role="status">
                <strong>{overview ? "No recent memories" : loadError ? "Memory unavailable" : "Loading memory…"}</strong>
                {overview && <p>{filter === "session" && !overview.session_available
                  ? "Session storage is currently unavailable."
                  : filter === "procedural"
                    ? "Routines and standing instructions you share will appear here."
                    : filter === "general"
                      ? "Ongoing goals, project notes, and open issues you share will appear here."
                      : "New entries will appear here as you chat."}</p>}
              </div>
            )}
          </section>
        </div>
      </section>
    </div>
  );
}
