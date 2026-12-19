import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";

import "./AuthPage.css";

export function SignInPage() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const from = (location.state as { from?: { pathname: string } } | null)?.from?.pathname ?? "/";

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await signIn(String(form.get("username")), String(form.get("password")));
      navigate(from, { replace: true });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : null);
    } finally {
      setBusy(false);
    }
  }

  const fields = error?.fieldErrors() ?? {};
  // Rate limiting is per IP on this endpoint, so the message has to explain the
  // wait rather than look like a wrong password.
  const throttled = error?.code === "THROTTLED";

  return (
    <main className="shell auth">
      <div className="auth__panel">
        <p className="auth__eyebrow">Welcome back</p>
        <h1 className="auth__title">Sign in</h1>

        <form className="auth__form" onSubmit={onSubmit} noValidate>
          <Field
            label="Username"
            name="username"
            autoComplete="username"
            required
            autoFocus
            error={fields["username"]}
          />
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            error={fields["password"]}
          />

          {error ? (
            <Notice tone={throttled ? "warn" : "error"}>
              {throttled
                ? `Too many attempts. Try again in ${error.retryAfterSeconds() ?? 60} seconds.`
                : error.message}
            </Notice>
          ) : null}

          <Button type="submit" variant="primary" busy={busy}>Sign in</Button>
        </form>

        <p className="auth__alt">
          New here? <Link to="/signup">Create an account</Link>
        </p>
      </div>
    </main>
  );
}
