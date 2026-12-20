import { useEffect, useState, type FormEvent } from "react";

import * as api from "@/api/endpoints";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";

import "./ProfilePage.css";

export function ProfilePage() {
  const { profile, refreshProfile, signOut } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState(false);

  // Clear the confirmation when the user starts editing again.
  useEffect(() => {
    if (!saved) return;
    const timer = window.setTimeout(() => setSaved(false), 4000);
    return () => window.clearTimeout(timer);
  }, [saved]);

  if (!profile) return null;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await api.updateProfile({
        phone_number: String(form.get("phone_number") || ""),
        address: String(form.get("address") || ""),
      });
      await refreshProfile();
      setSaved(true);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : null);
    } finally {
      setBusy(false);
    }
  }

  const fields = error?.fieldErrors() ?? {};

  return (
    <main className="shell profile">
      <h1 className="profile__title">Your details</h1>
      <p className="profile__role">
        Signed in as {profile.user.username} · {profile.role_display}
      </p>

      <form className="profile__form" onSubmit={onSubmit} noValidate>
        <Field
          label="Phone"
          name="phone_number"
          defaultValue={profile.phone_number}
          inputMode="tel"
          placeholder="+998901234567"
          hint="The courier calls this number."
          error={fields["phone_number"]}
        />
        <Field
          label="Delivery address"
          name="address"
          defaultValue={profile.address}
          autoComplete="street-address"
          placeholder="Tashkent, Amir Temur 15"
          error={fields["address"]}
        />

        {error && Object.keys(fields).length === 0 ? (
          <Notice tone="error">{error.message}</Notice>
        ) : null}
        {saved ? <Notice tone="ok">Saved</Notice> : null}

        <div className="profile__actions">
          <Button type="submit" variant="primary" busy={busy}>Save</Button>
          <Button type="button" variant="quiet" onClick={() => void signOut()}>
            Sign out
          </Button>
        </div>
      </form>
    </main>
  );
}
