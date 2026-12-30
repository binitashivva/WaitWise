// A thin wrapper around fetch. The backend decides everything (Rule 1): this file only talks to
// it and reports what came back -- it never works out queue order, estimates or permissions.

const TIMEOUT_MS = 15_000;

/** A clean, typed error the backend returned (never internal error text). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fields?: string[];

  constructor(status: number, code: string, message: string, fields?: string[]) {
    super(message);
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

/** A dropped connection or a timeout: the server may or may not have acted. Callers must treat
 * this exactly like the server's own "not confirmed" answer -- never report failure outright. */
export class UnknownResultError extends Error {}

let csrfToken: string | null = null;
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

type LastOkListener = () => void;
let lastOkAt = Date.now();
const lastOkListeners = new Set<LastOkListener>();

export function getLastOkAt(): number {
  return lastOkAt;
}

export function onNetworkOk(listener: LastOkListener): () => void {
  lastOkListeners.add(listener);
  return () => lastOkListeners.delete(listener);
}

function markOk(): void {
  lastOkAt = Date.now();
  for (const listener of lastOkListeners) listener();
}

export interface RequestOptions {
  method?: "GET" | "HEAD" | "POST" | "PATCH" | "PUT";
  body?: unknown;
  /** True for a background poll or an automatic refetch (focus/reconnect/retry): the server
   * does not count this as user activity, so the idle timeout is unaffected. */
  auto?: boolean;
  signal?: AbortSignal;
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && method !== "HEAD" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  if (options.auto && (method === "GET" || method === "HEAD")) headers["X-Auto-Refresh"] = "1";

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
  const signal = options.signal
    ? mergeSignals(options.signal, controller.signal)
    : controller.signal;

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal,
    });
  } catch (error) {
    // A network error or our own timeout: the request's outcome is genuinely unknown.
    throw new UnknownResultError(error instanceof Error ? error.message : "network error");
  } finally {
    clearTimeout(timeout);
  }

  if (response.status >= 500 || response.status === 503) {
    // 503 ("not confirmed", "unavailable") and any 5xx: treat exactly like an unknown result.
    const body = await safeJson(response);
    throw new UnknownResultError(body?.error?.message ?? `server error (${response.status})`);
  }
  if (!response.ok) {
    const body = await safeJson(response);
    const error = body?.error;
    throw new ApiError(response.status, error?.code ?? "unknown", error?.message ?? "request failed",
      error?.fields);
  }
  markOk();
  if (response.status === 204) return undefined as T;
  return (await safeJson(response)) as T;
}

async function safeJson(response: Response): Promise<any> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function mergeSignals(a: AbortSignal, b: AbortSignal): AbortSignal {
  if (typeof AbortSignal.any === "function") return AbortSignal.any([a, b]);
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  a.addEventListener("abort", onAbort);
  b.addEventListener("abort", onAbort);
  return controller.signal;
}
