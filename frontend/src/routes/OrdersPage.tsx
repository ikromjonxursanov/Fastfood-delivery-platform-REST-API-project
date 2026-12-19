import { useState } from "react";
import { Link } from "react-router-dom";

import * as api from "@/api/endpoints";
import { formatSom } from "@/api/money";
import { Button } from "@/components/Button";
import { ErrorState } from "@/components/ErrorState";
import { Spinner } from "@/components/Spinner";
import { StatusPill } from "@/components/StatusPill";
import { useAsync } from "@/hooks/useAsync";

import "./OrdersPage.css";

const PAGE_SIZE = 10;

type Filter = "all" | "open" | "done";

const formatDate = (iso: string) =>
  new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });

export function OrdersPage() {
  const [filter, setFilter] = useState<Filter>("all");
  const [page, setPage] = useState(1);

  const { data, error, loading, reload } = useAsync(
    (signal) =>
      api.listOrders(
        {
          page,
          page_size: PAGE_SIZE,
          ordering: "-created_at",
          ...(filter === "open" ? { is_open: true } : {}),
          ...(filter === "done" ? { is_open: false } : {}),
        },
        signal,
      ),
    [filter, page],
  );

  function changeFilter(next: Filter) {
    setFilter(next);
    setPage(1); // a filtered list has different pages; page 3 may not exist
  }

  const orders = data?.results ?? [];
  const totalPages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;

  return (
    <main className="shell orders-page">
      <header className="orders-page__head">
        <h1 className="orders-page__title">Your orders</h1>
        <nav className="orders-page__filters" aria-label="Filter orders">
          {([
            ["all", "All"],
            ["open", "In progress"],
            ["done", "Finished"],
          ] as const).map(([value, label]) => (
            <button
              type="button"
              key={value}
              className="chip"
              aria-pressed={filter === value}
              onClick={() => changeFilter(value)}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : loading && orders.length === 0 ? (
        <Spinner label="Loading your orders" />
      ) : orders.length === 0 ? (
        <div className="orders-page__empty">
          <p>
            {filter === "all"
              ? "You haven't ordered anything yet."
              : "Nothing here right now."}
          </p>
          <Link className="orders-page__cta" to="/">Browse the menu</Link>
        </div>
      ) : (
        <ul className="orders-page__list">
          {orders.map((order) => (
            <li key={order.id}>
              <Link className="order-row" to={`/orders/${order.id}`}>
                <div className="order-row__main">
                  <p className="order-row__items">
                    {order.items.map((line) => `${line.quantity} × ${line.item_name}`).join(", ")}
                  </p>
                  <p className="order-row__meta tabular">
                    {formatDate(order.created_at)} · {order.id.slice(0, 8)}
                  </p>
                </div>
                <div className="order-row__side">
                  <StatusPill status={order.status} label={order.status_display} />
                  <p className="order-row__total tabular">{formatSom(order.total_price)}</p>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}

      {totalPages > 1 ? (
        <nav className="orders-page__pager" aria-label="Pagination">
          <Button onClick={() => setPage((p) => p - 1)} disabled={!data?.previous}>
            Previous
          </Button>
          <span className="orders-page__page tabular">Page {page} of {totalPages}</span>
          <Button onClick={() => setPage((p) => p + 1)} disabled={!data?.next}>
            Next
          </Button>
        </nav>
      ) : null}
    </main>
  );
}
