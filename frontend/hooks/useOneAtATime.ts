import { useCallback, useRef, useState } from 'react';

/** Runs one action at a time. State alone updates too late to stop a fast double tap. */
export function useOneAtATime() {
  const running = useRef(false);
  const [isBusy, setIsBusy] = useState(false);
  const run = useCallback(async (action: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setIsBusy(true);
    try {
      await action();
    } finally {
      running.current = false;
      setIsBusy(false);
    }
  }, []);
  return { isBusy, run };
}
