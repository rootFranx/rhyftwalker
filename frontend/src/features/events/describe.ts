import type { Host, Network, OperationEvent, Tunnel } from "../../api/types";
import { hostName, networkName, tunnelEnds, words } from "../../graph/names";
import type { EntityRef } from "../../graph/model";
import { outcome } from "../discovery/outcome";
import type { Infrastructure } from "../../state/workspace";

export interface EventDescription {
  summary: string;
  subject: EntityRef | null;
  /** The report was logged but did not change the tunnel's state. */
  rejected: boolean;
}

export type Names = Pick<Infrastructure, "hostById" | "networkById" | "tunnelById">;

const NO_NAMES: Names = { hostById: new Map(), networkById: new Map(), tunnelById: new Map() };

/**
 * What the log itself says records were called, for those that no longer
 * exist. Give it events newest first, as the API does: the latest copy wins.
 */
export function namesInLog(events: OperationEvent[]): Names {
  const found = { hostById: new Map<string, Host>(), networkById: new Map<string, Network>(), tunnelById: new Map<string, Tunnel>() };
  const keep = (value: unknown) => {
    if (typeof value !== "object" || value === null || !("id" in value)) return;
    const id = String(value.id);
    if ("primary_role" in value && !found.hostById.has(id)) found.hostById.set(id, value as unknown as Host);
    else if ("tunnel_type" in value && !found.tunnelById.has(id)) found.tunnelById.set(id, value as unknown as Tunnel);
    else if ("cidr" in value && !found.networkById.has(id)) found.networkById.set(id, value as unknown as Network);
  };
  for (const { payload } of events) {
    keep(payload.record);
    keep(payload.merged_record);
  }
  return found;
}

/**
 * Says what happened in words. Unrecognised types fall back to their raw name.
 * `past` only names records that are gone; it never makes one look present.
 */
export function describeEvent(event: OperationEvent, names: Names, past: Names = NO_NAMES): EventDescription {
  const p = event.payload;
  const str = (key: string) => (typeof p[key] === "string" ? (p[key] as string) : null);
  const hosts = new Map([...past.hostById, ...names.hostById]);
  const host = hosts.get(str("host_id") ?? "");
  const networkId = str("network_id") ?? "";
  const network = names.networkById.get(networkId) ?? past.networkById.get(networkId);
  const tunnelById = (id: string | null): Tunnel | undefined => names.tunnelById.get(id ?? "") ?? past.tunnelById.get(id ?? "");
  const tunnel = tunnelById(str("tunnel_id"));
  const ends = (item: Tunnel | undefined) => (item ? tunnelEnds(item, hosts) : "a tunnel");
  const changed = Object.keys((p.changes as object | undefined) ?? {}).map(words).join(", ");
  const exists = (type: EntityRef["type"], id: string) =>
    type === "host" ? names.hostById.has(id) : type === "network" ? names.networkById.has(id) : type === "tunnel" ? names.tunnelById.has(id) : true;
  // A record that has since been rejected, merged or removed has nothing to link to.
  const at = (type: EntityRef["type"], id: string | null): EntityRef | null => (id && exists(type, id) ? { type, id } : null);

  const recordType = str("entity_type");
  const record = `${recordType ? words(recordType) : "record"} ${str("name") ?? ""}`.trim();
  const Record = record.charAt(0).toUpperCase() + record.slice(1);
  const recordRef = recordType ? at(recordType as EntityRef["type"], str("entity_id")) : null;
  const alertRef = ["host", "network", "tunnel"].includes(str("subject_type") ?? "") ? at(str("subject_type") as EntityRef["type"], str("subject_id")) : null;
  const counts = (p.result ?? {}) as globalThis.Record<string, number>;
  const what =
    p.kind === "remote" ? `Scan of ${str("target")}` : p.kind === "local" ? "Interface collection on the backend machine" : "Import of a collected file";

  const result = (summary: string, subject: EntityRef | null, rejected = false) => ({
    summary,
    subject,
    rejected,
  });
  switch (event.event_type) {
    case "operation_created":
      return result(`Operation “${str("name")}” created`, null);
    case "operation_renamed":
      return result(`Operation renamed from “${String((p.previous as globalThis.Record<string, unknown>).name)}” to “${str("name")}”`, null);
    case "operation_archived":
      return result("Operation archived", null);
    case "operation_restored":
      return result("Operation restored from the archive", null);
    case "operation_deleted":
      return result("Operation deleted", null);
    case "engagement_updated":
      return result(`Engagement updated: ${changed}`, null);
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
    case "route_added": {
      const route = (p.record ?? {}) as globalThis.Record<string, unknown>;
      return result(`Route to ${String(route.destination)} recorded on ${hostName(host)}`, at("route", str("entity_id")));
    }
    case "route_updated":
      return result(`Route ${str("name") ?? ""} on ${hostName(host)} updated: ${changed}`, at("route", str("entity_id")));
    case "alert_raised":
      return result(`Alert${p.again ? ", again" : ""}: ${str("summary")}`, alertRef);
    case "alert_acknowledged":
      return result(`Alert acknowledged: ${str("summary")}`, alertRef);
    case "alert_recovered":
      return result(`Alert over, recovered: ${str("summary")}`, alertRef);
    case "alert_closed":
      return result(`Alert closed, no longer recorded or watched: ${str("summary")}`, null);
    case "dependency_declared":
      return result(
        `${ends(tunnelById(str("dependent_tunnel_id")))} now depends on ${ends(tunnelById(str("depends_on_tunnel_id")))}`,
        at("tunnel", str("dependent_tunnel_id")),
      );
    case "dependency_updated":
      return result(`Dependency corrected: ${str("name")}`, at("tunnel", str("dependent_tunnel_id")));
    case "dependency_removed":
      return result(`Dependency removed: ${str("name")}`, at("tunnel", str("dependent_tunnel_id")));
    case "record_removed": {
      const parts = (p.also_removed as unknown[] | undefined)?.length ?? 0;
      return result(`${Record} removed${parts ? `, with ${parts} ${parts === 1 ? "part" : "parts"} of it` : ""}`, null);
    }
    case "note_added":
      return result(`Note added to ${record}`, recordRef);
    case "note_changed":
      return result(`Note on ${record} edited`, recordRef);
    case "note_removed":
      return result(`Note on ${record} removed`, recordRef);
    case "record_discovered":
      return result(`${Record} discovered by ${str("source_name")}`, recordRef);
    case "record_changed":
      return result(`${Record} changed by ${str("source_name")}: ${changed}`, recordRef);
    case "record_missing":
      return result(`${Record} is no longer seen by ${str("source_name")}`, recordRef);
    case "record_seen_again":
      return result(`${Record} seen again by ${str("source_name")}`, recordRef);
    case "observation_conflict":
      return result(
        `${str("source_name")} reports a different ${words((str("field") ?? "value").replace(/_id$/, ""))} for ${record}. The record was not changed`,
        recordRef,
      );
    case "record_accepted":
      return result(`${Record} accepted`, recordRef);
    case "record_rejected":
      return result(`${Record} rejected`, null);
    case "conflict_settled":
      return result(
        `${Record}: ${str("kept")} ${words((str("field") ?? "value").replace(/_id$/, ""))} kept`,
        recordRef,
      );
    case "records_merged":
      return result(`${str("merged_name")} merged into ${record}`, recordRef);
    case "scope_added":
      return result(`${str("cidr")} authorised for scanning`, at("network", network ? network.id : null));
    case "scope_updated":
      return result(
        `Authorised range ${str("cidr")} ${p.enabled === false ? "changed, switched off" : "changed"}`,
        at("network", network ? network.id : null),
      );
    case "scope_removed":
      return result(`${str("cidr")} is no longer authorised for scanning`, null);
    case "discovery_started":
      return result(`${what} started`, null);
    case "discovery_stop_requested":
      return result(`${what}: stop requested`, null);
    case "discovery_completed":
    case "discovery_stopped": {
      const verb = event.event_type === "discovery_stopped" ? "stopped" : "finished";
      const answered = p.kind === "remote" && counts.answered !== undefined ? `${counts.answered} answered, ` : "";
      return result(`${what} ${verb}: ${answered}${outcome(counts)}`, null);
    }
    case "discovery_failed":
      return result(`${what} failed: ${str("error")}`, null);
    case "integration_added":
      return result(`Connection to ${str("name")} added`, null);
    case "integration_updated":
      return result(`Connection to ${str("name")} changed`, null);
    case "integration_removed":
      return result(`Connection to ${str("name")} removed`, null);
    case "integration_online":
      return result(`${str("name")} is answering`, null);
    case "integration_failed":
      return result(`${str("name")} did not answer: ${str("error")}`, null);
    case "integration_offline":
      return result(`${str("name")} is offline. Its tunnels are now unknown`, null);
    default:
      return result(words(event.event_type), null);
  }
}
