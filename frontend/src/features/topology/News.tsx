import { useEffect, useRef, useState } from "react";
import { changesBetween, type Change } from "../../graph/changes";
import { refKey, type EntityRef, type InfrastructureGraph } from "../../graph/model";
import { tunnelEnds } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";

const NONE: Change[] = [];

/** What changed in the record while this page has been open. */
export function useChanges(graph: InfrastructureGraph) {
  const seen = useRef(graph);
  const [latest, setLatest] = useState(NONE);
  const [unread, setUnread] = useState(NONE);
  useEffect(() => {
    const changes = changesBetween(seen.current, graph);
    seen.current = graph;
    if (changes.length === 0) return;
    setLatest(changes);
    // The newest word on an object replaces what was said about it before.
    const ids = new Set(changes.map((change) => change.id));
    setUnread((current) => [...changes, ...current.filter((change) => !ids.has(change.id))]);
  }, [graph]);
  return { latest, unread, dismiss: () => setUnread(NONE) };
}

const SHOWN = 4;

/** The same news the canvas animates, in words. */
export function News({ changes, onSelect, onDismiss }: { changes: Change[]; onSelect: (ref: EntityRef) => void; onDismiss: () => void }) {
  const { tunnelById, hostById } = useWorkspace();
  const say = (change: Change) => {
    const tunnel = change.ref.type === "tunnel" ? tunnelById.get(change.ref.id) : undefined;
    const name = tunnel ? tunnelEnds(tunnel, hostById) : change.label;
    if (change.kind === "state") return `${name} is now ${change.state}`;
    if (change.kind === "added") return `New ${change.ref.type}: ${name}`;
    return change.kind === "stale" ? `${name} has gone stale` : `${name} is seen again`;
  };
  // Addresses and routes arrive with their host, which already says it.
  const worth = changes.filter((change) => change.ref.type !== "interface" && change.ref.type !== "route");
  return (
    <div role="status" aria-label="Changes since you opened this page">
      {worth.length > 0 && (
        <div className="pointer-events-auto mb-2 w-72 border-l-2 border-gold bg-void py-1 pl-3 text-sm">
          <ul className="space-y-1">
            {worth.slice(0, SHOWN).map((change) => (
              <li key={refKey(change.ref)}>
                <button type="button" className="link text-left" onClick={() => onSelect(change.ref)}>
                  {say(change)}
                </button>
              </li>
            ))}
          </ul>
          <button type="button" className="btn btn-quiet -ml-1.5" onClick={onDismiss}>
            {worth.length > SHOWN ? `Dismiss these and ${worth.length - SHOWN} more` : "Dismiss"}
          </button>
        </div>
      )}
    </div>
  );
}
