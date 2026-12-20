import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <main className="shell" style={{ paddingBlock: "80px" }}>
      <h1 style={{ fontSize: "var(--step-3)", fontWeight: 600, letterSpacing: "-0.03em" }}>
        That page doesn't exist.
      </h1>
      <p style={{ marginTop: 12, color: "var(--ink-soft)" }}>
        <Link to="/">Back to the menu</Link>
      </p>
    </main>
  );
}
