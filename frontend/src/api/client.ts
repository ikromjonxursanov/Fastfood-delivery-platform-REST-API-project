import { ApiError, NetworkError, toApiError } from "./errors";
import * as tokens from "./tokens";
import type { TokenPair } from "./types";

const BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
const API = `${BASE_URL}/api/v1`;

/** Values a query parameter may take. Anything empty is dropped from the URL. */
export type QueryValue = string | number | boolean | undefined | null;

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  query?: Readonly<Record<string, QueryValue>>;
  /** Sent as the Idempotency-Key header. See `newIdempotencyKey`. */
  idempotencyKey?: string;
  /** Skip the Authorization header and the refresh dance (login, register). */
  anonymous?: boolean;
  signal?: AbortSignal;
}

/* ------------------------------------------------------- token refreshing */

/**
 * One refresh at a time.
 *
 * A page that fires five requests at once gets five 401s at once. Without this
 * latch each would start its own refresh; the first would rotate the token and
 * blacklist it, and the other four would then present a token the server has
 * just revoked — logging the user out mid-session. They all await the same
 * promise instead.
 */
let refreshInFlight: Promise<string> | null = null;

async function refreshAccessToken(): Promise<string> {
  if (refreshInFlight) return refreshInFlight;

  const refresh = tokens.getRefresh();
  if (!refresh) {
    throw new ApiError({
      code: "NOT_AUTHENTICATED",
      message: "Your session has ended. Please sign in again.",
      status: 401,
    });
  }

  refreshInFlight = (async () => {
    const response = await fetch(`${API}/auth/token/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
    });

    if (!response.ok) {
      tokens.clearTokens();
      throw await toApiError(response);
    }

    const pair = (await response.json()) as TokenPair;
    // The server rotates: the response carries a brand new refresh token and
    // the one we just sent is now blacklisted. Store both or the next refresh
    // fails with a token the server has already revoked.
    if (pair.refresh) tokens.setTokens(pair);
    else tokens.setAccess(pair.access);
    return pair.access;
  })().finally(() => {
    refreshInFlight = null;
  });

  return refreshInFlight;
}

/* --------------------------------------------------------------- requests */

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = new URL(`${API}${path}`, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

async function send(path: string, options: RequestOptions, accessToken: string | null) {
  const headers: Record<string, string> = { Accept: "application/json" };

  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;

  try {
    return await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new NetworkError(cause);
  }
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  let access = options.anonymous ? null : tokens.getAccess();

  // Refresh proactively when the token is already expired: it saves a
  // guaranteed-401 round trip on every request after a tab has been idle.
  if (!options.anonymous && access && tokens.isExpired(access)) {
    try {
      access = await refreshAccessToken();
    } catch {
      access = null;
    }
  }

  let response = await send(path, options, access);

  // Reactive refresh: the token looked valid but the server disagreed (clock
  // skew, a rotation from another tab, a revoked session).
  if (response.status === 401 && !options.anonymous && tokens.getRefresh()) {
    const refreshed = await refreshAccessToken();
    response = await send(path, options, refreshed);
  }

  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;

  return (await response.json()) as T;
}

/* ------------------------------------------------------------ idempotency */

/**
 * A key identifies one *user intent*, not one HTTP attempt.
 *
 * Generate it when the customer presses the button and reuse it for every retry
 * of that press. Generating a fresh key per attempt would defeat the whole
 * mechanism: the server would see two unrelated requests and create two orders.
 */
export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export { ApiError, NetworkError };
