import type { OrderStatus, OrderStatusHistoryEntry } from "@/api/types";

import "./StatusTimeline.css";

/**
 * The happy path, in order. Cancellation is not a step on it — it is an exit,
 * so it is rendered as a terminal entry rather than a stage that was "reached".
 */
const STAGES: { status: OrderStatus; label: string; note: string }[] = [
  { status: "pending", label: "Placed", note: "We have your order" },
  { status: "confirmed", label: "Confirmed", note: "The kitchen accepted it" },
  { status: "preparing", label: "Preparing", note: "Being cooked now" },
  { status: "on_the_way", label: "On the way", note: "With the courier" },
  { status: "delivered", label: "Delivered", note: "Enjoy" },
];

const timeOf = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function StatusTimeline({
  status,
  history,
}: {
  status: OrderStatus;
  history: OrderStatusHistoryEntry[];
}) {
  const reachedAt = new Map<string, string>();
  for (const entry of history) {
    if (!reachedAt.has(entry.to_status)) reachedAt.set(entry.to_status, entry.created_at);
  }

  const cancelled = status === "cancelled";
  const currentIndex = STAGES.findIndex((stage) => stage.status === status);

  // On a cancelled order the remaining stages will never happen, so listing
  // them as "pending" is noise that implies the order is still moving. Show
  // only what actually occurred, then the exit.
  const visibleStages = cancelled
    ? STAGES.filter((stage) => reachedAt.has(stage.status))
    : STAGES;

  return (
    <ol className="timeline">
      {visibleStages.map((stage, index) => {
        const reached = reachedAt.has(stage.status);
        const isCurrent = !cancelled && index === currentIndex;
        const state = reached ? (isCurrent ? "current" : "done") : "pending";

        return (
          <li className="timeline__step" data-state={state} key={stage.status}>
            <span className="timeline__marker" aria-hidden="true" />
            <div className="timeline__text">
              <p className="timeline__label">{stage.label}</p>
              <p className="timeline__note">
                {reached ? timeOf(reachedAt.get(stage.status)!) : stage.note}
              </p>
            </div>
          </li>
        );
      })}

      {cancelled ? (
        <li className="timeline__step" data-state="cancelled">
          <span className="timeline__marker" aria-hidden="true" />
          <div className="timeline__text">
            <p className="timeline__label">Cancelled</p>
            <p className="timeline__note">
              {reachedAt.has("cancelled") ? timeOf(reachedAt.get("cancelled")!) : ""}
            </p>
          </div>
        </li>
      ) : null}
    </ol>
  );
}
