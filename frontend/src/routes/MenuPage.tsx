import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import * as api from "@/api/endpoints";
import { newIdempotencyKey } from "@/api/client";
import { ApiError } from "@/api/errors";
import { formatSom, toMinor } from "@/api/money";
import type { MenuItem, PromoPreview } from "@/api/types";
import { useAuth } from "@/auth/AuthContext";
import { ActionBar } from "@/components/ActionBar";
import { Button } from "@/components/Button";
import { DishCard } from "@/components/DishCard";
import { ErrorState } from "@/components/ErrorState";
import { Notice } from "@/components/Notice";
import { OrderSummary } from "@/components/OrderSummary";
import { Spinner } from "@/components/Spinner";
import { useAsync, useDebounced } from "@/hooks/useAsync";
import { cartLines, portionCount, subtotalMinor, useCart, useEtaMinutes } from "@/hooks/useCart";

import "./MenuPage.css";

export function MenuPage() {
  const { profile } = useAuth();
  const navigate = useNavigate();

  const [categorySlug, setCategorySlug] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebounced(search, 300);

  const cart = useCart();
  const [promo, setPromo] = useState<PromoPreview | null>(null);
  const [placing, setPlacing] = useState(false);
  const [checkoutError, setCheckoutError] = useState<ApiError | null>(null);

  /**
   * One key per checkout attempt, generated when the cart is first touched and
   * kept until the order succeeds. Every retry of *this* order reuses it, so a
   * double-click or a retry after a timeout can never create a second order.
   */
  const idempotencyKey = useRef(newIdempotencyKey());

  const categories = useAsync((signal) => api.listCategories(signal), []);
  const menu = useAsync(
    (signal) =>
      api.listMenuItems(
        {
          page_size: 100,
          ordering: "name",
          ...(categorySlug ? { category_slug: categorySlug } : {}),
          ...(debouncedSearch ? { search: debouncedSearch } : {}),
        },
        signal,
      ),
    [categorySlug, debouncedSearch],
  );

  const items = useMemo(() => menu.data?.results ?? [], [menu.data]);

  /**
   * Every dish the session has seen, not just the ones currently listed.
   * Filtering to one category must not empty the summary of dishes added from
   * another — held in state (not a ref) so the lines recompute when it grows.
   */
  const [knownItems, setKnownItems] = useState<Map<number, MenuItem>>(new Map());
  useEffect(() => {
    if (items.length === 0) return;
    setKnownItems((previous) => {
      const next = new Map(previous);
      for (const item of items) next.set(item.id, item);
      return next;
    });
  }, [items]);

  const lines = useMemo(
    () => cartLines(cart.quantities, knownItems),
    [cart.quantities, knownItems],
  );
  const subtotal = subtotalMinor(lines);
  const eta = useEtaMinutes(lines);
  const portions = portionCount(lines);

  const discountMinor = promo ? toMinor(promo.discount_amount) : 0;
  const totalMinor = subtotal - discountMinor;

  // A promo priced against an old subtotal is stale the moment the cart changes.
  useEffect(() => {
    setPromo(null);
  }, [subtotal]);

  const unavailable = checkoutError?.unavailableItems() ?? {};

  async function placeOrder() {
    if (!profile || lines.length === 0) return;

    setPlacing(true);
    setCheckoutError(null);
    try {
      const order = await api.createOrder(
        {
          phone_number: profile.phone_number,
          delivery_address: profile.address,
          ...(promo ? { promo_code: promo.code } : {}),
          items: lines.map((line) => ({ menu_item: line.item.id, quantity: line.quantity })),
        },
        idempotencyKey.current,
      );
      cart.clear();
      // A new intent deserves a new key.
      idempotencyKey.current = newIdempotencyKey();
      navigate(`/orders/${order.id}`, { replace: true });
    } catch (error) {
      if (error instanceof ApiError) {
        setCheckoutError(error);
        // Stock moved under us: refresh the menu so the card shows the truth.
        if (error.code === "OUT_OF_STOCK") menu.reload();
      }
    } finally {
      setPlacing(false);
    }
  }

  const missingDeliveryDetails = !profile?.phone_number || !profile?.address;

  if (menu.error && items.length === 0) {
    return (
      <main className="shell">
        <ErrorState error={menu.error} onRetry={menu.reload} />
      </main>
    );
  }

  return (
    <>
      <main className="shell menu-page">
        <section className="hero">
          <div className="hero__lede">
            <p className="hero__eyebrow">Delivery · Tashkent</p>
            <h1 className="hero__title">
              {eta ? `Lunch, in about ${eta} minutes.` : "Lunch, in about 25 minutes."}
            </h1>
          </div>
          <div className="hero__aside">
            <p className="hero__body">
              Everything below is in the kitchen right now. Your price is fixed the moment
              you order.
            </p>
            <p className="hero__kitchen">
              <span className="hero__pulse" aria-hidden="true" />
              Delivering to {profile?.address || "your saved address"}
            </p>
          </div>
        </section>

        <div className="menu-page__controls">
          <nav className="menu-page__categories scroll-x" aria-label="Menu categories">
            <button
              type="button"
              className="chip"
              aria-pressed={categorySlug === null}
              onClick={() => setCategorySlug(null)}
            >
              Everything
            </button>
            {(categories.data?.results ?? []).map((category) => (
              <button
                type="button"
                className="chip"
                key={category.id}
                aria-pressed={categorySlug === category.slug}
                onClick={() => setCategorySlug(category.slug)}
              >
                {category.name}
              </button>
            ))}
          </nav>

          <input
            className="menu-page__search"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search the menu"
            aria-label="Search the menu"
          />
        </div>

        {menu.loading && items.length === 0 ? (
          <Spinner label="Loading the menu" />
        ) : items.length === 0 ? (
          <p className="menu-page__empty">
            Nothing matches {debouncedSearch ? `“${debouncedSearch}”` : "that filter"}.
          </p>
        ) : (
          <ul className="menu-page__grid">
            {items.map((item) => (
              <DishCard
                key={item.id}
                item={item}
                quantity={cart.quantityOf(item.id)}
                onAdd={() => cart.add(item.id)}
                onRemove={() => cart.remove(item.id)}
                unavailableReason={unavailable[String(item.id)]}
              />
            ))}
          </ul>
        )}

        <OrderSummary
          lines={lines}
          subtotalMinor={subtotal}
          promo={promo}
          onPromoChange={setPromo}
          etaMinutes={eta}
        />

        {checkoutError ? (
          <div className="menu-page__checkout-error measure">
            <Notice tone="error">
              {checkoutError.message}
              {checkoutError.requestId ? ` (ref ${checkoutError.requestId})` : ""}
            </Notice>
          </div>
        ) : null}

        {missingDeliveryDetails && lines.length > 0 ? (
          <div className="menu-page__checkout-error measure">
            <Notice tone="warn">
              Add a phone number and address to your profile before ordering.
            </Notice>
          </div>
        ) : null}
      </main>

      <ActionBar
        caption={portions === 0 ? "No items" : `${portions} ${portions === 1 ? "item" : "items"}`}
        amount={
          <>
            {formatSom(Math.max(totalMinor, 0))} <span className="unit">so'm</span>
          </>
        }
      >
        <Button
          variant="primary"
          onClick={() => void placeOrder()}
          disabled={lines.length === 0 || missingDeliveryDetails}
          busy={placing}
        >
          Place order
        </Button>
      </ActionBar>
    </>
  );
}
