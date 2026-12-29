import type { Provenance } from "../api/types";
import { words } from "../graph/names";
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

/** How a record is known, in a sentence, so nobody takes a report for a fact somebody checked. */
export function HowKnown({ record }: { record: Provenance }) {
  if (record.last_observed_at === null) {
    return <>entered by hand{record.evidence_source !== "manual" && `, from ${record.evidence_source}`}</>;
  }
  return (
    <>
      reported by {record.evidence_source}, {record.review_status === "discovered" ? "not confirmed by anyone" : "confirmed by an operator"}
      {record.is_stale && <span className="block text-gold">Not seen by any source lately, so it may have changed.</span>}
      {record.confirmed_fields.length > 0 && (
        <span className="muted block">Set by hand: {record.confirmed_fields.map((field) => words(field.replace(/_id$/, ""))).join(", ")}</span>
      )}
    </>
  );
}
