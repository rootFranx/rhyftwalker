import type { ReactNode } from "react";
import { StateMark, Time } from "../../components/common";
import { hostName, networkName, routeVia, tunnelEnds, tunnelKind } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";

const KNOWN = { confirmed: "confirmed", discovered: "discovered, not confirmed", rejected: "rejected" } as const;

/** What an object on the canvas is, in a few lines. Clicking it says the rest. */
export function Hovered({ id }: { id: string }): ReactNode {
  const { hostById, networkById, tunnelById, interfaces, tunnels, routes } = useWorkspace();
  const [kind, key] = [id.slice(0, id.indexOf(":")), id.slice(id.lastIndexOf(":") + 1)];
  const lines = (name: string, record: { review_status: keyof typeof KNOWN; is_stale: boolean }, ...details: ReactNode[]) => (
    <>
      <p className="font-medium">{name}</p>
      {details.filter(Boolean).map((detail, index) => (
        <div key={index} className="muted">{detail}</div>
      ))}
      <p className="muted">
        {KNOWN[record.review_status]}
        {record.is_stale && ", stale"}
      </p>
    </>
  );

  const host = hostById.get(key);
  if (host) {
    const own = interfaces.filter((item) => item.host_id === key);
    const through = tunnels.filter((item) => item.source_host_id === key || item.target_host_id === key).length;
    return lines(
      hostName(host), host,
      host.primary_role === "unknown" ? "role not known" : host.primary_role,
      own.length > 0 && <span className="font-mono">{own.slice(0, 3).map((item) => item.ip_address).join(", ")}{own.length > 3 && ` and ${own.length - 3} more`}</span>,
      through > 0 && `${through} ${through === 1 ? "tunnel" : "tunnels"}`,
    );
  }
  const network = networkById.get(key);
  if (network) {
    const count = new Set(interfaces.filter((item) => item.network_id === key).map((item) => item.host_id)).size;
    return lines(networkName(network), network, `${count} ${count === 1 ? "host" : "hosts"} recorded on it`, network.is_target_scope && "marked as target scope");
  }
  const tunnel = tunnelById.get(key);
  if (tunnel) {
    return lines(
      tunnelEnds(tunnel, hostById), tunnel,
      <span className="font-mono">{tunnelKind(tunnel)}</span>,
      <StateMark state={tunnel.state} />,
      tunnel.state_updated_at && <>last reported <Time value={tunnel.state_updated_at} age /></>,
    );
  }
  const own = kind === "interface" ? interfaces.find((item) => item.id === key) : undefined;
  if (own) return lines(own.ip_address, own, `${own.interface_name ?? "interface"} of ${hostName(hostById.get(own.host_id))}`);
  const route = kind === "route" ? routes.find((item) => item.id === key) : undefined;
  return route ? lines(routeVia(route), route, `routing table of ${hostName(hostById.get(route.host_id))}`) : null;
}
