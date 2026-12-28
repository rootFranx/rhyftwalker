import { useWrite, isActive } from "../../api/queries";
import type { DiscoveryJob } from "../../api/types";
import { ErrorNote, Time } from "../../components/common";
import { useWorkspace } from "../../state/workspace";
import { outcome } from "./outcome";

const STATUS: Record<DiscoveryJob["status"], string> = {
  queued: "Starting",
  running: "Running",
  completed: "Finished",
  failed: "Failed",
  stopped: "Stopped",
};

export function JobRow({ job, title }: { job: DiscoveryJob; title: string }) {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const active = isActive(job);
  const share = job.total > 0 ? job.completed / job.total : 0;
  return (
    <li className="space-y-2 border-b border-blood/50 py-3.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <p className="flex flex-wrap gap-x-3">
          <span className={job.status === "failed" ? "text-crimson" : active ? "text-ember" : ""}>{STATUS[job.status]}</span>
          <span className="font-mono">{title}</span>
        </p>
        <Time value={job.started_at ?? job.created_at} age />
      </div>
      {active && (
        <div className="flex items-center gap-4">
          <div
            role="progressbar"
            aria-label={`Progress of ${title}`}
            aria-valuemin={0}
            aria-valuemax={job.total}
            aria-valuenow={job.completed}
            className="h-1.5 flex-1 bg-blood/50"
          >
            <div className="h-full bg-ember transition-[width]" style={{ width: `${share * 100}%` }} />
          </div>
          <span className="font-mono text-xs">
            {job.completed} of {job.total} addresses
          </span>
          <button type="button" className="btn" disabled={job.stop_requested || write.isPending} onClick={() => write.mutate({ method: "POST", path: `/discovery/jobs/${job.id}/stop` })}>
            {job.stop_requested ? "Stopping…" : "Stop"}
          </button>
        </div>
      )}
      {!active && job.status !== "failed" && (
        <p className="muted">
          {job.kind === "remote" && `${job.result.answered ?? 0} of ${job.completed} addresses answered. `}
          Records: {outcome(job.result)}.
        </p>
      )}
      {job.error && <p className="border-l-2 border-crimson py-0.5 pl-3">{job.error}</p>}
      {job.warnings.map((warning) => (
        <p key={warning} className="border-l-2 border-gold py-0.5 pl-3">
          {warning}
        </p>
      ))}
      {write.error && <ErrorNote error={write.error} />}
    </li>
  );
}
