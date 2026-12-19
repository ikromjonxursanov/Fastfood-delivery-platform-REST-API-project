import { useState } from "react";

import * as api from "@/api/endpoints";
import { ApiError } from "@/api/errors";
import { formatSom, toDecimalString, toMinor } from "@/api/money";
import type { PromoPreview } from "@/api/types";
import type { CartLine } from "@/hooks/useCart";

import { Button } from "./Button";
import { Notice } from "./Notice";
import "./OrderSummary.css";

interface Props {
  lines: CartLine[];
  subtotalMinor: number;
  promo: PromoPreview | null;
  onPromoChange: (promo: PromoPreview | null) => void;
  etaMinutes: number | null;
}

export function OrderSummary({
  lines,
  subtotalMinor,
  promo,
  onPromoChange,
  etaMinutes,
}: Props) {
  const [code, setCode] = useState("");
  const [checking, setChecking] = useState(false);
  const [promoError, setPromoError] = useState<string | null>(null);

  const discountMinor = promo ? toMinor(promo.discount_amount) : 0;
  const totalMinor = subtotalMinor - discountMinor;

  async function applyPromo() {
    const trimmed = code.trim();
    if (!trimmed) return;

    setChecking(true);
    setPromoError(null);
    try {
      // The server prices the code: never compute a discount client-side, or the
      // cart and the receipt can disagree.
      const preview = await api.validatePromo(trimmed, toDecimalString(subtotalMinor));
      onPromoChange(preview);
    } catch (error) {
      onPromoChange(null);
      setPromoError(error instanceof ApiError ? error.message : "Could not check that code.");
    } finally {
      setChecking(false);
    }
  }

  if (lines.length === 0) {
    return (
      <section className="summary" aria-labelledby="summary-title">
        <h2 className="summary__title" id="summary-title">Your order</h2>
        <p className="summary__empty">Nothing yet. Add a dish to start.</p>
      </section>
    );
  }

  return (
    <section className="summary" aria-labelledby="summary-title">
      <h2 className="summary__title" id="summary-title">Your order</h2>

      <dl className="summary__lines">
        {lines.map(({ item, quantity }) => (
          <div className="summary__line" key={item.id}>
            <dt>{quantity} × {item.name}</dt>
            <dd className="tabular">{formatSom(toMinor(item.price) * quantity)}</dd>
          </div>
        ))}
      </dl>

      <div className="summary__promo">
        <input
          className="summary__promo-input"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void applyPromo();
            }
          }}
          placeholder="Promo code"
          aria-label="Promo code"
          autoComplete="off"
          spellCheck={false}
        />
        <Button type="button" onClick={() => void applyPromo()} busy={checking}>Apply</Button>
      </div>

      {promo ? (
        <Notice tone="ok">{promo.code} applied</Notice>
      ) : promoError ? (
        <Notice tone="error">{promoError}</Notice>
      ) : null}

      <dl className="summary__totals">
        <div className="summary__total">
          <dt>Subtotal</dt>
          <dd className="tabular">{formatSom(subtotalMinor)}</dd>
        </div>
        {promo ? (
          <div className="summary__total" data-tone="discount">
            <dt>{promo.code}</dt>
            <dd className="tabular">−{formatSom(discountMinor)}</dd>
          </div>
        ) : null}
        <div className="summary__total">
          <dt>Delivery</dt>
          <dd>Free</dd>
        </div>
        <div className="summary__total" data-emphasis="true">
          <dt>Total</dt>
          <dd className="tabular">{formatSom(totalMinor)}</dd>
        </div>
      </dl>

      {etaMinutes !== null ? (
        <p className="summary__eta">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
          </svg>
          Arriving in about {etaMinutes} minutes
        </p>
      ) : null}
    </section>
  );
}
