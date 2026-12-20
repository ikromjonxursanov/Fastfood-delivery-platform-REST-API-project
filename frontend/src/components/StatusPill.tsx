import type { OrderStatus } from "@/api/types";

import "./StatusPill.css";

/**
 * Order status as a shape as well as a word.
 *
 * Tone is grouped by what the customer should feel, not one colour per status:
 * live orders are neutral, delivered is positive, cancelled is the accent.
 * Six distinct hues would be a legend to memorise, not information.
 */
const TONE: Record<OrderStatus, "live" | "done" | "stopped"> = {
  pending: "live",
  confirmed: "live",
  preparing: "live",
  on_the_way: "live",
  delivered: "done",
  cancelled: "stopped",
};

export function StatusPill({ status, label }: { status: OrderStatus; label?: string }) {
  return (
    <span className="status-pill" data-tone={TONE[status]}>
      <span className="status-pill__dot" aria-hidden="true" />
      {label ?? status.replace(/_/g, " ")}
    </span>
  );
}
