import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";
import { useSession } from "./session";

/** Announced whenever the reader's task access has just been read, by whichever part of the page asked, so the sidebar never keeps an older answer. */
export const ACCESS_READ = "pharmacortex:access-read";

export interface ApiState<T> { data: T | null; error: string | null; loading: boolean; reload: () => void }

/** GET with abort on unmount, per-session cache (cleared on sign-out) and explicit loading/error states. */
export function useApi<T>(path: string | null): ApiState<T> {
  const { client, cache } = useSession();
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>(() => ({ data: path ? ((cache.get(path) as T) ?? null) : null, error: null, loading: !!path }));
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    const ctl = new AbortController();
    setState((s) => ({ data: (cache.get(path) as T) ?? s.data, error: null, loading: true }));
    client.get<T>(path, ctl.signal).then(
      (d) => {
        cache.set(path, d); setState({ data: d, error: null, loading: false });
        if (path === "/tasks/access") window.dispatchEvent(new CustomEvent(ACCESS_READ, { detail: d }));
      },
      (e) => {
        if ((e as Error).name === "AbortError") return;
        // refused or gone: what was read before must not stay on screen or in the cache
        const withdrawn = e instanceof ApiError && (e.status === 403 || e.status === 404);
        if (withdrawn) cache.delete(path);
        setState((s) => ({ data: withdrawn ? null : s.data, error: e instanceof ApiError ? e.message : "Unexpected error", loading: false }));
      },
    );
    return () => ctl.abort();
  }, [path, tick, client, cache]);
  const reload = useCallback(() => { if (path) cache.delete(path); setTick((t) => t + 1); }, [path, cache]);
  return { ...state, reload };
}
