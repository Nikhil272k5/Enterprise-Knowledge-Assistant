import { useCallback, useEffect, useState, type FormEvent } from "react";
import { get, post } from "../api";
import { Badge, btn, Card, errMsg, ErrorBanner, input, Table } from "../components/ui";
import type { Group, Organization } from "../types";

const ROLES = ["admin", "employee", "engineering", "hr", "finance", "sales"];

export default function AdminPage() {
  const [org, setOrg] = useState<Organization | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [gName, setGName] = useState("");
  const [gDesc, setGDesc] = useState("");
  const [u, setU] = useState({ email: "", full_name: "", password: "", role: "employee" });

  const load = useCallback(async () => {
    try {
      const [o, g] = await Promise.all([get<Organization>("/admin/organization"), get<Group[]>("/admin/groups")]);
      setOrg(o);
      setGroups(g);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(errMsg(e));
    }
  }

  const addGroup = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => { await post("/admin/groups", { name: gName, description: gDesc }); setGName(""); setGDesc(""); });
  };
  const addUser = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await post("/admin/users", { email: u.email, full_name: u.full_name, password: u.password, roles: [u.role] });
      setU({ email: "", full_name: "", password: "", role: "employee" });
    });
  };
  const setGroupsFor = (userId: string, ids: string[]) => run(() => post(`/admin/users/${userId}/groups`, { group_ids: ids }));
  const setRolesFor = (userId: string, roles: string[]) => run(() => post(`/admin/users/${userId}/roles`, { roles }));

  return (
    <div className="space-y-4">
      <ErrorBanner message={error} />
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Create group">
          <form onSubmit={addGroup} className="space-y-2">
            <input className={input} placeholder="Name (e.g. legal)" value={gName} onChange={(e) => setGName(e.target.value)} required maxLength={100} />
            <input className={input} placeholder="Description" value={gDesc} onChange={(e) => setGDesc(e.target.value)} maxLength={500} />
            <button className={btn}>Create group</button>
          </form>
        </Card>
        <Card title="Create user">
          <form onSubmit={addUser} className="space-y-2">
            <input className={input} type="email" placeholder="Email" value={u.email} onChange={(e) => setU({ ...u, email: e.target.value })} required />
            <input className={input} placeholder="Full name" value={u.full_name} onChange={(e) => setU({ ...u, full_name: e.target.value })} required />
            <input className={input} type="password" autoComplete="new-password" placeholder="Password (12+ chars)" minLength={12} value={u.password} onChange={(e) => setU({ ...u, password: e.target.value })} required />
            <select className={input} value={u.role} onChange={(e) => setU({ ...u, role: e.target.value })}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}
            </select>
            <button className={btn}>Create user</button>
          </form>
        </Card>
      </div>
      <Card title={`Users in ${org?.name ?? "…"}`}>
        <Table head={["User", "Roles", "Groups"]}>
          {org?.users.map((usr) => (
            <tr key={usr.id}>
              <td className="px-2 py-2 font-medium">{usr.full_name}<div className="text-xs font-normal text-slate-500">{usr.email}</div></td>
              <td className="px-2 py-2">
                <div className="flex flex-wrap gap-2">
                  {ROLES.map((r) => (
                    <label key={r} className="flex items-center gap-1 text-xs">
                      <input type="checkbox" checked={usr.roles.includes(r)}
                        onChange={() => void setRolesFor(usr.id, usr.roles.includes(r) ? usr.roles.filter((x) => x !== r) : [...usr.roles, r])} />
                      {r}
                    </label>
                  ))}
                </div>
              </td>
              <td className="px-2 py-2">
                <div className="flex flex-wrap gap-2">
                  {groups.map((g) => (
                    <label key={g.id} className="flex items-center gap-1 text-xs">
                      <input type="checkbox" checked={usr.group_ids.includes(g.id)}
                        onChange={() => void setGroupsFor(usr.id, usr.group_ids.includes(g.id) ? usr.group_ids.filter((x) => x !== g.id) : [...usr.group_ids, g.id])} />
                      {g.name}
                    </label>
                  ))}
                </div>
              </td>
            </tr>
          ))}
        </Table>
      </Card>
      <Card title="Groups">
        <ul className="flex flex-wrap gap-2">{groups.map((g) => <li key={g.id}><Badge tone="slate">{g.name}</Badge></li>)}</ul>
      </Card>
    </div>
  );
}