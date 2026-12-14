import { useState } from "react";
import { get, post } from "../api";
import { useAuth } from "../auth";
import type { AnswerResponse, Citation } from "../types";
import { Badge, btnSecondary, errMsg } from "./ui";

const REFUSAL = "I don't know based on the available authorized documents.";

interface Preview { title: string; page: number | null; section: string | null; text: string }

function CitationItem({ c }: { c: Citation }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function toggle() {
    if (preview) return setPreview(null);
    try {
      const p = await get<{ document_title: string; page_number: number | null; section_title: string | null; text: string }>(
        `/documents/chunks/${c.chunk_id}`,
      );
      setPreview({ title: p.document_title, page: p.page_number, section: p.section_title, text: p.text });
      setErr(null);
    } catch (e) {
      setErr(errMsg(e));
    }
  }
  return (
    <li className="rounded-md border border-slate-200 bg-slate-50 p-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="blue">{c.citation_id}</Badge>
        <span className="font-medium">{c.document_title}</span>
        {c.page_number !== null && <span className="text-slate-500">p. {c.page_number}</span>}
        {c.section_title && <span className="text-slate-500">· {c.section_title}</span>}
        <button onClick={toggle} className="ml-auto text-xs text-slate-600 underline">
          {preview ? "Hide source" : "Preview source"}
        </button>
      </div>
      <blockquote className="mt-1 border-l-2 border-slate-300 pl-2 text-slate-600">{c.quote}</blockquote>
      {preview && <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-white p-2 text-xs">{preview.text}</pre>}
      {err && <p role="alert" className="mt-1 text-xs text-red-600">{err}</p>}
    </li>
  );
}

export function AnswerView({ answer, streaming, status }: { answer: Partial<AnswerResponse>; streaming?: boolean; status?: string }) {
  const { user } = useAuth();
  const [rating, setRating] = useState<number | null>(null);
  const refused = answer.refused === true;
  const text = answer.answer ?? "";

  async function rate(value: 1 | -1) {
    if (!answer.message_id) return;
    setRating(value);
    try {
      await post("/chat/feedback", { message_id: answer.message_id, rating: value });
    } catch {
      setRating(null);
    }
  }

  return (
    <div className={`rounded-lg border p-3 ${refused ? "border-amber-300 bg-amber-50" : "border-slate-200 bg-white"}`}>
      {status && streaming && <p className="mb-2 text-xs italic text-slate-500" aria-live="polite">{status}</p>}
      {refused ? (
        <div>
          <p className="font-medium text-amber-900">{text || REFUSAL}</p>
          <p className="mt-1 text-xs text-amber-800">
            No authorized document contains enough evidence. Nothing from restricted documents is shown.
          </p>
        </div>
      ) : (
        <p className="whitespace-pre-wrap leading-relaxed">{text}{streaming && <span className="animate-pulse">▍</span>}</p>
      )}
      {answer.degraded && !refused && (
        <p className="mt-2 text-xs text-amber-700">The answer service is degraded; showing the best matching sources.</p>
      )}
      {!!answer.citations?.length && (
        <div className="mt-3">
          <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Sources</h3>
          <ul className="space-y-2">{answer.citations.map((c) => <CitationItem key={c.chunk_id} c={c} />)}</ul>
        </div>
      )}
      {!streaming && answer.message_id && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <button aria-label="Helpful" aria-pressed={rating === 1} className={btnSecondary} onClick={() => rate(1)}>👍</button>
          <button aria-label="Not helpful" aria-pressed={rating === -1} className={btnSecondary} onClick={() => rate(-1)}>👎</button>
          {typeof answer.confidence === "number" && !refused && <span>confidence {(answer.confidence * 100).toFixed(0)}%</span>}
          {user?.is_admin && answer.retrieval_summary && (
            <>
              {answer.retrieval_summary.cache_hit && <Badge tone="green">cache hit</Badge>}
              <span>reranker: {answer.retrieval_summary.reranker}</span>
              {answer.performance && <span>{answer.performance.total_latency_ms.toFixed(0)} ms</span>}
            </>
          )}
        </div>
      )}
    </div>
  );
}