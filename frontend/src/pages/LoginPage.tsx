import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../auth";
import { btn, errMsg, ErrorBanner, input } from "../components/ui";

export default function LoginPage() {
  const { user, login, register } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ email: "", password: "", full_name: "", organization_name: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(f.email, f.password);
      else await register(f);
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto mt-16 w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="mb-1 text-xl font-semibold">Enterprise Knowledge Assistant</h1>
      <p className="mb-4 text-sm text-slate-500">
        {mode === "login" ? "Sign in to ask questions about the documents you are allowed to see." : "Create a new organization and its first administrator."}
      </p>
      <ErrorBanner message={error} />
      <form onSubmit={submit} className="space-y-3">
        {mode === "register" && (
          <>
            <label className="block text-sm">Full name
              <input className={input} value={f.full_name} onChange={set("full_name")} required maxLength={200} />
            </label>
            <label className="block text-sm">Organization name
              <input className={input} value={f.organization_name} onChange={set("organization_name")} required minLength={2} maxLength={200} />
            </label>
          </>
        )}
        <label className="block text-sm">Email
          <input className={input} type="email" autoComplete="username" value={f.email} onChange={set("email")} required />
        </label>
        <label className="block text-sm">Password
          <input className={input} type="password" autoComplete={mode === "login" ? "current-password" : "new-password"}
            value={f.password} onChange={set("password")} required minLength={mode === "register" ? 12 : 1} />
        </label>
        {mode === "register" && <p className="text-xs text-slate-500">At least 12 characters with upper-case, lower-case and a digit.</p>}
        <button className={`${btn} w-full`} disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create organization"}</button>
      </form>
      <button className="mt-3 text-sm text-slate-600 underline" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(null); }}>
        {mode === "login" ? "Create a new organization" : "I already have an account"}
      </button>
    </div>
  );
}