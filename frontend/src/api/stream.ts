import { ApiError, openStream } from "./client";
import type { OperationEvent } from "./types";

/**
 * Whether changes arrive by themselves.
 * polling: they do not, but the backend answers, so records are read again on an interval.
 * offline: the backend does not answer either.
 */
export type LiveStatus = "connecting" | "live" | "polling" | "offline";

interface Listener {
  onStatus: (status: LiveStatus) => void;
  /** From here on nothing is missed. What was read before may be older. */
  onReady: () => void;
  onChange: (event: OperationEvent) => void;
}

/** The backend says something every 10 seconds, so this long without a word means the connection is dead. */
const SILENCE_MS = 25_000;
const LONGEST_WAIT_MS = 15_000;
/** A browser keeps only six connections to one server, which hidden tabs would use up. */
const HIDDEN_MS = 5_000;

/** Reads server-sent events. The browser's own EventSource cannot send the session. */
async function* messages(response: Response): AsyncGenerator<{ kind: string; id: number | null; data: unknown } | null> {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      const parts = (rest + decoder.decode(value, { stream: true })).split("\n\n");
      rest = parts.pop()!;
      if (parts.length === 0) yield null;
      for (const part of parts) {
        const field = (name: string) =>
          part.split("\n").find((line) => line.startsWith(`${name}: `))?.slice(name.length + 2);
        const [kind, data, id] = [field("event"), field("data"), field("id")];
        yield kind && data ? { kind, id: id ? Number(id) : null, data: JSON.parse(data) as unknown } : null;
      }
    }
  } finally {
    void reader.cancel().catch(() => undefined);
  }
}

/** Listens until told to stop, and picks up after the last event whenever the connection was lost. */
export function listen(operationId: string, { onStatus, onReady, onChange }: Listener): () => void {
  let stopped = false;
  let cursor: number | undefined;
  let connection: AbortController | null = null;
  let wake: () => void = () => undefined;
  let hiding: ReturnType<typeof setTimeout> | undefined;

  const pause = (ms: number) =>
    new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, ms);
      wake = () => {
        clearTimeout(timer);
        resolve();
      };
    });

  /** Returns whether it was ever ready, and rejects if the backend refused or could not be reached. */
  const once = async (): Promise<boolean> => {
    connection = new AbortController();
    const { signal } = connection;
    const abort = () => connection?.abort();
    let watchdog = setTimeout(abort, SILENCE_MS);
    let ready = false;
    try {
      const response = await openStream("/events/stream", { operation_id: operationId, after: cursor }, signal);
      for await (const message of messages(response)) {
        if (signal.aborted) return ready;
        clearTimeout(watchdog);
        watchdog = setTimeout(abort, SILENCE_MS);
        if (message === null) continue;
        if (message.kind === "ready") {
          ready = true;
          // After a restore the log can end before what was seen, so this can go back.
          cursor = (message.data as { cursor: number }).cursor;
          onStatus("live");
          onReady();
        } else if (message.kind === "change") {
          const event = message.data as OperationEvent;
          if (cursor !== undefined && event.id <= cursor) continue;
          cursor = event.id;
          onChange(event);
        } else if (message.id !== null && (cursor === undefined || message.id > cursor)) {
          cursor = message.id;
        }
      }
      return ready;
    } catch (error) {
      if (signal.aborted || !(error instanceof ApiError)) return ready;
      throw error;
    } finally {
      clearTimeout(watchdog);
    }
  };

  const run = async () => {
    let failures = 0;
    while (!stopped) {
      if (document.hidden && hiding === undefined) {
        await pause(2 ** 30);
        continue;
      }
      let unreachable = false;
      try {
        if (await once()) failures = 0;
      } catch (error) {
        unreachable = (error as ApiError).status === null;
      }
      if (stopped) return;
      onStatus(unreachable ? "offline" : "polling");
      await pause(Math.min(LONGEST_WAIT_MS, 1000 * 2 ** failures++));
    }
  };

  const onVisibility = () => {
    clearTimeout(hiding);
    hiding = undefined;
    if (!document.hidden) return wake();
    hiding = setTimeout(() => {
      hiding = undefined;
      connection?.abort();
    }, HIDDEN_MS);
  };
  const onOnline = () => wake();
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("online", onOnline);
  onStatus("connecting");
  void run();

  return () => {
    stopped = true;
    clearTimeout(hiding);
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("online", onOnline);
    connection?.abort();
    wake();
  };
}
