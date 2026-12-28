import type { Provenance } from "../api/types";
import { Time } from "./common";

/** Filled once an operator vouches for it, hollow until then. Always shape plus word. */
export function TrustMark({ record }: { record: Provenance }) {
  const discovered = record.review_status === "discovered";
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <svg viewBox="0 0 12 12" className="size-3 shrink-0" aria-hidden="true">
        <rect
          x="1.75"
          y="1.75"
          width="8.5"
          height="8.5"
          fill={discovered || record.is_stale ? "none" : "#F5EEE5"}
          stroke={discovered ? "#F5C76B" : "#F5EEE5"}
          strokeWidth="1.5"
          strokeDasharray={record.is_stale ? "2 1.5" : undefined}
        />
      </svg>
      {record.review_status}
      {record.is_stale && ", stale"}
    </span>
  );
}

export function LastSeen({ record }: { record: Provenance }) {
  return record.last_observed_at ? (
    <Time value={record.last_observed_at} age />
  ) : (
    <span className="muted">entered by hand</span>
  );
}
