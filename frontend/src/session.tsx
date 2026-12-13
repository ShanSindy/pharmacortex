import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { createClient, type Client } from "./api";

export type Role = "viewer" | "analyst" | "admin";
export interface User { username: string; role: Role }

interface Session {
  user: User | null;
  token: string | null;
  client: Client;
  cache: Map<string, unknown>;
  signIn: (token: string, user: User) => void;
  signOut: (reason?: string) => void;
  notice: string | null;
}

const Ctx = createContext<Session | null>(null);

/** The token lives only in memory (never localStorage), so closing the tab ends the session; sign-out clears all cached data. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const tokenRef = useRef<string | null>(null);
  const cacheRef = useRef(new Map<string, unknown>());
  const [, force] = useState(0);

  const signOut = useCallback((reason?: string) => {
    tokenRef.current = null;
    cacheRef.current.clear();
    setUser(null);
    setNotice(reason ?? null);
    force((n) => n + 1);
  }, []);

  // Sign-in is only reachable from the signed-out state, and every path to that state clears the cache.
  const signIn = useCallback((token: string, u: User) => {
    tokenRef.current = token;
    setNotice(null);
    setUser(u);
  }, []);

  const client = useMemo(() => createClient({ getToken: () => tokenRef.current, onUnauthorized: () => signOut("Your session ended. Please sign in again.") }), [signOut]);

  const value: Session = { user, token: tokenRef.current, client, cache: cacheRef.current, signIn, signOut, notice };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): Session {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession outside SessionProvider");
  return s;
}
