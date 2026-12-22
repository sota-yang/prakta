import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import { authState } from "./api/client";
import { LiveProvider } from "./api/LiveProvider";
import { useAuthSession } from "./api/queries";
import { Shell, initialTheme } from "./app/Shell";
import { parseHash } from "./app/router";
import { LoginView } from "./views/smallViews";

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        // Live frames keep what is on screen fresh; coming back to the tab
        // also refetches what went stale meanwhile (a socket asleep with the laptop).
        refetchOnWindowFocus: true,
        retry: (count, err) => count < 2 && !(err && typeof err === "object" && "status" in err && (err as { status: number }).status < 500),
      },
    },
  });
}

/** Shows the login screen whenever the API says 401; otherwise the shell. */
function AuthGate({ live, children }: { live: boolean; children: ReactNode }) {
  const status = useSyncExternalStore(authState.subscribe, authState.get, authState.get);
  const session = useAuthSession();
  if (status === "out") return <LoginView theme={initialTheme(parseHash(window.location.hash).params)} />;
  if (status === "unknown" && session.isPending) return null;
  return live ? <LiveProvider>{children}</LiveProvider> : <>{children}</>;
}

export function App({ client, live = true }: { client?: QueryClient; live?: boolean }) {
  const [qc] = useState(() => client ?? makeQueryClient());
  return (
    <QueryClientProvider client={qc}>
      <AuthGate live={live}>
        <Shell />
      </AuthGate>
    </QueryClientProvider>
  );
}
