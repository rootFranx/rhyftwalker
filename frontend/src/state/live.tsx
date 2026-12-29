import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { listen, type LiveStatus } from "../api/stream";

const LiveContext = createContext<LiveStatus | null>(null);

/** Null outside an operation, where nothing is listened to. */
export const useLiveStatus = () => useContext(LiveContext);

export const FALLBACK_MS = 10_000;
/** Still read now and then: that records grow old is not an event. */
const LIVE_MS = 60_000;

export function usePollInterval(): number {
  return useLiveStatus() === "live" ? LIVE_MS : FALLBACK_MS;
}

/** A scan can report hundreds of records at once. */
const GATHER_MS = 150;
/** Short, because an alert follows a moment after the change that caused it. */
const REST_MS = 300;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * The one connection of an operation. Every page shows records read from the
 * API; this only says when to read them again, so no page can drift from it.
 */
export function LiveProvider({ operationId, children }: { operationId: string; children: ReactNode }) {
  const client = useQueryClient();
  const [status, setStatus] = useState<LiveStatus>("connecting");
  useEffect(() => {
    let changed = false;
    let reading = false;
    let gone = false;
    const readAgain = async () => {
      changed = true;
      if (reading) return;
      reading = true;
      while (changed && !gone) {
        await wait(GATHER_MS);
        changed = false;
        // Waited for, so that one change after another cannot keep cancelling the same read.
        await Promise.all([
          // Answers about routes are left out: they are asked for again once a record they rest on differs.
          client.invalidateQueries({ queryKey: ["op", operationId], predicate: (query) => !String(query.queryKey[2]).startsWith("/routes/") }),
          client.invalidateQueries({ queryKey: ["operations"] }),
        ]).catch(() => undefined);
        await wait(REST_MS);
      }
      reading = false;
    };
    const again = () => void readAgain();
    const stop = listen(operationId, { onStatus: setStatus, onReady: again, onChange: again });
    return () => {
      gone = true;
      stop();
    };
  }, [client, operationId]);
  return <LiveContext.Provider value={status}>{children}</LiveContext.Provider>;
}
