import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";
import { useSession } from "./session";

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
      (d) => { cache.set(path, d); setState({ data: d, error: null, loading: false }); },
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
  // marked as loading at once, not when the effect runs: in between, the old answer would look current
  const reload = useCallback(() => { if (path) cache.delete(path); setState((s) => ({ ...s, loading: !!path })); setTick((t) => t + 1); }, [path, cache]);
  return { ...state, reload };
}
