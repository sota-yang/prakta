import { useCallback, useEffect, useRef } from "react";

/** Whether the component is still on screen, asked after waiting for something. */
export function useStillHere(): () => boolean {
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);
  return useCallback(() => here.current, []);
}
