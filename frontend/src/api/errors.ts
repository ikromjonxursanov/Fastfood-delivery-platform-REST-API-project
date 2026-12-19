import type { ErrorCode, ErrorEnvelope } from "./types";

/**
 * Every API failure arrives as one envelope, so every failure becomes one
 * error type. UI code branches on `code`; `message` is for display only and is
 * free to change or be translated.
 */
export class ApiError extends Error {
  readonly code: ErrorCode;
  readonly status: number;
  readonly details: Record<string, unknown>;
  /** Correlation id — show it when reporting a problem; it finds the log line. */
  readonly requestId: string;

  constructor(args: {
    code: ErrorCode;
    message: string;
    status: number;
    details?: Record<string, unknown>;
    requestId?: string;
  }) {
    super(args.message);
    this.name = "ApiError";
    this.code = args.code;
    this.status = args.status;
    this.details = args.details ?? {};
    this.requestId = args.requestId ?? "";
  }

  /** Field-level errors, ready to hang off form inputs. */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const [field, value] of Object.entries(this.details)) {
      if (Array.isArray(value) && typeof value[0] === "string") out[field] = value[0];
      else if (typeof value === "string") out[field] = value;
    }
    return out;
  }

  /** Statuses this order may actually move to, when the server rejected a jump. */
  allowedStatuses(): string[] {
    const allowed = this.details["allowed_statuses"];
    return Array.isArray(allowed) ? allowed.map(String) : [];
  }

  /** Dish id → reason, for OUT_OF_STOCK. */
  unavailableItems(): Record<string, string> {
    const items = this.details["items"];
    if (items && typeof items === "object" && !Array.isArray(items)) {
      return Object.fromEntries(
        Object.entries(items as Record<string, unknown>).map(([k, v]) => [k, String(v)]),
      );
    }
    return {};
  }

  retryAfterSeconds(): number | null {
    const value = this.details["retry_after_seconds"];
    return typeof value === "number" ? value : null;
  }

  get isAuthProblem(): boolean {
    return this.code === "NOT_AUTHENTICATED" || this.code === "AUTHENTICATION_FAILED";
  }
}

/** The network never reached the API (offline, DNS, CORS, server down). */
export class NetworkError extends ApiError {
  constructor(cause: unknown) {
    super({
      code: "SERVICE_UNAVAILABLE",
      message: "Can't reach the server. Check your connection and try again.",
      status: 0,
      details: { cause: String(cause) },
    });
    this.name = "NetworkError";
  }
}

function isEnvelope(body: unknown): body is ErrorEnvelope {
  if (typeof body !== "object" || body === null) return false;
  const candidate = body as { success?: unknown; error?: unknown };
  return (
    candidate.success === false &&
    typeof candidate.error === "object" &&
    candidate.error !== null
  );
}

/**
 * Turn any non-2xx response into an ApiError.
 *
 * A non-enveloped body is still possible — an nginx 502 page, a gateway
 * timeout, anything that never reached Django — so the fallback never assumes
 * our own error shape.
 */
export async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (isEnvelope(body)) {
    return new ApiError({
      code: body.error.code,
      message: body.error.message,
      status: response.status,
      details: body.error.details,
      requestId: body.error.request_id,
    });
  }

  return new ApiError({
    code: response.status >= 500 ? "SERVICE_UNAVAILABLE" : "VALIDATION_ERROR",
    message:
      response.status >= 500
        ? "The server had a problem. Please try again in a moment."
        : "The request could not be processed.",
    status: response.status,
    requestId: response.headers.get("X-Request-ID") ?? "",
  });
}
