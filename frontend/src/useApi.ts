import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";
import { useSession } from "./session";

/** Announced whenever reading the reader's task access has ended, well or badly, by whichever part of the page asked, so the sidebar never keeps an older answer.
 * `order` is when it was asked for: replies can arrive out of turn. */
export const ACCESS_READ = "pharmacortex:access-read";
export interface AccessRead { access: unknown; order: number }
let accessReads = 0;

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
    const order = path === "/tasks/access" ? ++accessReads : 0;
    const announce = (access: unknown) => { if (order) window.dispatchEvent(new CustomEvent<AccessRead>(ACCESS_READ, { detail: { access, order } })); };
    client.get<T>(path, ctl.signal).then(
      (d) => {
        cache.set(path, d); setState({ data: d, error: null, loading: false });
        announce(d);
      },
      (e) => {
        if ((e as Error).name === "AbortError") return;
        // refused or gone: what was read before must not stay on screen or in the cache
        const withdrawn = e instanceof ApiError && (e.status === 403 || e.status === 404);
        if (withdrawn) cache.delete(path);
        announce(null);      // what could not be read is not stated
        setState((s) => ({ data: withdrawn ? null : s.data, error: e instanceof ApiError ? e.message : "Unexpected error", loading: false }));
      },
    );
    return () => ctl.abort();
  }, [path, tick, client, cache]);
  // marked as loading at once, not when the effect runs: in between, the old answer would look current
  const reload = useCallback(() => { if (path) cache.delete(path); setState((s) => ({ ...s, loading: !!path })); setTick((t) => t + 1); }, [path, cache]);
  return { ...state, reload };
}
