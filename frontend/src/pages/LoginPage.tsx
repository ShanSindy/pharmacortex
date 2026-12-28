import { useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { useSession, type Role } from "../session";
import { Icon } from "../components/States";

export function LoginPage() {
  const { client, signIn, notice } = useSession();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) { setError("Enter your username and password."); return; }
    setBusy(true); setError(null);
    try {
      const r = await client.post<{ access_token: string; role: Role }>("/auth/login", { username: username.trim(), password });
      setPassword("");
      signIn(r.access_token, { username: username.trim(), role: r.role });
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 429 ? "Too many failed attempts. The account is locked for 15 minutes." : err.message) : "Sign-in failed.");
    } finally { setBusy(false); }
  }

  return (
    <main className="login" id="main">
      <form className="login-card" onSubmit={submit} noValidate aria-describedby="login-note">
        <h1 className="login-title"><svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5" className="brand-mark" /><path d="M8 12h8M12 8v8" className="brand-cross" /></svg>PharmaCortex</h1>
        <p className="muted" id="login-note">Pharmacy operations intelligence on synthetic data. Advisory only; not clinical software.</p>
        {notice && <div className="banner banner-info" role="status"><Icon name="info" /> {notice}</div>}
        {error && <div className="banner banner-error" role="alert"><Icon name="alert" /> {error}</div>}
        <label htmlFor="u">Username</label>
        <input id="u" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} maxLength={64} required />
        <label htmlFor="p">Password</label>
        <input id="p" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} maxLength={256} required />
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}
