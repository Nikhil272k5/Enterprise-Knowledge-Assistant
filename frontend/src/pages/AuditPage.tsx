import { useCallback, useEffect, useState } from "react";
import { get } from "../api";
import { Badge, btnSecondary, Card, errMsg, ErrorBanner, fmtDate, input, Table } from "../components/ui";
import type { AuditLog } from "../types";

const tone = { allowed: "green", refused: "amber", blocked: "red", error: "red" } as const;

export default function AuditPage() {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [decision, setDecision] = useState("");
  const [eventType, setEventType] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const q = new URLSearchParams({ limit: "100" });
    if (decision) q.set("decision", decision);
    if (eventType) q.set("event_type", eventType);
    try {
      setLogs(await get<AuditLog[]>(`/audit/logs?${q}`));
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    }
  }, [decision, eventType]);
  useEffect(() => { void load(); }, [load]);

  return (
    <Card title="Audit log (this organization only)" actions={<button className={btnSecondary} onClick={() => void load()}>Refresh</button>}>
      <ErrorBanner message={error} />
      <div className="mb-3 flex flex-wrap gap-2">
        <select aria-label="Decision" className={`${input} w-40`} value={decision} onChange={(e) => setDecision(e.target.value)}>
          <option value="">All decisions</option>
          {["allowed", "refused", "blocked", "error"].map((d) => <option key={d}>{d}</option>)}
        </select>
        <select aria-label="Event type" className={`${input} w-56`} value={eventType} onChange={(e) => setEventType(e.target.value)}>
          <option value="">All events</option>
          {["chat_query", "login", "register", "document_uploaded", "document_deleted", "document_permissions_changed", "user_groups_changed", "user_roles_changed", "evaluation_run"].map((d) => <option key={d}>{d}</option>)}
        </select>
      </div>
      <Table head={["Time", "Event", "Decision", "Question", "Docs", ""]}>
        {logs.length === 0 && <tr><td className="px-2 py-3 text-slate-500" colSpan={6}>No matching events.</td></tr>}
        {logs.map((l) => (
          <>
            <tr key={l.id}>
              <td className="whitespace-nowrap px-2 py-2 text-slate-500">{fmtDate(l.created_at)}</td>
              <td className="px-2 py-2">{l.event_type}</td>
              <td className="px-2 py-2"><Badge tone={tone[l.decision as keyof typeof tone] ?? "slate"}>{l.decision}</Badge></td>
              <td className="max-w-xs truncate px-2 py-2" title={l.query_text ?? ""}>{l.query_text ?? "—"}</td>
              <td className="px-2 py-2">{l.document_ids.length}</td>
              <td className="px-2 py-2 text-right"><button className="text-xs underline" onClick={() => setOpen(open === l.id ? null : l.id)}>{open === l.id ? "Hide" : "Details"}</button></td>
            </tr>
            {open === l.id && (
              <tr key={`${l.id}-d`}><td colSpan={6} className="bg-slate-50 px-2 py-2">
                <pre className="overflow-auto text-xs">{JSON.stringify({ user_id: l.user_id, document_ids: l.document_ids, chunk_ids: l.chunk_ids, access_groups_used: l.access_groups_used, metadata: l.metadata }, null, 2)}</pre>
              </td></tr>
            )}
          </>
        ))}
      </Table>
    </Card>
  );
}