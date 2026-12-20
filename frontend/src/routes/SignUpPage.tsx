import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";

import "./AuthPage.css";

export function SignUpPage() {
  const { signUp } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await signUp({
        username: String(form.get("username")),
        email: String(form.get("email")),
        password: String(form.get("password")),
        password2: String(form.get("password2")),
        phone_number: String(form.get("phone_number") || ""),
        address: String(form.get("address") || ""),
      });
      navigate("/", { replace: true });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : null);
    } finally {
      setBusy(false);
    }
  }

  const fields = error?.fieldErrors() ?? {};

  return (
    <main className="shell auth">
      <div className="auth__panel">
        <p className="auth__eyebrow">Delivery · Tashkent</p>
        <h1 className="auth__title">Create your account</h1>

        <form className="auth__form" onSubmit={onSubmit} noValidate>
          <Field label="Username" name="username" autoComplete="username" required autoFocus
                 error={fields["username"]} />
          <Field label="Email" name="email" type="email" autoComplete="email" required
                 error={fields["email"]} />
          <Field label="Password" name="password" type="password" autoComplete="new-password"
                 required hint="At least 8 characters, not all numbers."
                 error={fields["password"]} />
          <Field label="Repeat password" name="password2" type="password"
                 autoComplete="new-password" required error={fields["password2"]} />
          <Field label="Phone" name="phone_number" inputMode="tel" placeholder="+998901234567"
                 hint="Used by the courier to reach you." error={fields["phone_number"]} />
          <Field label="Address" name="address" autoComplete="street-address"
                 placeholder="Tashkent, Amir Temur 15" error={fields["address"]} />

          {error && Object.keys(fields).length === 0 ? (
            <Notice tone="error">{error.message}</Notice>
          ) : null}

          <Button type="submit" variant="primary" busy={busy}>Create account</Button>
        </form>

        <p className="auth__alt">
          Already have one? <Link to="/signin">Sign in</Link>
        </p>
      </div>
    </main>
  );
}
