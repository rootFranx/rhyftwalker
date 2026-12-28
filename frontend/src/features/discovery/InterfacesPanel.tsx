import { useId, useState } from "react";
import { download } from "../../api/client";
import { isActive, useJobs, useWrite } from "../../api/queries";
import { ErrorNote } from "../../components/common";
import { HostPicker } from "../../components/form";
import { useWorkspace } from "../../state/workspace";
import { JobRow } from "./jobs";

function BackendMachine({ busy }: { busy: boolean }) {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const [host, setHost] = useState<string | null>(null);
  return (
    <section aria-labelledby="backend-machine" className="space-y-4">
      <div className="max-w-xl">
        <h3 id="backend-machine" className="heading">
          The machine running the backend
        </h3>
        <p className="muted mt-1 leading-relaxed">
          Reads its interfaces and routing table from the operating system, and contacts nothing. Under Docker that
          machine is the backend’s container, not your workstation. To record a workstation or pivot, use the
          collector below.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <HostPicker label="Record on" value={host} placeholder="a new host" onChange={setHost} />
        <button
          type="button"
          className="btn"
          disabled={busy || write.isPending}
          onClick={() => write.mutate({ method: "POST", path: "/discovery/jobs", body: { kind: "local", operation_id: operation.id, host_id: host } })}
        >
          Read interfaces
        </button>
      </div>
      {write.error && <ErrorNote error={write.error} />}
    </section>
  );
}

function Import() {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const [host, setHost] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const [failed, setFailed] = useState<Error | null>(null);
  const id = useId();
  const submit = async () => {
    setUnreadable(false);
    let report: unknown;
    try {
      // PowerShell's > writes UTF-16, which starts with a byte order mark.
      const bytes = new Uint8Array(await file!.arrayBuffer());
      const encoding = bytes[0] === 0xff && bytes[1] === 0xfe ? "utf-16le" : "utf-8";
      report = JSON.parse(new TextDecoder(encoding).decode(bytes));
    } catch {
      setUnreadable(true);
      return;
    }
    write.mutate({ method: "POST", path: "/discovery/imports", body: { operation_id: operation.id, host_id: host, report } });
  };
  return (
    <section aria-labelledby="other-machine" className="space-y-4">
      <div className="max-w-xl">
        <h3 id="other-machine" className="heading">
          Any other machine
        </h3>
        <p className="muted mt-1 leading-relaxed">
          Run the collector on your workstation or a pivot, then import the file it writes. It needs Python 3.8 or
          later on Linux or Windows, and contacts nothing.
        </p>
      </div>
      <ol className="list-decimal space-y-4 pl-5">
        <li>
          <button type="button" className="link" onClick={() => void download("/discovery/collector", "collect_local.py").then(() => setFailed(null), setFailed)}>
            Download collect_local.py
          </button>
          {failed && <ErrorNote error={failed} />}
        </li>
        <li>
          Run <code className="bg-surface px-1.5 py-0.5 font-mono">python3 collect_local.py &gt; interfaces.json</code>
        </li>
        <li className="space-y-3">
          <label htmlFor={id}>Import the result</label>
          <div className="flex flex-wrap items-center gap-4">
            <input id={id} type="file" accept=".json,application/json" className="max-w-full text-ivory/80 file:mr-3 file:border file:border-solid file:border-blood file:bg-void file:px-3 file:py-1.5 file:text-ivory" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <HostPicker label="Record on" value={host} placeholder="match or new host" onChange={setHost} />
            <button type="button" className="btn btn-primary" disabled={!file || write.isPending} onClick={() => void submit()}>
              Import
            </button>
          </div>
        </li>
      </ol>
      {unreadable && <ErrorNote error={new Error("This file is not JSON. Choose the one the collector wrote.")} />}
      {write.error && <ErrorNote error={write.error} />}
    </section>
  );
}

export function InterfacesPanel() {
  const { operation } = useWorkspace();
  const jobs = useJobs(operation.id);
  const own = jobs.data?.filter((job) => job.kind !== "remote") ?? [];
  return (
    <div className="space-y-10">
      <BackendMachine busy={jobs.data?.some(isActive) ?? true} />
      <Import />
      {jobs.error && <ErrorNote error={jobs.error} />}
      {own.length > 0 && (
        <section aria-labelledby="collections">
          <h3 id="collections" className="heading">
            Collected
          </h3>
          <ul>
            {own.map((job) => (
              <JobRow key={job.id} job={job} title={job.kind === "local" ? "backend machine" : String(job.settings.hostname ?? "imported file")} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
