import { useState } from "react";
import { isActive, useJobs, useScopes, useWrite } from "../../api/queries";
import type { DiscoveryScope } from "../../api/types";
import { Empty, ErrorNote, Loading } from "../../components/common";
import { Field } from "../../components/form";
import { networkName } from "../../graph/names";
import { useRecorder } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";
import { ScanAllowed, StandingMark, useStanding } from "../engagement/scope";
import { RecordForm } from "../record/RecordForm";
import { JobRow } from "./jobs";

const DEFAULT_PORTS = "22, 80, 135, 139, 443, 445, 3389, 8080";

function ScanForm({ scope, onStarted }: { scope: DiscoveryScope; onStarted: () => void }) {
  const { operation } = useWorkspace();
  const number = (form: FormData, name: string) => Number(form.get(name));
  return (
    <div className="space-y-5 border-l border-blood bg-surface p-5">
      <ScanAllowed cidr={scope.cidr} exclusions={scope.exclusions} />
      <RecordForm
        submitLabel={`Scan ${scope.cidr}`}
        onSaved={onStarted}
        request={(form) => {
          const ports = String(form.get("ports")).split(/[\s,]+/).filter(Boolean).map(Number);
          if (ports.some((port) => !Number.isInteger(port))) throw new Error("Ports must be whole numbers.");
          return {
            method: "POST",
            path: "/discovery/jobs",
            body: {
              kind: "remote",
              operation_id: operation.id,
              scope_id: scope.id,
              options: {
                ports,
                connections_per_second: number(form, "connections_per_second"),
                concurrency: number(form, "concurrency"),
                timeout_seconds: number(form, "timeout_seconds"),
                resolve_names: form.has("resolve_names"),
              },
            },
          };
        }}
      >
        <Field label="Ports" hint="A host counts as found if it accepts or refuses a connection on any of them.">
          {(field) => <input {...field} name="ports" className="field font-mono" defaultValue={DEFAULT_PORTS} required />}
        </Field>
        <div className="grid gap-5 sm:grid-cols-3">
          <Field label="Connections a second">
            {(field) => <input {...field} name="connections_per_second" type="number" min={1} max={500} defaultValue={100} className="field font-mono" required />}
          </Field>
          <Field label="At once">
            {(field) => <input {...field} name="concurrency" type="number" min={1} max={128} defaultValue={32} className="field font-mono" required />}
          </Field>
          <Field label="Wait (seconds)">
            {(field) => <input {...field} name="timeout_seconds" type="number" min={0.1} max={10} step={0.1} defaultValue={1} className="field font-mono" required />}
          </Field>
        </div>
        <label className="flex items-start gap-2.5">
          <input type="checkbox" name="resolve_names" className="mt-0.5 size-4 shrink-0 accent-ember" />
          Look up reverse DNS names. This sends the addresses found to the backend’s DNS server.
        </label>
      </RecordForm>
    </div>
  );
}

function ScopeRow({ scope, busy }: { scope: DiscoveryScope; busy: boolean }) {
  const { operation, networkById } = useWorkspace();
  const open = useRecorder();
  const write = useWrite(operation.id);
  const [configuring, setConfiguring] = useState(false);
  const network = networkById.get(scope.network_id);
  const standing = useStanding("scan_ranges", scope.id);
  return (
    <li className="space-y-4 border-b border-blood/50 py-4">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div>
          <p className={`font-mono text-base ${scope.enabled ? "" : "text-ivory/65"}`}>{scope.cidr}</p>
          <StandingMark standing={standing} />
          <p className="muted">
            {network && networkName(network)}
            {scope.exclusions.length > 0 && `, never contacting ${scope.exclusions.join(", ")}`}
            {!scope.enabled && ", switched off"}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {scope.enabled && (
            <button type="button" className="btn btn-primary" disabled={busy} aria-expanded={configuring} onClick={() => setConfiguring(!configuring)}>
              Set up a scan
            </button>
          )}
          <button type="button" className="btn" onClick={() => open({ form: "scope-edit", id: scope.id })}>
            Exclusions
          </button>
          <button type="button" className="btn" disabled={write.isPending} onClick={() => write.mutate({ method: "PATCH", path: `/discovery/scopes/${scope.id}`, body: { enabled: !scope.enabled } })}>
            {scope.enabled ? "Switch off" : "Switch on"}
          </button>
          <button type="button" className="btn btn-quiet" disabled={write.isPending} onClick={() => write.mutate({ method: "DELETE", path: `/discovery/scopes/${scope.id}` })}>
            Remove
          </button>
        </div>
      </div>
      {write.error && <ErrorNote error={write.error} />}
      {configuring && scope.enabled && !busy && <ScanForm scope={scope} onStarted={() => setConfiguring(false)} />}
    </li>
  );
}

export function ScanPanel() {
  const { operation } = useWorkspace();
  const open = useRecorder();
  const scopes = useScopes(operation.id);
  const jobs = useJobs(operation.id);
  const error = scopes.error ?? jobs.error;
  if (error) return <ErrorNote error={error} />;
  if (!scopes.data || !jobs.data) return <Loading what="scans" />;
  const scans = jobs.data.filter((job) => job.kind === "remote");
  return (
    <div className="space-y-10">
      <section aria-labelledby="scopes">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-xl">
            <h3 id="scopes" className="heading">
              Authorised ranges
            </h3>
            <p className="muted mt-1 leading-relaxed">
              Scans open ordinary TCP connections, and only to addresses that are listed here and allowed by the engagement. They
              start from the machine the backend runs on.
            </p>
          </div>
          <button type="button" className={`btn ${scopes.data.length ? "" : "btn-primary"}`} onClick={() => open({ form: "scope" })}>
            Authorise a range
          </button>
        </div>
        {scopes.data.length === 0 && (
          <Empty title="No range is authorised">
            <p>Until one is, nothing on any network can be scanned.</p>
          </Empty>
        )}
        <ul className="mt-3">
          {scopes.data.map((scope) => (
            <ScopeRow key={scope.id} scope={scope} busy={jobs.data.some(isActive)} />
          ))}
        </ul>
      </section>
      {scans.length > 0 && (
        <section aria-labelledby="scans">
          <h3 id="scans" className="heading">
            Scans
          </h3>
          <ul>
            {scans.map((job) => (
              <JobRow key={job.id} job={job} title={String(job.settings.cidr)} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
