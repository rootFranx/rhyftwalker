import type { OperationEvent, Tunnel } from "../../api/types";
import { hostName, networkName, tunnelEnds, words } from "../../graph/names";
import type { EntityRef } from "../../graph/model";
import type { Infrastructure } from "../../state/workspace";

export interface EventDescription {
  summary: string;
  subject: EntityRef | null;
  /** The report was logged but did not change the tunnel's state. */
  rejected: boolean;
}

type Names = Pick<Infrastructure, "hostById" | "networkById" | "tunnelById">;

/** Says what happened in words. Unrecognised types fall back to their raw name. */
export function describeEvent(event: OperationEvent, names: Names): EventDescription {
  const p = event.payload;
  const str = (key: string) => (typeof p[key] === "string" ? (p[key] as string) : null);
  const host = names.hostById.get(str("host_id") ?? "");
  const network = names.networkById.get(str("network_id") ?? "");
  const tunnelById = (id: string | null): Tunnel | undefined => names.tunnelById.get(id ?? "");
  const tunnel = tunnelById(str("tunnel_id"));
  const ends = (item: Tunnel | undefined) => (item ? tunnelEnds(item, names.hostById) : "a tunnel");
  const changed = Object.keys((p.changes as object | undefined) ?? {}).map(words).join(", ");
  const at = (type: EntityRef["type"], id: string | null): EntityRef | null => (id ? { type, id } : null);

  const result = (summary: string, subject: EntityRef | null, rejected = false) => ({
    summary,
    subject,
    rejected,
  });
  switch (event.event_type) {
    case "operation_created":
      return result(`Operation “${str("name")}” created`, null);
    case "host_added":
      return result(`Host ${str("hostname") ?? hostName(host)} recorded`, at("host", str("host_id")));
    case "host_updated":
      return result(`Host ${hostName(host)} updated: ${changed}`, at("host", str("host_id")));
    case "network_added":
      return result(
        `Network ${str("label") ? `${str("label")} (${str("cidr")})` : str("cidr")} recorded`,
        at("network", str("network_id")),
      );
    case "network_updated":
      return result(
        `Network ${network ? networkName(network) : ""} updated: ${changed}`,
        at("network", str("network_id")),
      );
    case "interface_added":
      return result(`Address ${str("ip_address")} recorded on ${hostName(host)}`, at("interface", str("interface_id")));
    case "interface_updated":
      return result(`Interface on ${hostName(host)} updated: ${changed}`, at("interface", str("interface_id")));
    case "tunnel_declared":
      return result(`Tunnel ${ends(tunnel)} recorded (${str("technology")})`, at("tunnel", str("tunnel_id")));
    case "tunnel_updated":
      return result(`Tunnel ${ends(tunnel)} updated: ${changed}`, at("tunnel", str("tunnel_id")));
    case "tunnel_state_reported": {
      const rejected = p.applied === false;
      const base = `${ends(tunnel)} reported ${str("reported_state")} by ${str("reporter")}`;
      return result(
        rejected ? `${base}. Not applied: a newer report says ${str("current_state_at_report_time")}` : base,
        at("tunnel", str("tunnel_id")),
        rejected,
      );
    }
    case "dependency_declared":
      return result(
        `${ends(tunnelById(str("dependent_tunnel_id")))} now depends on ${ends(tunnelById(str("depends_on_tunnel_id")))}`,
        at("tunnel", str("dependent_tunnel_id")),
      );
    default:
      return result(words(event.event_type), null);
  }
}
