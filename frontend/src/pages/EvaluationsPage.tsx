import { useCallback, useEffect, useState } from "react";
import { get, post } from "../api";
import { Badge, btn, Card, errMsg, ErrorBanner, fmtDate, Table } from "../components/ui";
import type { EvalRun } from "../types";

const NUM_KEYS = ["recall_at_3", "mrr", "faithfulness", "answer_correctness", "citation_correctness", "refusal_correctness", "permission_leak_pass_rate"];

export default function EvaluationsPage() {
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => get<EvalRun[]>("/evaluations/runs").then(setRuns).catch((e) => setError(errMsg(e))), []);
  useEffect(() => { void load(); }, [load]);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      await post("/evaluations/run", {});
      await load();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const latest = runs[0];
  return (
    <div className="space-y-4">
      <ErrorBanner message={error} />
      <Card title="Golden-dataset evaluation" actions={<button className={btn} onClick={() => void run()} disabled={busy}>{busy ? "Running…" : "Run evaluation"}</button>}>
        <p className="text-sm text-slate-600">
          Runs the golden questions through the live pipeline as each listed user. Scores are computed in
          deterministic fallback mode (expected sources and key facts), not by an LLM judge.
        </p>
      </Card>
      {latest && (
        <Card title="Latest run">
          <div className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
            {NUM_KEYS.map((k) => (
              <div key={k}><p className="text-xs uppercase text-slate-500">{k.replaceAll("_", " ")}</p>
                <p className="text-lg font-semibold">{typeof latest.metrics[k] === "number" ? (latest.metrics[k] as number).toFixed(3) : "—"}</p></div>
            ))}
          </div>
          {latest.metrics.security && (
            <div className="mt-4">
              <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Security probes</h3>
              <ul className="flex flex-wrap gap-2">
                {Object.entries(latest.metrics.security.checks).map(([name, ok]) => (
                  <li key={name}><Badge tone={ok ? "green" : "red"}>{ok ? "PASS" : "FAIL"}</Badge> <span className="text-xs">{name}</span></li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}
      <Card title="History">
        <Table head={["Started", "Status", "Mode", "Records", "Overall", "Commit"]}>
          {runs.length === 0 && <tr><td colSpan={6} className="px-2 py-3 text-slate-500">No runs yet.</td></tr>}
          {runs.map((r) => (
            <tr key={r.id}>
              <td className="px-2 py-2">{fmtDate(r.started_at)}</td>
              <td className="px-2 py-2"><Badge tone={r.status === "completed" ? "green" : "amber"}>{r.status}</Badge></td>
              <td className="px-2 py-2">{r.metrics.mode ?? "—"}</td>
              <td className="px-2 py-2">{r.metrics.record_count ?? "—"}</td>
              <td className="px-2 py-2 font-medium">{r.metrics.overall_score?.toFixed(3) ?? "—"}</td>
              <td className="px-2 py-2 text-slate-500">{r.git_sha ?? "—"}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}