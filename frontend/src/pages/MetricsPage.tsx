import { useEffect, useState } from "react";
import { get } from "../api";
import { Badge, Card, errMsg, ErrorBanner, input } from "../components/ui";
import type { MetricsOverview } from "../types";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <p className="text-xs uppercase text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{value}</p>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

const pct = (n: number) => `${(n * 100).toFixed(1)}%`;
const ms = (n?: number) => (n === undefined ? "—" : `${n.toFixed(0)} ms`);

export default function MetricsPage() {
  const [m, setM] = useState<MetricsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [retrieval, setRetrieval] = useState("");

  useEffect(() => {
    const q = new URLSearchParams();
    if (model) q.set("model", model);
    if (prompt) q.set("prompt_version", prompt);
    if (retrieval) q.set("retrieval_config_version", retrieval);
    get<MetricsOverview>(`/metrics/overview?${q}`).then((d) => { setM(d); setError(null); }).catch((e) => setError(errMsg(e)));
  }, [model, prompt, retrieval]);

  const f = m?.available_filters;
  const evalScore = m?.evaluation?.overall_score;
  return (
    <div className="space-y-4">
      <ErrorBanner message={error} />
      <div className="flex flex-wrap gap-2">
        <select aria-label="Model" className={`${input} w-52`} value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="">All models</option>{f?.models.map((x) => <option key={x}>{x}</option>)}
        </select>
        <select aria-label="Prompt version" className={`${input} w-44`} value={prompt} onChange={(e) => setPrompt(e.target.value)}>
          <option value="">All prompt versions</option>{f?.prompt_versions.map((x) => <option key={x}>{x}</option>)}
        </select>
        <select aria-label="Retrieval config" className={`${input} w-52`} value={retrieval} onChange={(e) => setRetrieval(e.target.value)}>
          <option value="">All retrieval configs</option>{f?.retrieval_config_versions.map((x) => <option key={x}>{x}</option>)}
        </select>
      </div>
      {m && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Questions" value={String(m.total_questions)} />
            <Stat label="p95 latency" value={ms(m.latency_ms.p95)} hint={`p50 ${ms(m.latency_ms.p50)}`} />
            <Stat label="Cost / query" value={`$${m.cost_per_query_usd.toFixed(5)}`} hint={`total $${m.total_cost_usd.toFixed(4)}`} />
            <Stat label="Cache hit rate" value={pct(m.cache_hit_rate)} />
            <Stat label="Refusal rate" value={pct(m.refusal_rate)} />
            <Stat label="Error rate" value={pct(m.error_rate)} />
            <Stat label="Retrieval p95" value={ms(m.retrieval_latency_ms.p95)} />
            <Stat label="Latest eval score" value={evalScore === undefined ? "—" : evalScore.toFixed(3)} hint={m.evaluation?.mode} />
          </div>
          <Card title="Alerts">
            <ul className="space-y-1 text-sm">
              {m.alerts.map((a) => (
                <li key={a.name} className="flex items-center gap-2">
                  <Badge tone={a.firing ? "red" : "green"}>{a.firing ? "FIRING" : "OK"}</Badge>
                  <span>{a.name}</span>
                  <span className="text-slate-500">value {a.value.toFixed(4)} · threshold {a.threshold}</span>
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}
    </div>
  );
}