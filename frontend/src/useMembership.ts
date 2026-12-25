import { useEffect, useRef } from "react";
import { useSession } from "./session";
import { useApi } from "./useApi";

export interface Access { username: string; admin: boolean; locations: string[]; supervises: string[] }

/** The reader's task team locations. When they change, everything cached is dropped. */
export function useMembership() {
  const access = useApi<Access>("/tasks/access");
  const { cache } = useSession();
  const mine = access.data?.locations.join();
  const known = useRef(mine);
  useEffect(() => {
    if (known.current !== undefined && known.current !== mine) cache.clear();
    known.current = mine;
  }, [mine, cache]);
  return { ...access, mine };
}

export type Membership = ReturnType<typeof useMembership>;

/** An answer is shown only if it is fresh, succeeded and is for exactly the reader's locations: a cached or earlier zero is never presented as current. */
export function useScoped<T extends { locations: string[] }>(path: string, who: Membership) {
  const { data, error, loading, reload } = useApi<T>(path);
  const { mine, reload: askAgain } = who;
  const scope = data?.locations.join();
  useEffect(() => {
    if (mine !== undefined && (error || (scope !== undefined && scope !== mine))) askAgain();
  }, [error, scope, mine, askAgain]);
  const known = useRef(mine);
  useEffect(() => {
    if (known.current !== undefined && known.current !== mine) reload();      // an answer read under the old membership is read again
    known.current = mine;
  }, [mine, reload]);
  return { data: !error && !loading && scope === mine ? data : null, error, reload };
}
