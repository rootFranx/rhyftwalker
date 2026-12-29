import { useObservationsOf } from "../../api/queries";
import type { Observation } from "../../api/types";
import { Time } from "../../components/common";
import { useWorkspace } from "../../state/workspace";

export interface PortReport {
  key: string;
  source: string;
  at: string;
  /** The last time it looked, the host did not answer at all. */
  goneSince: string | null;
  open: number[];
  refused: number[];
}

const numbers = (value: unknown) => (Array.isArray(value) ? value.filter((item): item is number => typeof item === "number") : []);

/** What each scan last found on a host. Two scans can disagree, so they are never merged. */
export const portReports = (observations: Observation[], hostId: string): PortReport[] =>
  observations
    .filter((item) => item.entity_id === hostId && item.entity_type === "host" && Array.isArray(item.data.details?.open_ports))
    .map((item) => ({
      key: item.id,
      source: item.source_name,
      at: item.last_observed_at,
      goneSince: item.missing_since,
      open: numbers(item.data.details?.open_ports),
      refused: numbers(item.data.details?.refused_ports),
    }));

/** The open ports of a host, with who saw them and when. */
export function OpenPorts({ hostId }: { hostId: string }) {
  const { operation } = useWorkspace();
  const observations = useObservationsOf(operation.id, hostId);
  if (!observations.data) return null;
  const reports = portReports(observations.data, hostId);
  if (reports.length === 0) return <p className="muted">No scan has looked at this host.</p>;
  return (
    <ul className="space-y-4">
      {reports.map((report) => (
        <li key={report.key} className="space-y-1.5">
          {report.open.length > 0 ? (
            <ul className={`flex flex-wrap gap-1.5 ${report.goneSince ? "opacity-60" : ""}`} aria-label="Open ports">
              {report.open.map((port) => (
                <li key={port} className="border border-ember px-2 py-0.5 font-mono">
                  {port}
                </li>
              ))}
            </ul>
          ) : (
            <p>None of the ports it tried were open.</p>
          )}
          <p className="muted text-xs leading-relaxed">
            {report.source}, <Time value={report.at} age />
            {report.refused.length > 0 && (
              <>
                . Refused: <span className="font-mono">{report.refused.join(", ")}</span>
              </>
            )}
          </p>
          {report.goneSince && (
            <p className="text-xs text-gold">
              No answer since <Time value={report.goneSince} age />, so these may be closed now.
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
