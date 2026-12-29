import { useState } from "react";
import { download, openPage } from "../../api/client";
import { useNotes } from "../../api/queries";
import { ErrorNote } from "../../components/common";
import { useWorkspace } from "../../state/workspace";

/** Sent to the server, which leaves them out. Nothing is only hidden here. */
const LEAVE_OUT = [
  ["client", "Client and engagement text", "Client, reference, description, rules of engagement and engagement notes. The name of the operation stays."],
  ["notes", "Operator notes", "Everything written on records."],
  ["people", "Who did what", "Names of operators, tokens and reporters."],
  ["mac", "MAC addresses", "In the records, in evidence and in the history."],
  ["evidence", "Raw evidence", "What each source reported, open ports included."],
  ["events", "Event history", "The log of the operation."],
] as const;

const stamp = () => new Date().toISOString().slice(0, 16).replace(/[-:]/g, "").replace("T", "-");
/** Hostile or odd characters in an operation's name have no place in a file name. */
const fileName = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "operation";

export default function ReportPage() {
  const { operation, hosts, networks, interfaces, tunnels, routes, dependencies } = useWorkspace();
  const notes = useNotes(operation.id);
  const [leftOut, setLeftOut] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);

  const query = leftOut.length ? `?${new URLSearchParams(leftOut.map((item) => ["leave_out", item]))}` : "";
  const base = `/operations/${operation.id}`;
  const run = async (key: string, job: () => Promise<void>) => {
    setBusy(key);
    setError(null);
    await job().catch((cause: Error) => setError(cause));
    setBusy(null);
  };
  const save = (key: string, path: string, name: string) => run(key, () => download(`${base}${path}${query}`, `${fileName(operation.name)}-${name}`));

  const tables: [string, string, number | null, boolean][] = [
    ["hosts", "Hosts", hosts.length, true],
    ["networks", "Networks", networks.length, true],
    ["interfaces", "Interfaces", interfaces.length, true],
    ["tunnels", "Tunnels", tunnels.length, true],
    ["routes", "Routing table entries", routes.length, true],
    ["dependencies", "Dependencies", dependencies.length, true],
    ["ports", "Open ports", null, !leftOut.includes("evidence")],
    ["notes", "Notes", notes.data?.length ?? null, !leftOut.includes("notes")],
    ["events", "Events", null, !leftOut.includes("events")],
  ];

  return (
    <div className="mx-auto grid max-w-6xl gap-x-16 gap-y-12 p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] lg:p-10">
      <header className="lg:col-span-2">
        <h2 className="title">Report and export</h2>
        <p className="muted mt-1 max-w-2xl leading-relaxed">
          Made from the records as they are now. Files are saved on this machine and nothing is sent anywhere.
        </p>
      </header>
      <div className="space-y-12">
        {error && <ErrorNote error={error} />}
        <section aria-labelledby="report-heading" className="space-y-4 border-l-2 border-ember pl-6">
          <h3 id="report-heading" className="text-xl font-medium">
            Engagement report
          </h3>
          <p className="max-w-xl leading-relaxed text-ivory/80">
            One page that needs nothing else: scope, summary, a drawing of the network, every record, the routes that matter with
            their evidence, single points of failure, open issues and what could not be verified. It says of each statement whether
            it was observed, entered by hand, inferred or not verified. Print it from the browser for a PDF.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => void save("report", "/report", `report-${stamp()}.html`)}>
              {busy === "report" ? "Making the report…" : "Download report"}
            </button>
            <button type="button" className="btn" disabled={busy !== null} onClick={() => void run("open", () => openPage(`${base}/report${query}`))}>
              Read it now
            </button>
          </div>
        </section>
        <section aria-labelledby="json-heading" className="space-y-3">
          <h3 id="json-heading" className="heading">
            Whole operation
          </h3>
          <p className="muted max-w-xl leading-relaxed">
            Every record as JSON, with the ids that link them, their evidence and when each was seen. Addresses and file names of
            connected tools are never included.
          </p>
          <button type="button" className="btn" disabled={busy !== null} onClick={() => void save("json", "/export", `export-${stamp()}.json`)}>
            {busy === "json" ? "Exporting…" : "Download JSON"}
          </button>
        </section>
        <section aria-labelledby="csv-heading">
          <h3 id="csv-heading" className="heading">
            Tables
          </h3>
          <p className="muted mb-3 mt-1 max-w-xl leading-relaxed">CSV for a spreadsheet, with the same ids as the JSON.</p>
          <ul className="border-t border-blood/60">
            {tables.map(([key, label, count, available]) => (
              <li key={key} className="flex items-center gap-4 border-b border-blood/60 py-1.5">
                <span className="flex-1">
                  {label}
                  {count !== null && <span className="muted ml-3 font-mono text-xs">{count}</span>}
                </span>
                {available ? (
                  <button type="button" className="btn btn-quiet" aria-label={`Download ${label.toLowerCase()} as CSV`} disabled={busy !== null} onClick={() => void save(key, `/export/${key}.csv`, `${key}-${stamp()}.csv`)}>
                    {busy === key ? "Exporting…" : "Download CSV"}
                  </button>
                ) : (
                  <span className="muted px-1.5 py-1.5">left out</span>
                )}
              </li>
            ))}
          </ul>
        </section>
      </div>
      <fieldset className="h-fit space-y-4 border border-blood bg-surface p-5">
        <legend className="heading px-2">Leave out</legend>
        <p className="muted !mt-0 leading-relaxed">Applies to the report and to every export.</p>
        {LEAVE_OUT.map(([key, label, detail]) => (
          <label key={key} className="grid cursor-pointer grid-cols-[1rem_minmax(0,1fr)] gap-x-3">
            <input
              type="checkbox"
              className="mt-1 self-start accent-gold"
              aria-describedby={`leave-${key}`}
              checked={leftOut.includes(key)}
              onChange={(e) => setLeftOut(e.target.checked ? [...leftOut, key] : leftOut.filter((item) => item !== key))}
            />
            <span>
              {label}
              <span id={`leave-${key}`} className="muted block text-xs leading-relaxed">
                {detail}
              </span>
            </span>
          </label>
        ))}
      </fieldset>
    </div>
  );
}
