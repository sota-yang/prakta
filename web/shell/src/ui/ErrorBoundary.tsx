import { Component, type ReactNode } from "react";

interface Props {
  /** What is drawn: something else is tried again. */
  of: unknown;
  /** Stands there instead when it cannot be drawn. */
  instead: ReactNode;
  children: ReactNode;
}

/** Keeps a part that cannot be drawn from taking the page with it. */
export class ErrorBoundary extends Component<Props, { failed: boolean; of: unknown }> {
  override state = { failed: false, of: this.props.of };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  static getDerivedStateFromProps(props: Props, state: { of: unknown }) {
    return Object.is(props.of, state.of) ? null : { failed: false, of: props.of };
  }

  override render() {
    return this.state.failed ? this.props.instead : this.props.children;
  }
}
