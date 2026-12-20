import { Navigate, useLocation } from "react-router-dom";

import { Spinner } from "@/components/Spinner";

import { useAuth } from "./AuthContext";

/**
 * Gate for routes that need a session.
 *
 * This is a *rendering* guard, not a security boundary: every protected
 * endpoint re-checks authentication and ownership server-side. Removing this
 * component would make the app ugly, not insecure.
 */
export function RequireAuth({ children }: { children: React.ReactElement }) {
  const { profile, loading } = useAuth();
  const location = useLocation();

  if (loading) return <Spinner label="Loading your account" />;

  if (!profile) {
    // Remember where they were headed so sign-in can return them there.
    return <Navigate to="/signin" replace state={{ from: location }} />;
  }

  return children;
}
