import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router";
import { useSession } from "../session";
import { navFor } from "../nav";
import { applyTheme, initialTheme, type Theme } from "../theme";
import { Icon } from "./States";
import { TaskAccess } from "./TaskAccess";
import { ACCESS_READ, useApi, type AccessRead } from "../useApi";
import type { Access } from "../useMembership";

export function Layout({ children }: { children: ReactNode }) {
  const { user, signOut } = useSession();
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [menuOpen, setMenuOpen] = useState(false);
  const loc = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const { reload: readAgain } = useApi<Access>(user ? "/tasks/access" : null);
  const [latest, setLatest] = useState<AccessRead | null>(null);      // the answer to the newest question, including one a page asked
  useEffect(() => {
    const read = (e: Event) => { const d = (e as CustomEvent<AccessRead>).detail; setLatest((was) => (was && was.order > d.order ? was : d)); };
    window.addEventListener(ACCESS_READ, read);
    return () => window.removeEventListener(ACCESS_READ, read);
  }, []);
  useEffect(() => applyTheme(theme), [theme]);
  // Move focus to the page on navigation so keyboard and screen-reader users land on the new content.
  // Not on first mount, so the skip link stays the first Tab stop after sign-in.
  const prevPath = useRef(loc.pathname);
  useEffect(() => {
    if (prevPath.current === loc.pathname) return;
    prevPath.current = loc.pathname;
    setMenuOpen(false);
    if (!mainRef.current?.contains(document.activeElement)) mainRef.current?.focus();      // a page that already focused its own content keeps it
    readAgain();      // a grant given or withdrawn since shows from the next page on
  }, [loc.pathname, readAgain]);
  if (!user) return null;
  const next: Theme = theme === "dark" ? "light" : "dark";
  return (
    <div className="shell">
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="topbar">
        <button type="button" className="btn btn-ghost menu-btn" aria-expanded={menuOpen} aria-controls="side-nav" onClick={() => setMenuOpen((o) => !o)}>Menu</button>
        <span className="brand"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5" className="brand-mark" /><path d="M8 12h8M12 8v8" className="brand-cross" /></svg><span className="brand-name">PharmaCortex</span></span>
        <span className="tag">Synthetic data · advisory only</span>
        <span className="spacer" />
        <button type="button" className="btn btn-ghost" onClick={() => setTheme(next)} aria-label={`Switch to ${next} theme`}>
          <Icon name={next === "dark" ? "moon" : "sun"} />
        </button>
        <span className="who"><span className="who-name">{user.username}</span> <span className="role">{user.role} account</span></span>
        <button type="button" className="btn btn-small" onClick={() => signOut()}>Sign out</button>
      </header>
      <nav id="side-nav" className={menuOpen ? "sidenav open" : "sidenav"} aria-label="Main">
        {latest?.access != null && <TaskAccess access={latest.access as Access} />}
        {[...new Set(navFor(user.role).map((n) => n.group))].map((group) => (
          <div key={group} className="nav-group">
            <p id={`nav-${group}`} className="nav-title">{group}</p>
            <ul aria-labelledby={`nav-${group}`}>
              {navFor(user.role).filter((n) => n.group === group).map((n) => (
                <li key={n.path}><NavLink to={n.path} end={n.path === "/"} className={({ isActive }) => (isActive ? "navlink active" : "navlink")}
                  onClick={() => { if (menuOpen) { setMenuOpen(false); mainRef.current?.focus(); } }}>{n.label}</NavLink></li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
      <main id="main" ref={mainRef} tabIndex={-1} className="main">{children}</main>
    </div>
  );
}
