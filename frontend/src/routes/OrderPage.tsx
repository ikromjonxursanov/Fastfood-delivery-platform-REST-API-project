import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import * as api from "@/api/endpoints";
import { ApiError } from "@/api/errors";
import { formatSom } from "@/api/money";
import type { OrderDetail } from "@/api/types";
import { Button } from "@/components/Button";
import { ErrorState } from "@/components/ErrorState";
import { Notice } from "@/components/Notice";
import { Spinner } from "@/components/Spinner";
import { StatusPill } from "@/components/StatusPill";
import { StatusTimeline } from "@/components/StatusTimeline";
import { useAsync } from "@/hooks/useAsync";

import "./OrderPage.css";

/** How often a live order re-checks itself. */
const POLL_MS = 15_000;

const formatEta = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : null;

export function OrderPage() {
  const { id = "" } = useParams();
  const { data, error, loading, reload } = useAsync(
    (signal) => api.getOrder(id, signal),
    [id],
  );

  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (data) setOrder(data);
  }, [data]);

  const isLive = order ? !["delivered", "cancelled"].includes(order.status) : false;

  // Poll while the order is live. Polling is the honest choice here: the API is
  // request/response, and inventing a websocket for a status that changes four
  // times in half an hour would cost far more than it saves. It stops the
  // moment the order reaches a terminal status.
  useEffect(() => {
    if (!isLive) return;
    const timer = window.setInterval(() => {
      api.getOrder(id).then(setOrder).catch(() => {
        /* a failed poll is not worth interrupting the page for */
      });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [id, isLive]);

  const cancel = useCallback(async () => {
    if (!order) return;
    setCancelling(true);
    setActionError(null);
    try {
      setOrder(await api.cancelOrder(order.id));
    } catch (caught) {
      if (caught instanceof ApiError) {
        setActionError(caught);
        // A 409 means our view of the order is stale — refetch rather than
        // leaving the screen showing a state the server has moved past.
        if (caught.status === 409) api.getOrder(id).then(setOrder).catch(() => {});
      }
    } finally {
      setCancelling(false);
    }
  }, [order, id]);

  if (loading && !order) return <Spinner label="Loading your order" />;
  if (error && !order) {
    return (
      <main className="shell">
        <ErrorState error={error} onRetry={reload} />
      </main>
    );
  }
  if (!order) return null;

  // The server tells us which transitions are legal; the UI never decides.
  const canCancel = order.allowed_next_statuses.includes("cancelled");
  const eta = formatEta(order.estimated_delivery_time);

  return (
    <main className="shell order-page">
      <Link className="order-page__back" to="/orders">← All orders</Link>

      <header className="order-page__head">
        <div>
          <p className="order-page__eyebrow">Order {order.id.slice(0, 8)}</p>
          <h1 className="order-page__title">
            {order.status === "delivered"
              ? "Delivered."
              : order.status === "cancelled"
                ? "Cancelled."
                : eta
                  ? `Arriving around ${eta}.`
                  : "On its way."}
          </h1>
        </div>
        <StatusPill status={order.status} label={order.status_display} />
      </header>

      <div className="order-page__grid">
        <section className="order-page__panel" aria-labelledby="progress-title">
          <h2 className="order-page__panel-title" id="progress-title">Progress</h2>
          <StatusTimeline status={order.status} history={order.status_history} />

          {order.cancellation_reason ? (
            <p className="order-page__reason">Reason: {order.cancellation_reason}</p>
          ) : null}

          {actionError ? (
            <div className="order-page__notice">
              <Notice tone="error">{actionError.message}</Notice>
            </div>
          ) : null}

          {canCancel ? (
            <div className="order-page__actions">
              <Button onClick={() => void cancel()} busy={cancelling}>Cancel order</Button>
              <p className="order-page__hint">
                You can cancel until the kitchen starts cooking.
              </p>
            </div>
          ) : null}
        </section>

        <section className="order-page__panel" aria-labelledby="receipt-title">
          <h2 className="order-page__panel-title" id="receipt-title">Receipt</h2>

          <dl className="order-page__lines">
            {order.items.map((line) => (
              <div className="order-page__line" key={line.id}>
                <dt>{line.quantity} × {line.item_name}</dt>
                <dd className="tabular">{formatSom(line.subtotal)}</dd>
              </div>
            ))}
          </dl>

          <dl className="order-page__totals">
            <div className="order-page__total">
              <dt>Subtotal</dt>
              <dd className="tabular">{formatSom(order.subtotal_amount)}</dd>
            </div>
            {order.promo_code ? (
              <div className="order-page__total" data-tone="discount">
                <dt>{order.promo_code}</dt>
                <dd className="tabular">−{formatSom(order.discount_amount)}</dd>
              </div>
            ) : null}
            <div className="order-page__total">
              <dt>Delivery</dt>
              <dd className="tabular">
                {order.delivery_fee === "0.00" ? "Free" : formatSom(order.delivery_fee)}
              </dd>
            </div>
            <div className="order-page__total" data-emphasis="true">
              <dt>Total</dt>
              <dd className="tabular">{formatSom(order.total_price)}</dd>
            </div>
          </dl>

          <div className="order-page__delivery">
            <p className="order-page__delivery-label">Delivering to</p>
            <p>{order.delivery_address}</p>
            <p className="order-page__delivery-phone tabular">{order.phone_number}</p>
            {order.courier ? (
              <p className="order-page__delivery-courier">Courier: {order.courier}</p>
            ) : null}
          </div>
        </section>
      </div>
    </main>
  );
}
