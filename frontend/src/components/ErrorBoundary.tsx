import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "./Button";

interface Props { children: ReactNode }
interface State { error: Error | null }

/**
 * Last line of defence for a render-time crash.
 *
 * Without it a single thrown error unmounts the whole tree and the customer
 * gets a blank page with no way forward. React only supports this as a class
 * component — there is no hook equivalent.
 */
export class ErrorBoundary extends Component<Props, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Where a real error reporter (Sentry) would be called.
    console.error("Unhandled render error", error, info.componentStack);
  }

  override render() {
    if (!this.state.error) return this.props.children;

    return (
      <main className="shell" style={{ paddingBlock: "80px", maxWidth: "44ch" }}>
        <h1 style={{ fontSize: "var(--step-2)", fontWeight: 600, letterSpacing: "-0.025em" }}>
          This screen stopped working
        </h1>
        <p style={{ marginBlock: "12px 20px", color: "var(--ink-soft)" }}>
          Reloading usually fixes it. If it keeps happening, let us know what you
          were doing.
        </p>
        <Button onClick={() => window.location.reload()}>Reload</Button>
      </main>
    );
  }
}
