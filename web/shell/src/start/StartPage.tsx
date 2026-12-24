import { useEffect, useRef, useState, type ReactNode } from "react";
import { useFoundPlugins } from "../api/plugins";
import { useModels } from "../api/queries";
import { Logo } from "../ui/marks";
import { ConnectModels } from "./ConnectModels";
import { FinishStart } from "./FinishStart";

/** The way in, over the whole window: without a model there is nobody to talk to. */
export function StartPage() {
  const config = useModels().data;
  const [again, setAgain] = useState(false);
  // Asked for during the first step, so that the second one need not wait for it.
  useFoundPlugins();
  if (!config) return <main id="main" />;
  if (again || !config.models.length) return <ConnectModels onDone={() => setAgain(false)} />;
  return <FinishStart config={config} onBack={() => setAgain(true)} />;
}

/**
 * Whether the way in is not done yet; undefined while that is not known. It is
 * done once a default model was picked, also when no model is there later on.
 */
export function useNotStarted(): boolean | undefined {
  const { data, isPending, failureCount } = useModels();
  if (data) return !data.default_picked;
  return isPending && !failureCount ? undefined : false;
}

const STEPS = 2;

export function StartStep({ step, title, children }: { step: number; title: string; children: ReactNode }) {
  const head = useRef<HTMLHeadingElement>(null);
  // The button that led here is gone.
  useEffect(() => head.current?.focus({ preventScroll: true }), []);
  return (
    <main id="main">
      <div className="scroll">
        <div className="page center first">
          <Logo size="xl" />
          <h1 ref={head} tabIndex={-1}>
            {title}
          </h1>
          <p className="stepbar" role="img" aria-label={`第 ${step} 步，共 ${STEPS} 步`}>
            {Array.from({ length: STEPS }, (_, i) => (
              <i key={i} className={i + 1 === step ? "on" : undefined} />
            ))}
          </p>
          {children}
        </div>
      </div>
    </main>
  );
}
