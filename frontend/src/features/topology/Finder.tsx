import { useState } from "react";
import { refKey, type EntityRef } from "../../graph/model";
import { hostName, networkName, tunnelEnds, tunnelKind } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";

const LIMIT = 40;

/** Reaches every object on the canvas by keyboard, which a canvas alone cannot. */
export function Finder({ onSelect }: { onSelect: (ref: EntityRef) => void }) {
  const { hosts, networks, tunnels, interfaces, hostById } = useWorkspace();
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();

  const entries: { ref: EntityRef; name: string; detail: string }[] = [
    ...hosts.map((host) => ({
      ref: { type: "host" as const, id: host.id },
      name: hostName(host),
      detail: [
        host.primary_role,
        ...interfaces.filter((i) => i.host_id === host.id).map((i) => i.ip_address),
      ].join(" "),
    })),
    ...networks.map((network) => ({
      ref: { type: "network" as const, id: network.id },
      name: networkName(network),
      detail: "network",
    })),
    ...tunnels.map((tunnel) => ({
      ref: { type: "tunnel" as const, id: tunnel.id },
      name: tunnelEnds(tunnel, hostById),
      detail: `${tunnelKind(tunnel)} ${tunnel.state}`,
    })),
  ];
  const matches = needle
    ? entries.filter((entry) => `${entry.name} ${entry.detail}`.toLowerCase().includes(needle))
    : [];

  return (
    <div className="w-44 sm:w-64">
      <input
        type="search"
        aria-label="Find a host, network or tunnel"
        placeholder="Find host, network, address…"
        className="field"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setQuery("")}
      />
      {needle && (
        <ul className="max-h-72 overflow-y-auto border border-t-0 border-blood bg-surface">
          {matches.length === 0 && <li className="muted px-3 py-2">Nothing recorded matches.</li>}
          {matches.slice(0, LIMIT).map((entry) => (
            <li key={refKey(entry.ref)}>
              <button
                type="button"
                className="block w-full px-3 py-2 text-left hover:bg-blood"
                onClick={() => {
                  onSelect(entry.ref);
                  setQuery("");
                }}
              >
                <span className="block truncate">{entry.name}</span>
                <span className="muted block truncate font-mono text-xs">{entry.detail}</span>
              </button>
            </li>
          ))}
          {matches.length > LIMIT && (
            <li className="muted px-3 py-2 text-xs">{matches.length - LIMIT} more. Keep typing to narrow.</li>
          )}
        </ul>
      )}
    </div>
  );
}
