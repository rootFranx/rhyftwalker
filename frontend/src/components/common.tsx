import type { ReactNode } from "react";
import type { TunnelState } from "../api/types";
import { STATE_COLOR } from "../render/palette";
import { formatAge, formatTime } from "./time";

/** State is always shape plus word, never colour alone. */
export function StateGlyph({ state }: { state: TunnelState }) {
  const color = STATE_COLOR[state];
  return (
    <svg viewBox="0 0 12 12" className="size-3 shrink-0" aria-hidden="true">
      {state === "connected" && <circle cx="6" cy="6" r="5" fill={color} />}
      {state === "reachable" && (
        <>
          <circle cx="6" cy="6" r="4.25" fill="none" stroke={color} strokeWidth="1.5" />
          <path d="M6 1.75a4.25 4.25 0 0 1 0 8.5z" fill={color} />
        </>
      )}
      {state === "unknown" && (
        <circle cx="6" cy="6" r="4.25" fill="none" stroke={color} strokeWidth="1.5" strokeDasharray="2.2 1.6" />
      )}
      {state === "disconnected" && (
        <path d="M2 2l8 8M10 2l-8 8" stroke={color} strokeWidth="2" fill="none" />
      )}
    </svg>
  );
}

export function StateMark({ state }: { state: TunnelState }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <StateGlyph state={state} />
      {state}
    </span>
  );
}

export function Time({ value, age = false }: { value: string; age?: boolean }) {
  return (
    <time dateTime={value} title={value} className="whitespace-nowrap font-mono text-xs">
      {formatTime(value)}
      {age && <span className="muted"> ({formatAge(value)})</span>}
    </time>
  );
}

export function Facts({ children }: { children: ReactNode }) {
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-5 gap-y-1.5 text-sm">{children}</dl>
  );
}

export function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="muted">{name}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  );
}

export function ErrorNote({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 border-l-2 border-crimson py-1 pl-3">
      <span>{error.message}</span>
      {retry && (
        <button type="button" className="btn" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="max-w-md py-10">
      <p className="heading">{title}</p>
      {children && <div className="muted mt-2 space-y-4 leading-relaxed">{children}</div>}
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <p role="status" className="loading muted py-4">
      Loading {what}…
    </p>
  );
}
