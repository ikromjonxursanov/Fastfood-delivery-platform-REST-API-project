/**
 * Types mirroring the OpenAPI schema at /api/schema/.
 *
 * Money is always a `string` here, exactly as the API sends it ("35000.00").
 * It is never typed as `number`: JSON numbers are IEEE-754 doubles and cannot
 * represent every decimal amount exactly, so a total that round-trips through
 * `number` can come back a tiyin short. Arithmetic happens in integer minor
 * units — see `money.ts`.
 */

/** Stable machine-readable error codes. Branch on these, never on messages. */
export type ErrorCode =
  | "VALIDATION_ERROR"
  | "PARSE_ERROR"
  | "NOT_AUTHENTICATED"
  | "AUTHENTICATION_FAILED"
  | "PERMISSION_DENIED"
  | "NOT_FOUND"
  | "METHOD_NOT_ALLOWED"
  | "NOT_ACCEPTABLE"
  | "UNSUPPORTED_MEDIA_TYPE"
  | "THROTTLED"
  | "CONFLICT"
  | "INVALID_STATUS_TRANSITION"
  | "OUT_OF_STOCK"
  | "IDEMPOTENCY_KEY_REQUIRED"
  | "IDEMPOTENCY_KEY_REUSE"
  | "IDEMPOTENCY_IN_PROGRESS"
  | "PROMO_INVALID"
  | "PROMO_EXPIRED"
  | "PROMO_EXHAUSTED"
  | "PROMO_NOT_ELIGIBLE"
  | "PAYMENT_FAILED"
  | "PAYMENT_ALREADY_SETTLED"
  | "SERVICE_UNAVAILABLE"
  | "INTERNAL_SERVER_ERROR";

export interface ErrorEnvelope {
  success: false;
  error: {
    code: ErrorCode;
    message: string;
    details: Record<string, unknown>;
    request_id: string;
  };
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

/* ------------------------------------------------------------------ auth */

export type Role = "admin" | "manager" | "courier" | "customer";

export interface User {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
}

export interface Profile {
  id: number;
  user: User;
  role: Role;
  role_display: string;
  phone_number: string;
  address: string;
  created_at: string;
}

export interface TokenPair {
  access: string;
  refresh: string;
}

/* ------------------------------------------------------------------ menu */

export interface Tag {
  id: number;
  name: string;
  slug: string;
}

export interface Category {
  id: number;
  name: string;
  slug: string;
  description: string;
  is_active: boolean;
  display_order: number;
  item_count: number;
  created_at: string;
}

export interface MenuItem {
  id: number;
  category: number;
  category_name: string;
  category_slug: string;
  name: string;
  description: string;
  /** Decimal string, e.g. "35000.00". */
  price: string;
  preparation_time: number;
  image: string | null;
  stock: number;
  is_available: boolean;
  is_archived: boolean;
  in_stock: boolean;
  tags: Tag[];
  created_at: string;
  updated_at: string;
}

/* ---------------------------------------------------------------- orders */

export type OrderStatus =
  | "pending"
  | "confirmed"
  | "preparing"
  | "on_the_way"
  | "delivered"
  | "cancelled";

export interface OrderItem {
  id: number;
  menu_item_id: number | null;
  /** Snapshot taken at checkout: safe to render for historical orders. */
  item_name: string;
  item_description: string;
  quantity: number;
  unit_price: string;
  subtotal: string;
}

export interface OrderStatusHistoryEntry {
  id: number;
  from_status: string;
  to_status: OrderStatus;
  changed_by: string | null;
  reason: string;
  created_at: string;
}

export interface Payment {
  id: string;
  amount: string;
  method: "cash" | "card";
  status: "pending" | "succeeded" | "failed" | "refunded";
  provider_reference: string;
  paid_at: string | null;
  created_at: string;
}

export interface Order {
  /** UUID. The integer primary key is never exposed. */
  id: string;
  customer: string;
  courier: string | null;
  status: OrderStatus;
  status_display: string;
  /** Drives which actions the UI offers — do not reimplement the state machine. */
  allowed_next_statuses: OrderStatus[];
  phone_number: string;
  delivery_address: string;
  delivery_latitude: string | null;
  delivery_longitude: string | null;
  notes: string;
  items: OrderItem[];
  promo_code: string | null;
  subtotal_amount: string;
  discount_amount: string;
  delivery_fee: string;
  total_price: string;
  estimated_delivery_time: string | null;
  confirmed_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  cancellation_reason: string;
  created_at: string;
}

export interface OrderDetail extends Order {
  status_history: OrderStatusHistoryEntry[];
  payments: Payment[];
}

export interface PromoPreview {
  code: string;
  discount_type: "percent" | "fixed";
  discount_amount: string;
  subtotal: string;
  total_after_discount: string;
}

export interface CheckoutLine {
  menu_item: number;
  quantity: number;
}

export interface CheckoutPayload {
  phone_number: string;
  delivery_address: string;
  delivery_latitude?: string | null;
  delivery_longitude?: string | null;
  notes?: string;
  promo_code?: string;
  items: CheckoutLine[];
}
