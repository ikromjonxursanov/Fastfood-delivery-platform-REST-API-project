import { formatSom } from "@/api/money";
import type { MenuItem } from "@/api/types";

import { DishIcon } from "./DishIcon";
import "./DishCard.css";

interface Props {
  item: MenuItem;
  quantity: number;
  onAdd: () => void;
  onRemove: () => void;
  /** Reason this dish can't be ordered, returned by a failed checkout. */
  unavailableReason?: string | undefined;
}

export function DishCard({ item, quantity, onAdd, onRemove, unavailableReason }: Props) {
  const orderable = item.in_stock && !unavailableReason;

  return (
    <li className="dish" data-out={!orderable}>
      <DishIcon categorySlug={item.category_slug} image={item.image} alt={item.name} />

      <div className="dish__body">
        <h3 className="dish__name">
          {item.name}
          {item.tags.map((tag) => (
            <span
              className="dish__tag"
              key={tag.id}
              data-tone={tag.slug === "new" ? "new" : undefined}
            >
              {tag.name}
            </span>
          ))}
        </h3>
        <p className="dish__meta">
          {item.description}
          {item.description ? " · " : ""}
          {item.preparation_time} min
        </p>
        <p className="dish__price tabular">
          {formatSom(item.price)} <span>so'm</span>
        </p>
        {unavailableReason ? (
          <p className="dish__reason">{unavailableReason}</p>
        ) : null}
      </div>

      {orderable ? (
        <div className="dish__stepper">
          <button
            type="button"
            className="dish__step"
            onClick={onRemove}
            disabled={quantity === 0}
            aria-label={`Remove one ${item.name}`}
          >
            &minus;
          </button>
          {/* aria-live so a screen reader hears the new count, not just sees it. */}
          <span className="dish__count tabular" data-zero={quantity === 0} aria-live="polite">
            {quantity}
          </span>
          <button
            type="button"
            className="dish__step"
            onClick={onAdd}
            aria-label={`Add one ${item.name}`}
          >
            +
          </button>
        </div>
      ) : (
        <p className="dish__soldout">{item.in_stock ? "Unavailable" : "Sold out"}</p>
      )}
    </li>
  );
}
