import "./DishIcon.css";

/**
 * A line mark per category, drawn on a 24-unit grid.
 *
 * The API has an `image` field, but a seeded or self-hosted menu often has no
 * photo. Rather than leave a grey rectangle, each category gets a consistent
 * mark — and a real photo, when one exists, replaces it entirely.
 */
const MARKS: Record<string, string> = {
  burgers:
    "M3.6 10.4a8.4 8.4 0 0 1 16.8 0Z M3.6 13.6h16.8 M4.4 17h15.2a1.6 1.6 0 0 1-1.6 3H6a1.6 1.6 0 0 1-1.6-3Z",
  pizza: "M12 3.2 20.6 20.4a1 1 0 0 1-1.2 1.4 21 21 0 0 0-14.8 0 1 1 0 0 1-1.2-1.4Z",
  sides:
    "M6.2 10h11.6l-1.1 9.2a1.6 1.6 0 0 1-1.6 1.4H8.9a1.6 1.6 0 0 1-1.6-1.4Z M6.6 13.4h10.8 M9.4 10V5.2 M12 10V3.6 M14.6 10V6",
  drinks:
    "M6.8 7.4h10.4l-1.2 12.1a1.6 1.6 0 0 1-1.6 1.4H9.6a1.6 1.6 0 0 1-1.6-1.4Z M5.8 7.4h12.4 M13.4 3.4 15 7.4",
};

const FALLBACK = "M5 12h14 M12 5v14";

export function DishIcon({ categorySlug, image, alt }: {
  categorySlug: string;
  image?: string | null;
  alt: string;
}) {
  if (image) {
    return <img className="dish-icon dish-icon--photo" src={image} alt={alt} loading="lazy" />;
  }

  const mark = MARKS[categorySlug] ?? FALLBACK;
  return (
    <div className="dish-icon" aria-hidden="true">
      <svg viewBox="0 0 24 24">
        {mark.split(" M").map((segment, index) => (
          <path key={index} d={index === 0 ? segment : `M${segment}`} />
        ))}
        {categorySlug === "pizza" ? (
          <>
            <circle cx="12" cy="11.4" r="1.15" />
            <circle cx="9" cy="16.4" r="1.15" />
            <circle cx="15" cy="16.4" r="1.15" />
          </>
        ) : null}
      </svg>
    </div>
  );
}
