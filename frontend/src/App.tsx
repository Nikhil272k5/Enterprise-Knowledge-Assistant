import { Navigate, NavLink, Outlet, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import AdminPage from "./pages/AdminPage";
import AuditPage from "./pages/AuditPage";
import ChatPage from "./pages/ChatPage";
import DocumentsPage from "./pages/DocumentsPage";
import EvaluationsPage from "./pages/EvaluationsPage";
import LoginPage from "./pages/LoginPage";
import MetricsPage from "./pages/MetricsPage";

function Shell() {
  const { user, logout } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  const link = ({ isActive }: { isActive: boolean }) =>
    `rounded-md px-3 py-1.5 text-sm font-medium ${isActive ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-200"}`;
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-3">
          <span className="mr-4 text-base font-semibold">Knowledge Assistant</span>
          <nav className="flex flex-wrap gap-1" aria-label="Main">
            <NavLink to="/" end className={link}>Chat</NavLink>
            <NavLink to="/documents" className={link}>Documents</NavLink>
            {user.is_admin && (
              <>
                <NavLink to="/admin" className={link}>Users &amp; groups</NavLink>
                <NavLink to="/audit" className={link}>Audit log</NavLink>
                <NavLink to="/metrics" className={link}>Metrics</NavLink>
                <NavLink to="/evaluations" className={link}>Evaluations</NavLink>
              </>
            )}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm text-slate-600">
            <span title={user.groups.join(", ")}>
              {user.full_name} · {user.organization_name}
            </span>
            <button onClick={logout} className="rounded-md border border-slate-300 px-2.5 py-1 hover:bg-slate-100">
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        <Outlet />
      </main>
    </div>
  );
}

function AdminOnly({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  return user?.is_admin ? <>{children}</> : <Navigate to="/" replace />;
}

export default function App() {
  const { loading } = useAuth();
  if (loading) return <p className="p-8 text-slate-500">Loading…</p>;
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Shell />}>
        <Route index element={<ChatPage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="admin" element={<AdminOnly><AdminPage /></AdminOnly>} />
        <Route path="audit" element={<AdminOnly><AuditPage /></AdminOnly>} />
        <Route path="metrics" element={<AdminOnly><MetricsPage /></AdminOnly>} />
        <Route path="evaluations" element={<AdminOnly><EvaluationsPage /></AdminOnly>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}