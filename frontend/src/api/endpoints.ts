/**
 * One function per endpoint.
 *
 * Components never build a URL or choose a method; they call these. That keeps
 * the surface the frontend depends on visible in a single file, so an API
 * change is a compile error here instead of a runtime surprise in a view.
 */

import { newIdempotencyKey, request, type QueryValue } from "./client";
import type {
  Category,
  CheckoutPayload,
  MenuItem,
  Order,
  OrderDetail,
  OrderStatus,
  Paginated,
  Payment,
  Profile,
  PromoPreview,
  TokenPair,
} from "./types";

/* ------------------------------------------------------------------ auth */

export function login(username: string, password: string): Promise<TokenPair> {
  return request<TokenPair>("/auth/login/", {
    method: "POST",
    body: { username, password },
    anonymous: true,
  });
}

export interface RegisterPayload {
  username: string;
  email: string;
  password: string;
  password2: string;
  phone_number?: string;
  address?: string;
}

export function register(payload: RegisterPayload): Promise<Profile> {
  return request<Profile>("/auth/register/", {
    method: "POST",
    body: payload,
    anonymous: true,
  });
}

export function logout(refresh: string): Promise<void> {
  return request<void>("/auth/logout/", { method: "POST", body: { refresh } });
}

export function getProfile(): Promise<Profile> {
  return request<Profile>("/auth/me/");
}

export function updateProfile(patch: Partial<Pick<Profile, "phone_number" | "address">>) {
  return request<Profile>("/auth/me/", { method: "PATCH", body: patch });
}

/* ------------------------------------------------------------------ menu */

export interface MenuQuery {
  /** Index signature so a filter object satisfies the client's `query` type. */
  [key: string]: QueryValue;
  search?: string;
  category_slug?: string;
  price_min?: string;
  price_max?: string;
  tags?: string;
  in_stock?: boolean;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export function listMenuItems(query: MenuQuery = {}, signal?: AbortSignal) {
  return request<Paginated<MenuItem>>("/menu/items/", { query, signal });
}

export function listCategories(signal?: AbortSignal) {
  return request<Paginated<Category>>("/menu/categories/", {
    query: { page_size: 100 },
    signal,
  });
}

/* ---------------------------------------------------------------- orders */

export interface OrderQuery {
  [key: string]: QueryValue;
  status?: string;
  is_open?: boolean;
  created_after?: string;
  created_before?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export function listOrders(query: OrderQuery = {}, signal?: AbortSignal) {
  return request<Paginated<Order>>("/orders/", { query, signal });
}

export function getOrder(id: string, signal?: AbortSignal) {
  return request<OrderDetail>(`/orders/${id}/`, { signal });
}

/**
 * Place an order.
 *
 * `idempotencyKey` is required by this wrapper even though the API accepts
 * requests without one — a checkout that can be submitted twice is a bug, and
 * making the key mandatory at the type level is how it stays impossible.
 */
export function createOrder(payload: CheckoutPayload, idempotencyKey: string) {
  return request<OrderDetail>("/orders/", {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export function cancelOrder(id: string, reason?: string) {
  return request<OrderDetail>(`/orders/${id}/cancel/`, {
    method: "POST",
    body: { reason: reason ?? "" },
  });
}

export function setOrderStatus(id: string, status: OrderStatus, reason?: string) {
  return request<OrderDetail>(`/orders/${id}/status/`, {
    method: "PATCH",
    body: { status, reason: reason ?? "" },
  });
}

export function payOrder(id: string, method: "cash" | "card", idempotencyKey?: string) {
  return request<Payment>(`/orders/${id}/pay/`, {
    method: "POST",
    body: { method },
    idempotencyKey: idempotencyKey ?? newIdempotencyKey(),
  });
}

export function validatePromo(code: string, subtotal: string) {
  return request<PromoPreview>("/orders/promo/validate/", {
    method: "POST",
    body: { code, subtotal },
  });
}

/* ---------------------------------------------------------------- health */

export interface Health {
  status: "ok" | "degraded";
  version: string;
  components: Record<string, { status: string; latency_ms?: number; error?: string }>;
}

export function health() {
  return request<Health>("/health/", { anonymous: true });
}
