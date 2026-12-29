import type { Outcome, ReachItem } from "../../api/types";
import { hostName } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";
import { OutcomeMark } from "./parts";

/** Never added up: a host behind one open port, or a doubtful tunnel, is not a host that can be reached. */
const GROUPS: [Outcome, string][] = [
  ["reachable", "Complete route"],
  ["uncertain", "Uncertain"],
  ["port_only", "Single port only"],
  ["unreachable", "No route"],
];
const NAMED = 24;

export const countOf = (items: ReachItem[], outcome: Outcome) => items.filter((item) => item.outcome === outcome).length;

/** How many hosts there are of each kind. */
export function ReachCounts({ items }: { items: ReachItem[] }) {
  return (
    <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5" aria-label="Hosts by kind of route">
      {GROUPS.map(
        ([outcome, label]) =>
          countOf(items, outcome) > 0 && (
            <li key={outcome}>
              <OutcomeMark outcome={outcome} label={`${label}: ${countOf(items, outcome)}`} />
            </li>
          ),
      )}
    </ul>
  );
}

/** The hosts themselves, by what is known about the way to them. */
export function ReachGroups({ items, onOpen }: { items: ReachItem[]; onOpen: (id: string) => void }) {
  const { hostById } = useWorkspace();
  return (
    <dl className="space-y-3">
      {GROUPS.map(([outcome, label]) => {
        const group = items.filter((item) => item.outcome === outcome);
        return (
          group.length > 0 && (
            <div key={outcome} className="grid gap-x-6 gap-y-1 sm:grid-cols-[12rem_minmax(0,1fr)]">
              <dt>
                <OutcomeMark outcome={outcome} label={`${label}: ${group.length}`} />
              </dt>
              <dd className="flex flex-wrap gap-x-5 gap-y-1.5">
                {group.slice(0, NAMED).map((item) => (
                  <span key={item.id}>
                    <button type="button" className="link" onClick={() => onOpen(item.id)}>
                      {hostName(hostById.get(item.id))}
                    </button>
                    {outcome === "port_only" && (
                      <span className="muted ml-2 text-xs">
                        <span className="font-mono">{item.ports.join(", ")}</span>
                        {!item.certain && ", uncertain"}
                      </span>
                    )}
                  </span>
                ))}
                {group.length > NAMED && <span className="muted">and {group.length - NAMED} more</span>}
              </dd>
            </div>
          )
        );
      })}
    </dl>
  );
}
