import type { ReactNode } from "react";

import "./Notice.css";

/**
 * Inline message. `tone` carries meaning, not decoration: semantic colour is
 * separate from the brand accent so "this failed" never looks like "this is a
 * promotion".
 */
export function Notice({
  tone = "info",
  children,
}: {
  tone?: "info" | "ok" | "warn" | "error";
  children: ReactNode;
}) {
  return (
    <p className="notice" data-tone={tone} role={tone === "error" ? "alert" : "status"}>
      {children}
    </p>
  );
}
