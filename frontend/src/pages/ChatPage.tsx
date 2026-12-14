import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { get, streamQuery } from "../api";
import { AnswerView } from "../components/AnswerView";
import { btn, btnSecondary, Card, errMsg, ErrorBanner, input } from "../components/ui";
import type { AnswerResponse, ChatMessage, SessionSummary } from "../types";

interface Turn { question: string; answer: Partial<AnswerResponse>; streaming: boolean; status: string }

const SAMPLES = [
  "What is the deployment rollback policy?",
  "How many days of annual leave do employees get?",
  "What is the Q3 operating budget?",
  "What does error code ERR-4172 mean?",
];

function turnsFromHistory(msgs: ChatMessage[]): Turn[] {
  const out: Turn[] = [];
  for (let i = 0; i < msgs.length; i++) {
    const m = msgs[i];
    const next = msgs[i + 1];
    if (m?.role === "user" && next?.role === "assistant") {
      out.push({
        question: m.content,
        answer: { ...(next.answer_metadata ?? {}), answer: next.content, message_id: next.id },
        streaming: false,
        status: "",
      });
      i++;
    }
  }
  return out;
}

export default function ChatPage() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  const loadSessions = useCallback(() => get<SessionSummary[]>("/chat/sessions").then(setSessions).catch(() => undefined), []);
  useEffect(() => { void loadSessions(); return () => abort.current?.abort(); }, [loadSessions]);
  useEffect(() => { bottom.current?.scrollIntoView?.({ behavior: "smooth" }); }, [turns]);

  async function open(id: string | null) {
    setSessionId(id);
    setError(null);
    if (!id) return setTurns([]);
    try {
      const d = await get<{ messages: ChatMessage[] }>(`/chat/sessions/${id}`);
      setTurns(turnsFromHistory(d.messages));
    } catch (e) {
      setError(errMsg(e));
    }
  }

  async function ask(e?: FormEvent, text?: string) {
    e?.preventDefault();
    const q = (text ?? question).trim();
    if (!q || busy) return;
    setQuestion("");
    setError(null);
    setBusy(true);
    const idx = turns.length;
    const patch = (fn: (t: Turn) => Turn) => setTurns((ts) => ts.map((t, i) => (i === idx ? fn(t) : t)));
    setTurns((ts) => [...ts, { question: q, answer: { answer: "" }, streaming: true, status: "Searching authorized knowledge…" }]);
    abort.current = new AbortController();
    try {
      await streamQuery(q, sessionId, (ev) => {
        if (ev.event === "retrieval_started") patch((t) => ({ ...t, status: "Searching authorized knowledge…" }));
        else if (ev.event === "sources_ready") patch((t) => ({ ...t, status: "Generating answer…" }));
        else if (ev.event === "token") patch((t) => ({ ...t, answer: { ...t.answer, answer: (t.answer.answer ?? "") + ev.data.text } }));
        else if (ev.event === "completed") {
          setSessionId(ev.data.session_id);
          patch((t) => ({ ...t, answer: ev.data, streaming: false, status: "" }));
        } else if (ev.event === "error") setError(ev.data.message);
      }, abort.current.signal);
      void loadSessions();
    } catch (err) {
      if ((err as Error).name !== "AbortError") setError(errMsg(err));
      patch((t) => ({ ...t, streaming: false, status: "" }));
    } finally {
      setBusy(false);
    }
  }

  async function newChat() {
    abort.current?.abort();
    setBusy(false);
    await open(null);
  }

  return (
    <div className="grid gap-4 md:grid-cols-[16rem_1fr]">
      <aside aria-label="Chat history">
        <Card title="History" actions={<button className={btnSecondary} onClick={newChat}>New</button>}>
          <ul className="max-h-[60vh] space-y-1 overflow-auto text-sm">
            {sessions.length === 0 && <li className="text-slate-500">No chats yet</li>}
            {sessions.map((s) => (
              <li key={s.id}>
                <button onClick={() => open(s.id)} className={`w-full truncate rounded px-2 py-1 text-left hover:bg-slate-100 ${s.id === sessionId ? "bg-slate-200" : ""}`}>
                  {s.title}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </aside>
      <div className="flex min-h-[70vh] flex-col">
        <div className="flex-1 space-y-4 overflow-auto pb-4">
          {turns.length === 0 && (
            <Card title="Ask about the documents you have access to">
              <p className="mb-3 text-sm text-slate-600">
                Answers only use documents your groups are allowed to read, and always cite their sources.
              </p>
              <div className="flex flex-wrap gap-2">
                {SAMPLES.map((s) => <button key={s} className={btnSecondary} onClick={() => ask(undefined, s)}>{s}</button>)}
              </div>
            </Card>
          )}
          {turns.map((t, i) => (
            <div key={i} className="space-y-2">
              <p className="ml-auto w-fit max-w-[85%] rounded-lg bg-slate-900 px-3 py-2 text-sm text-white">{t.question}</p>
              <AnswerView answer={t.answer} streaming={t.streaming} status={t.status} />
            </div>
          ))}
          <div ref={bottom} />
        </div>
        <ErrorBanner message={error} />
        <form onSubmit={ask} className="flex gap-2">
          <input aria-label="Question" className={input} value={question} onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a question…" maxLength={4000} disabled={busy} />
          <button className={btn} disabled={busy || !question.trim()}>{busy ? "…" : "Ask"}</button>
        </form>
      </div>
    </div>
  );
}