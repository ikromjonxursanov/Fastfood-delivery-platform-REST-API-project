import { useCallback, useMemo, useState } from "react";

import { toMinor } from "@/api/money";
import type { MenuItem } from "@/api/types";

/** Max portions per line — mirrors the API's per-line validator. */
export const MAX_PER_LINE = 50;

export interface CartLine {
  item: MenuItem;
  quantity: number;
}

/**
 * Cart state.
 *
 * Quantities only; prices are read from the menu item each time rather than
 * copied in. A cart that cached a price could quietly show a stale one, and the
 * authoritative snapshot is taken by the server at checkout anyway.
 */
export function useCart() {
  const [quantities, setQuantities] = useState<Map<number, number>>(new Map());

  const add = useCallback((id: number) => {
    setQuantities((previous) => {
      const next = new Map(previous);
      next.set(id, Math.min((next.get(id) ?? 0) + 1, MAX_PER_LINE));
      return next;
    });
  }, []);

  const remove = useCallback((id: number) => {
    setQuantities((previous) => {
      const next = new Map(previous);
      const quantity = next.get(id) ?? 0;
      if (quantity <= 1) next.delete(id);
      else next.set(id, quantity - 1);
      return next;
    });
  }, []);

  const clear = useCallback(() => setQuantities(new Map()), []);

  const quantityOf = useCallback(
    (id: number) => quantities.get(id) ?? 0,
    [quantities],
  );

  /** Drop anything that went out of stock while the cart sat open. */
  const dropMissing = useCallback((availableIds: Set<number>) => {
    setQuantities((previous) => {
      let changed = false;
      const next = new Map(previous);
      for (const id of next.keys()) {
        if (!availableIds.has(id)) {
          next.delete(id);
          changed = true;
        }
      }
      return changed ? next : previous;
    });
  }, []);

  return { quantities, add, remove, clear, quantityOf, dropMissing };
}

/** Resolve cart quantities against the menu, in stable (insertion) order. */
export function cartLines(
  quantities: Map<number, number>,
  itemsById: Map<number, MenuItem>,
): CartLine[] {
  const lines: CartLine[] = [];
  for (const [id, quantity] of quantities) {
    const item = itemsById.get(id);
    if (item) lines.push({ item, quantity });
  }
  return lines;
}

/** Subtotal in minor units. Integer arithmetic: no float ever touches money. */
export function subtotalMinor(lines: CartLine[]): number {
  return lines.reduce((sum, line) => sum + toMinor(line.item.price) * line.quantity, 0);
}

export function portionCount(lines: CartLine[]): number {
  return lines.reduce((sum, line) => sum + line.quantity, 0);
}

/**
 * Preview of the server's delivery estimate.
 *
 * Mirrors `Order.calculate_delivery_estimate`: the kitchen cooks four portions
 * per batch, each batch takes as long as its slowest dish, plus a flat courier
 * time. This is a preview only — the order's real `estimated_delivery_time`
 * comes back from the API and always wins.
 */
export function useEtaMinutes(lines: CartLine[]): number | null {
  return useMemo(() => {
    if (lines.length === 0) return null;
    const portions = portionCount(lines);
    const slowest = Math.max(...lines.map((line) => line.item.preparation_time));
    const PORTIONS_PER_BATCH = 4;
    const DELIVERY_MINUTES = 15;
    return Math.ceil(portions / PORTIONS_PER_BATCH) * slowest + DELIVERY_MINUTES;
  }, [lines]);
}
