import type { TokenPair } from "./types";

/**
 * Token storage.
 *
 * `localStorage` is a deliberate trade-off, not an oversight. The secure
 * alternative is httpOnly cookies, which this API does not issue — it is a
 * stateless Bearer-token API, so the token has to live somewhere JavaScript can
 * read it. The mitigations that actually matter here are a short access-token
 * lifetime (15 minutes), refresh rotation with blacklisting, and not having an
 * XSS hole in the first place: no `dangerouslySetInnerHTML`, no `eval`, and a
 * strict CSP in `nginx.conf`.
 */

const ACCESS_KEY = "fastfood.access";
const REFRESH_KEY = "fastfood.refresh";

type Listener = () => void;
const listeners = new Set<Listener>();

function notify(): void {
  for (const listener of listeners) listener();
}

export function subscribe(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getAccess(): string | null {
  return localStorage.getItem(ACCESS_KEY);
}

export function getRefresh(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

export function setTokens(pair: TokenPair): void {
  localStorage.setItem(ACCESS_KEY, pair.access);
  // Rotation is on server-side: the refresh token that came back is the only
  // one that still works. Keeping the old one guarantees a 401 on next use.
  localStorage.setItem(REFRESH_KEY, pair.refresh);
  notify();
}

export function setAccess(access: string): void {
  localStorage.setItem(ACCESS_KEY, access);
  notify();
}

export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  notify();
}

export interface AccessClaims {
  user_id?: number;
  username?: string;
  /** Rendering only. Authorisation is always re-checked server-side. */
  role?: string;
  exp?: number;
}

/**
 * Read the claims out of an access token.
 *
 * Decoding is not verifying: this payload is attacker-controllable by anyone
 * who can write to localStorage. Use it to choose which menu to draw, never to
 * decide what the user may do — the server re-reads the role from the database
 * on every request.
 */
export function readClaims(token: string | null): AccessClaims | null {
  if (!token) return null;
  const payload = token.split(".")[1];
  if (!payload) return null;
  try {
    const json = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
    return JSON.parse(json) as AccessClaims;
  } catch {
    return null;
  }
}

/** True when the token is missing or expires within `skewSeconds`. */
export function isExpired(token: string | null, skewSeconds = 15): boolean {
  const claims = readClaims(token);
  if (!claims?.exp) return true;
  return claims.exp * 1000 <= Date.now() + skewSeconds * 1000;
}
