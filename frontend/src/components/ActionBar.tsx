import type { ReactNode } from "react";

import "./ActionBar.css";

/**
 * The sticky bar that carries the screen's single filled action.
 *
 * It stays visible because the decision it supports — "is this what I want to
 * pay?" — is the only one on the page, and scrolling a long menu should never
 * put it out of reach.
 */
export function ActionBar({ caption, amount, children }: {
  caption: string;
  amount: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="actionbar">
      <div className="shell actionbar__inner">
        <div className="actionbar__meta">
          <p className="actionbar__caption">{caption}</p>
          <p className="actionbar__amount tabular" aria-live="polite">{amount}</p>
        </div>
        {children}
      </div>
    </div>
  );
}
