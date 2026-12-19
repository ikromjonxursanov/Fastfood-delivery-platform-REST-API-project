import type { ButtonHTMLAttributes, ReactNode } from "react";

import "./Button.css";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** `primary` is the page's single filled action — at most one per screen. */
  variant?: "primary" | "secondary" | "quiet";
  busy?: boolean;
  children: ReactNode;
}

export function Button({ variant = "secondary", busy = false, children, ...rest }: Props) {
  return (
    <button
      {...rest}
      className={`btn btn--${variant} ${rest.className ?? ""}`}
      // A busy button must not be re-pressed; the label still reads as itself
      // so the control does not appear to change identity mid-action.
      disabled={rest.disabled || busy}
      aria-busy={busy || undefined}
    >
      {busy ? <span className="btn__spinner" aria-hidden="true" /> : null}
      <span>{children}</span>
    </button>
  );
}
