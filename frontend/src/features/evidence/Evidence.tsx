import type { ReactNode } from "react";
import { useObservationsOf, useWrite } from "../../api/queries";
import type { Conflict, Observation, Provenance, RecordType } from "../../api/types";
import { ErrorNote, Fact, Facts, Loading, Time } from "../../components/common";
import { hostName, networkName, tunnelEnds, words } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";

export interface ReviewItem {
  type: RecordType;
  id: string;
}

export function useReview() {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  return {
    ...write,
    decide: (action: "accept" | "reject", items: ReviewItem[]) =>
      write.mutate({ method: "POST", path: "/review", body: { operation_id: operation.id, action, items } }),
  };
}

/** Asks for a decision on a record nobody has vouched for yet. */
export function ReviewBar({ item, record }: { item: ReviewItem; record: Provenance }) {
  const review = useReview();
  if (record.review_status !== "discovered") return null;
  return (
    <div className="space-y-2.5 border-l-2 border-gold py-1 pl-3">
      <p>
        Reported by {record.evidence_source}. Accepting it keeps later reports from changing its values.
      </p>
      <div className="flex gap-2">
        <button type="button" className="btn btn-primary" disabled={review.isPending} onClick={() => review.decide("accept", [item])}>
          Accept
        </button>
        <button type="button" className="btn" disabled={review.isPending} onClick={() => review.decide("reject", [item])}>
          Reject
        </button>
      </div>
      {review.error && <ErrorNote error={review.error} />}
    </div>
  );
}

/** Resolves an id in a reported value to the name an operator knows it by. */
export function useValueName() {
  const { hostById, networkById, tunnelById } = useWorkspace();
  return (field: string, value: unknown): string => {
    if (value === null || value === undefined || value === "") return "nothing";
    const text = String(value);
    if (field.endsWith("host_id")) return hostName(hostById.get(text));
    const network = field === "network_id" && networkById.get(text);
    if (network) return networkName(network);
    const tunnel = field === "tunnel_id" && tunnelById.get(text);
    return tunnel ? tunnelEnds(tunnel, hostById) : words(text);
  };
}

export const fieldName = (field: string) => words(field.replace(/_id$/, ""));

export function ConflictNote({ observation, field, conflict }: { observation: Observation; field: string; conflict: Conflict }) {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const name = useValueName();
  const settle = (use: "reported" | "recorded") =>
    write.mutate({ method: "POST", path: `/observations/${observation.id}/settle`, body: { field, use } });
  return (
    <div className="space-y-2 border-l-2 border-gold py-1 pl-3">
      <p>
        <span className="font-medium first-letter:uppercase">{fieldName(field)}</span>: recorded as{" "}
        <span className="font-mono">{name(field, conflict.recorded)}</span>, but {observation.source_name} reports{" "}
        <span className="font-mono">{name(field, conflict.reported)}</span>.
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" disabled={write.isPending} onClick={() => settle("recorded")}>
          Keep recorded
        </button>
        <button type="button" className="btn" disabled={write.isPending} onClick={() => settle("reported")}>
          Use reported
        </button>
      </div>
      {write.error && <ErrorNote error={write.error} />}
    </div>
  );
}

export const openConflicts = (observation: Observation) =>
  Object.entries(observation.conflicts).filter(([, conflict]) => !conflict.dismissed);

function detail(value: unknown): ReactNode {
  if (value === null || value === undefined) return <span className="muted">not reported</span>;
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">none</span>;
    return value.every((item) => typeof item !== "object") ? (
      <span className="font-mono text-xs">{value.join(", ")}</span>
    ) : (
      <ul className="space-y-1">
        {value.map((item, index) => (
          <li key={index} className="font-mono text-xs">
            {Object.entries(item as object).map(([key, inner]) => `${words(key)} ${String(inner)}`).join(", ")}
          </li>
        ))}
      </ul>
    );
  }
  return <span className="font-mono text-xs">{String(value)}</span>;
}

/** Every value a source and the record disagree on, to be settled where the record is read. */
export function Disputes({ id }: { id: string }) {
  const { operation } = useWorkspace();
  const observations = useObservationsOf(operation.id, id);
  return observations.data?.flatMap((item) =>
    openConflicts(item).map(([field, conflict]) => (
      <ConflictNote key={`${item.id} ${field}`} observation={item} field={field} conflict={conflict} />
    )),
  );
}

/** Shown by OpenPorts, where they are easier to find. */
const PORTS = ["open_ports", "refused_ports"];

const KIND = { discovery: "Discovery", ligolo: "Ligolo-ng", chisel: "Chisel" };

/** Every source's own account of this record, kept apart from what is recorded. */
export function EvidenceList({ id }: { id: string }) {
  const { operation } = useWorkspace();
  const observations = useObservationsOf(operation.id, id);
  const name = useValueName();
  if (observations.error) return <ErrorNote error={observations.error} />;
  if (!observations.data) return <Loading what="evidence" />;
  if (observations.data.length === 0) {
    return <p className="muted">Entered by hand. No tool or scan has reported it.</p>;
  }
  return (
    <ul className="space-y-5">
      {observations.data.map((item) => (
        <li key={item.id} className="space-y-2.5">
          <p className="font-medium">
            {item.source_name}{" "}
            {item.source_name !== KIND[item.source_kind] && <span className="muted font-normal">{KIND[item.source_kind]}</span>}
          </p>
          <Facts>
            <Fact name="First seen">
              <Time value={item.first_observed_at} />
            </Fact>
            <Fact name="Last seen">
              <Time value={item.last_observed_at} age />
            </Fact>
            {item.missing_since && (
              <Fact name="Gone since">
                <Time value={item.missing_since} age />
              </Fact>
            )}
            {Object.entries(item.conflicts).map(([field, conflict]) => (
              <Fact key={`conflict ${field}`} name={fieldName(field)}>
                reports <span className="font-mono text-xs">{name(field, conflict.reported)}</span>
                {conflict.dismissed ? ", you kept the recorded value" : ", not settled"}
              </Fact>
            ))}
            {Object.entries(item.data.details ?? {}).filter(([key]) => !PORTS.includes(key)).map(([key, value]) => (
              <Fact key={key} name={words(key)}>
                {detail(value)}
              </Fact>
            ))}
          </Facts>
        </li>
      ))}
    </ul>
  );
}
