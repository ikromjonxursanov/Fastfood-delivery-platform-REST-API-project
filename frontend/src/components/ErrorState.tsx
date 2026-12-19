import { ApiError } from "@/api/errors";

import { Button } from "./Button";
import "./ErrorState.css";

/**
 * Whole-screen failure.
 *
 * The copy is chosen by error code, not by status: the user needs to know
 * whether to retry, sign in, or stop. The request id is shown for anything
 * server-side so support can find the exact log line.
 */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const api = error instanceof ApiError ? error : null;

  const title = (() => {
    if (!api) return "Something went wrong";
    switch (api.code) {
      case "SERVICE_UNAVAILABLE":
        return "Can't reach the kitchen";
      case "NOT_FOUND":
        return "Not found";
      case "PERMISSION_DENIED":
        return "You don't have access to this";
      case "THROTTLED":
        return "Too many requests";
      default:
        return "Something went wrong";
    }
  })();

  const retryAfter = api?.retryAfterSeconds();

  return (
    <div className="error-state">
      <h2 className="error-state__title">{title}</h2>
      <p className="error-state__body">
        {api?.message ?? "An unexpected error occurred."}
        {retryAfter ? ` Try again in ${retryAfter} seconds.` : ""}
      </p>
      {onRetry ? (
        <Button variant="secondary" onClick={onRetry}>Try again</Button>
      ) : null}
      {api?.requestId ? (
        <p className="error-state__ref">Reference {api.requestId}</p>
      ) : null}
    </div>
  );
}
