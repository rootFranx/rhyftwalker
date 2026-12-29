/** Reports that were logged but came too late to change anything. */
export const REJECTED = "rejected";

const BY_HAND = [
  "host_added", "host_updated", "network_added", "network_updated", "interface_added", "interface_updated",
  "tunnel_declared", "tunnel_updated", "route_added", "route_updated", "dependency_declared", "dependency_updated",
  "dependency_removed", "record_removed", "records_merged",
];
const NOTES = ["note_added", "note_changed", "note_removed"];
const DECISIONS = ["record_accepted", "record_rejected", "conflict_settled"];
const REPORTED = ["record_discovered", "record_changed", "record_missing", "record_seen_again", "observation_conflict"];
const DISCOVERY = [
  "scope_added", "scope_updated", "scope_removed", "discovery_started", "discovery_stop_requested", "discovery_completed",
  "discovery_stopped", "discovery_failed",
];
const ALERTS = ["alert_raised", "alert_acknowledged", "alert_recovered", "alert_closed"];
const TOOLS = [
  "integration_added", "integration_updated", "integration_removed", "integration_online", "integration_failed",
  "integration_offline",
];
const OPERATION = ["operation_created", "operation_renamed", "operation_archived", "operation_restored", "engagement_updated"];
const STATES = ["tunnel_state_reported"];

/** Kinds an operator asks for by what they are about, not by type name. */
export const TOPICS: Record<string, { label: string; types: string[] }> = {
  changes: { label: "changes made by hand", types: [...BY_HAND, ...NOTES, ...DECISIONS, ...OPERATION] },
  alerts: { label: "alerts", types: ALERTS },
  states: { label: "tunnel states", types: STATES },
  discovery: { label: "discovery and scans", types: DISCOVERY },
  observations: { label: "what sources reported", types: [...REPORTED, ...DECISIONS] },
  notes: { label: "notes", types: NOTES },
  tools: { label: "tunnel tools", types: TOOLS },
};

export const EVENT_TYPES = [...BY_HAND, ...NOTES, ...DECISIONS, ...REPORTED, ...DISCOVERY, ...ALERTS, ...TOOLS, ...OPERATION, ...STATES].sort();
