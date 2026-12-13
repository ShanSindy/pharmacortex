export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: unknown) {
    super(message);
  }
}

export interface ClientOptions {
  getToken: () => string | null;
  onUnauthorized: () => void;
  fetchImpl?: typeof fetch;
}

export interface Client {
  get<T = unknown>(path: string, signal?: AbortSignal): Promise<T>;
  post<T = unknown>(path: string, body?: unknown): Promise<T>;
}

export function createClient({ getToken, onUnauthorized, fetchImpl }: ClientOptions): Client {
  const f = fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let res: Response;
    try {
      res = await f(`/api${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal, credentials: "omit" });
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      throw new ApiError(0, "The server could not be reached. Check that the PharmaCortex API is running.");
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      if (res.status === 401) onUnauthorized();
      const err = data?.error;
      const message = typeof err?.message === "string" ? err.message : typeof err?.message?.message === "string" ? err.message.message : `Request failed (${res.status})`;
      throw new ApiError(res.status, message, err?.message);
    }
    return data as T;
  }
  return { get: (p, s) => call("GET", p, undefined, s), post: (p, b) => call("POST", p, b ?? {}) };
}
