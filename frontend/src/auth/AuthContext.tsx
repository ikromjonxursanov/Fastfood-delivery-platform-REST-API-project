import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import * as api from "@/api/endpoints";
import { ApiError } from "@/api/errors";
import * as tokens from "@/api/tokens";
import type { Profile } from "@/api/types";

interface AuthState {
  profile: Profile | null;
  /** True until the first profile fetch settles, so routes don't flash. */
  loading: boolean;
  signIn: (username: string, password: string) => Promise<void>;
  signUp: (payload: api.RegisterPayload) => Promise<void>;
  signOut: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);

  const loadProfile = useCallback(async () => {
    if (!tokens.getAccess() && !tokens.getRefresh()) {
      setProfile(null);
      setLoading(false);
      return;
    }
    try {
      // The profile is fetched from the server rather than decoded out of the
      // token: claims are a snapshot, and a stale one would render the wrong
      // name and role after an admin changes them.
      setProfile(await api.getProfile());
    } catch (error) {
      if (error instanceof ApiError && error.isAuthProblem) tokens.clearTokens();
      setProfile(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  // Another tab signing in or out must not leave this one on a stale session.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key?.startsWith("fastfood.")) void loadProfile();
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [loadProfile]);

  const signIn = useCallback(
    async (username: string, password: string) => {
      tokens.setTokens(await api.login(username, password));
      setProfile(await api.getProfile());
    },
    [],
  );

  const signUp = useCallback(
    async (payload: api.RegisterPayload) => {
      await api.register(payload);
      // Registration returns the profile but no tokens, so sign in straight
      // after: a customer who just created an account should not have to type
      // the same password again.
      tokens.setTokens(await api.login(payload.username, payload.password));
      setProfile(await api.getProfile());
    },
    [],
  );

  const signOut = useCallback(async () => {
    const refresh = tokens.getRefresh();
    try {
      // Blacklist the refresh token server-side. If that call fails the local
      // session still ends — never leave someone signed in because a network
      // blip stopped the bookkeeping.
      if (refresh) await api.logout(refresh);
    } catch {
      /* intentionally ignored */
    } finally {
      tokens.clearTokens();
      setProfile(null);
    }
  }, []);

  const value = useMemo<AuthState>(
    () => ({ profile, loading, signIn, signUp, signOut, refreshProfile: loadProfile }),
    [profile, loading, signIn, signUp, signOut, loadProfile],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}
