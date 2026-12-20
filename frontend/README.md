# FastFood frontend

React + TypeScript + Vite SPA for the [FastFood Delivery API](../README.md).
Customer flow only: sign up/in, browse the menu, check out, track the order,
and review past orders.

```bash
npm install
cp .env.example .env     # defaults are fine for local development
npm run dev              # http://localhost:5173
```

Vite proxies `/api` to `http://127.0.0.1:8000`, so the browser stays on a single
origin and development matches production, where nginx serves the SPA and
proxies the API. Start Django first (`python manage.py runserver`).

| Script | What |
|---|---|
| `npm run dev` | Dev server with HMR |
| `npm run build` | Typecheck, then production bundle into `dist/` |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run lint` | ESLint, zero warnings allowed |

## What to know before changing it

**The API layer is the contract.** `src/api/` is the only place that knows URLs,
methods and headers. Components call `endpoints.ts`; an API change becomes a
compile error there rather than a runtime surprise in a view.

**Money is a string.** The API sends `"35000.00"`. Cart arithmetic happens in
integer minor units (`src/api/money.ts`) because a JSON number is a float, and a
float total can disagree with the server's `Decimal` by a tiyin — which the
backend's `total = subtotal - discount + fee` constraint would then reject.

**Errors are one shape.** Every failure becomes an `ApiError` carrying a stable
`code`, the field errors, and the `request_id`. Branch on `code`, never on
`message`.

**Checkout is idempotent.** One `Idempotency-Key` is generated per *user intent*
and reused across retries of that intent, so a double-click or a timeout retry
cannot create a second order. Generating a fresh key per HTTP attempt would
defeat the whole mechanism.

**One refresh at a time.** `client.ts` holds a single-flight latch: five
concurrent 401s await the same refresh. Without it, the first refresh rotates
and blacklists the token and the other four present a revoked one.

**The server drives the UI.** `order.allowed_next_statuses` decides which
actions render. The state machine is not reimplemented here.

**The role claim is for rendering only.** It is read from the token to choose a
screen, never to decide what is permitted — the API re-reads the role from the
database on every request.

## Styling

Design tokens live in `src/styles/tokens.css` and nothing else may declare a
colour literal. The bare `:root` holds the complete light palette; the two dark
blocks redefine only tokens, which is what keeps the "system" theme (no
`data-theme` stamp) from rendering one theme's ink on the other's ground.

Component CSS sits beside its component and is imported by it.
