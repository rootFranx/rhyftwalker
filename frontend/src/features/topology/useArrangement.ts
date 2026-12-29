import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";
import { request } from "../../api/client";
import type { Arrangement } from "../../api/types";

const NONE: Arrangement = { pins: {}, folded: null, camera: null };
const SAVE_AFTER_MS = 500;

/**
 * How the operator arranged the topology: what was put where, which networks are
 * folded, and from where it was last looked at. It is shown at once and saved a
 * moment later, so that dragging and turning do not send a request each time.
 */
export function useArrangement(operationId: string) {
  const client = useQueryClient();
  const path = `/operations/${operationId}/layout`;
  const query = useQuery({
    queryKey: ["layout", operationId],
    queryFn: ({ signal }) => request<Arrangement>(path, { signal }),
    // Only this page changes it, and what it shows is what was changed last.
    staleTime: Infinity,
    gcTime: Infinity,
  });

  const waiting = useRef<Partial<Arrangement>>({});
  const timer = useRef(0);
  const save = useCallback((leaving?: unknown) => {
    window.clearTimeout(timer.current);
    const body = waiting.current;
    waiting.current = {};
    // Losing where the camera stood is no reason to interrupt anyone. What was
    // not saved goes along with the next change.
    if (Object.keys(body).length > 0) {
      request(path, {
        method: "PATCH", body,
        // A browser refuses to finish more than 64 kB for a page that is gone.
        keepalive: Boolean(leaving) && JSON.stringify(body).length < 60_000,
      }).catch(() => {
        waiting.current = { ...body, ...waiting.current };
      });
    }
  }, [path]);
  const change = useCallback(
    (changes: Partial<Arrangement>) => {
      client.setQueryData<Arrangement>(["layout", operationId], (old) => ({ ...(old ?? NONE), ...changes }));
      waiting.current = { ...waiting.current, ...changes };
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => save(), SAVE_AFTER_MS);
    },
    [client, operationId, save],
  );
  useEffect(() => {
    window.addEventListener("pagehide", save);
    return () => {
      window.removeEventListener("pagehide", save);
      save();
    };
  }, [save]);

  return { arrangement: query.data ?? NONE, ready: !query.isPending, change };
}
