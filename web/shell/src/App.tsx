import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { authState } from "./api/client";
import { LiveProvider } from "./api/LiveProvider";
import { useAuthSession } from "./api/queries";
import { Frame } from "./frame/Frame";
import { Login } from "./frame/Login";
import { useKeyboardRoom } from "./hooks/useKeyboardRoom";

function makeQueryClient() {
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

/** The login page whenever the API says 401, otherwise the shell. */
function SignedIn({ live }: { live: boolean }) {
  const status = useSyncExternalStore(authState.subscribe, authState.get, authState.get);
  const session = useAuthSession();
  if (status === "out") return <Login />;
  if (status === "unknown" && session.isPending) return null;
  return live ? (
    <LiveProvider>
      <Frame />
    </LiveProvider>
  ) : (
    <Frame />
  );
}

export function App({ client, live = true }: { client?: QueryClient; live?: boolean }) {
  const [qc] = useState(() => client ?? makeQueryClient());
  useKeyboardRoom();
  return (
    <QueryClientProvider client={qc}>
      <SignedIn live={live} />
    </QueryClientProvider>
  );
}
