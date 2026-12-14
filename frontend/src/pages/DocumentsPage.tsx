import { useCallback, useEffect, useState, type FormEvent } from "react";
import { del, get, post, upload } from "../api";
import { useAuth } from "../auth";
import { Badge, btn, btnSecondary, Card, errMsg, ErrorBanner, fmtDate, input, Table } from "../components/ui";
import type { DocumentItem, Group } from "../types";

const tone = { ready: "green", failed: "red", pending: "amber", processing: "amber" } as const;

export default function DocumentsPage() {
  const { user } = useAuth();
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [visibility, setVisibility] = useState<"restricted" | "public">("restricted");

  const load = useCallback(async () => {
    try {
      setDocs(await get<DocumentItem[]>("/documents"));
      if (user?.is_admin) setGroups(await get<Group[]>("/admin/groups"));
    } catch (e) {
      setError(errMsg(e));
    }
  }, [user?.is_admin]);
  useEffect(() => { void load(); }, [load]);
  // poll while something is still being ingested
  const pending = docs.some((d) => d.status === "pending" || d.status === "processing");
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(() => void load(), 2000);
    return () => clearInterval(t);
  }, [pending, load]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append("file", file);
    if (title.trim()) form.append("title", title.trim());
    form.append("group_ids", selected.join(","));
    form.append("visibility", visibility);
    try {
      await upload("/documents/upload", form);
      setFile(null);
      setTitle("");
      setSelected([]);
      (document.getElementById("file") as HTMLInputElement | null)?.setAttribute("value", "");
      await load();
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  }

  async function updatePermissions(d: DocumentItem, groupIds: string[], vis: "restricted" | "public") {
    try {
      await post(`/documents/${d.id}/permissions`, { group_ids: groupIds, visibility: vis });
      await load();
    } catch (err) {
      setError(errMsg(err));
    }
  }

  async function remove(d: DocumentItem) {
    if (!window.confirm(`Delete "${d.title}"? This removes all of its chunks.`)) return;
    try {
      await del(`/documents/${d.id}`);
      await load();
    } catch (err) {
      setError(errMsg(err));
    }
  }

  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  return (
    <div className="space-y-4">
      <ErrorBanner message={error} />
      {user?.is_admin && (
        <Card title="Upload a document">
          <form onSubmit={submit} className="grid gap-3 md:grid-cols-2">
            <label className="text-sm">File (PDF, DOCX, TXT, MD · max 25 MB)
              <input id="file" className={input} type="file" accept=".pdf,.docx,.txt,.md,.markdown" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />
            </label>
            <label className="text-sm">Title (optional)
              <input className={input} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
            </label>
            <fieldset className="text-sm">
              <legend className="mb-1">Who can read it</legend>
              <div className="flex flex-wrap gap-3">
                {groups.map((g) => (
                  <label key={g.id} className="flex items-center gap-1">
                    <input type="checkbox" checked={selected.includes(g.id)} onChange={() => toggle(g.id)} /> {g.name}
                  </label>
                ))}
              </div>
              <p className="mt-1 text-xs text-slate-500">With no group selected the document is visible to administrators only.</p>
            </fieldset>
            <label className="text-sm">Visibility
              <select className={input} value={visibility} onChange={(e) => setVisibility(e.target.value as "restricted" | "public")}>
                <option value="restricted">Restricted to the selected groups</option>
                <option value="public">Public within the organization</option>
              </select>
            </label>
            <div><button className={btn} disabled={busy || !file}>{busy ? "Uploading…" : "Upload"}</button></div>
          </form>
        </Card>
      )}
      <Card title="Documents you can access">
        <Table head={["Title", "Type", "Status", "Access", "Added", ""]}>
          {docs.length === 0 && <tr><td className="px-2 py-3 text-slate-500" colSpan={6}>No documents yet.</td></tr>}
          {docs.map((d) => (
            <tr key={d.id}>
              <td className="px-2 py-2 font-medium">{d.title}<div className="text-xs font-normal text-slate-500">{d.original_filename}</div></td>
              <td className="px-2 py-2 uppercase">{d.file_type}</td>
              <td className="px-2 py-2">
                <Badge tone={tone[d.status]}>{d.status}</Badge>
                {d.status === "ready" && d.chunk_count !== null && <span className="ml-1 text-xs text-slate-500">{d.chunk_count} chunks</span>}
                {d.status_detail && <div className="text-xs text-red-600">{d.status_detail}</div>}
              </td>
              <td className="px-2 py-2">
                {d.visibility === "public" ? <Badge tone="blue">public</Badge> : d.group_names.length ? d.group_names.join(", ") : <span className="text-slate-500">admins only</span>}
                {user?.is_admin && (
                  <details className="mt-1 text-xs">
                    <summary className="cursor-pointer text-slate-600 underline">Edit access</summary>
                    <div className="mt-1 flex flex-wrap gap-2">
                      {groups.map((g) => (
                        <label key={g.id} className="flex items-center gap-1">
                          <input type="checkbox" checked={d.group_ids.includes(g.id)}
                            onChange={() => void updatePermissions(d, d.group_ids.includes(g.id) ? d.group_ids.filter((x) => x !== g.id) : [...d.group_ids, g.id], d.visibility)} />
                          {g.name}
                        </label>
                      ))}
                      <label className="flex items-center gap-1">
                        <input type="checkbox" checked={d.visibility === "public"}
                          onChange={(e) => void updatePermissions(d, d.group_ids, e.target.checked ? "public" : "restricted")} /> public
                      </label>
                    </div>
                  </details>
                )}
              </td>
              <td className="px-2 py-2 text-slate-500">{fmtDate(d.created_at)}</td>
              <td className="px-2 py-2 text-right">{user?.is_admin && <button className={btnSecondary} onClick={() => void remove(d)}>Delete</button>}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}