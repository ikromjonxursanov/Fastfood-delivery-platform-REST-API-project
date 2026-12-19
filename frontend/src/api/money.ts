/**
 * Money handling.
 *
 * The API speaks decimal strings ("35000.00"). Cart arithmetic happens in
 * integer minor units (tiyin) so no float ever touches an amount: in binary
 * floating point 0.1 + 0.2 !== 0.3, and a cart that adds eleven lines in
 * `number` can disagree with the server's Decimal total by a tiyin — which the
 * backend's `total = subtotal - discount + fee` CHECK constraint would reject.
 *
 * The server's total is always authoritative. These helpers exist to render a
 * live preview before checkout, not to decide what anyone is charged.
 */

/** "35000.00" → 3500000 (tiyin). */
export function toMinor(amount: string): number {
  const [whole = "0", fraction = ""] = amount.trim().split(".");
  const cents = (fraction + "00").slice(0, 2);
  const sign = whole.startsWith("-") ? -1 : 1;
  return sign * (Math.abs(Number(whole)) * 100 + Number(cents));
}

/** 3500000 → "35000.00" */
export function toDecimalString(minor: number): string {
  const sign = minor < 0 ? "-" : "";
  const absolute = Math.abs(Math.round(minor));
  return `${sign}${Math.floor(absolute / 100)}.${String(absolute % 100).padStart(2, "0")}`;
}

const groups = new Intl.NumberFormat("ru-RU");

/**
 * Display form: "72 000". Whole so'm only — tiyin are not used in practice and
 * trailing ",00" on every price is noise.
 */
export function formatSom(amount: string | number): string {
  const minor = typeof amount === "string" ? toMinor(amount) : Math.round(amount);
  return groups.format(Math.round(minor / 100));
}

export function formatSomWithUnit(amount: string | number): string {
  return `${formatSom(amount)} so'm`;
}
