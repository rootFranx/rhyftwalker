import { useWrite } from "../../api/queries";
import type { Integration, IntegrationStatus } from "../../api/types";
import { Empty, ErrorNote, Fact, Facts, Time } from "../../components/common";
import { hostName } from "../../graph/names";
import { useRecorder } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";

const STATUS: Record<IntegrationStatus, { text: string; color: string; meaning: string }> = {
  pending: { text: "waiting for first check", color: "bg-ivory/50", meaning: "" },
  online: { text: "answering", color: "bg-ember", meaning: "" },
  failing: { text: "last check failed", color: "bg-gold", meaning: "Its tunnels keep their last state until three checks in a row fail." },
  offline: { text: "not answering", color: "bg-crimson", meaning: "Tunnels it had reported as up are now unknown. They may still be working." },
  disabled: { text: "switched off", color: "bg-ivory/50", meaning: "" },
};

export const TOOL_NAME = { ligolo: "Ligolo-ng", chisel: "Chisel" };

export function IntegrationMark({ status }: { status: IntegrationStatus }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span className={`size-2.5 ${STATUS[status].color}`} aria-hidden="true" />
      {STATUS[status].text}
    </span>
  );
}

function ToolRow({ item }: { item: Integration }) {
  const { operation, hostById } = useWorkspace();
  const open = useRecorder();
  const write = useWrite(operation.id);
  const path = `/integrations/${item.id}`;
  return (
    <li className="space-y-4 border-b border-blood/50 py-5">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div>
          <p className="text-base font-medium">{item.name}</p>
          <IntegrationMark status={item.status} />
        </div>
        <div className="flex flex-wrap gap-2">
          {item.enabled && (
            <button type="button" className="btn" disabled={write.isPending} onClick={() => write.mutate({ method: "POST", path: `${path}/check` })}>
              {write.isPending ? "Checking…" : "Check now"}
            </button>
          )}
          <button type="button" className="btn" onClick={() => open({ form: "integration-edit", id: item.id })}>
            Edit
          </button>
          <button type="button" className="btn" disabled={write.isPending} onClick={() => write.mutate({ method: "PATCH", path, body: { enabled: !item.enabled } })}>
            {item.enabled ? "Switch off" : "Switch on"}
          </button>
          <button type="button" className="btn btn-quiet" disabled={write.isPending} onClick={() => write.mutate({ method: "DELETE", path })}>
            Remove
          </button>
        </div>
      </div>
      {item.last_error && (
        <div className="space-y-1 border-l-2 border-crimson py-0.5 pl-3">
          <p>{item.last_error}</p>
          {STATUS[item.status].meaning && <p className="muted">{STATUS[item.status].meaning}</p>}
        </div>
      )}
      {item.warnings.map((warning) => (
        <p key={warning} className="border-l-2 border-gold py-0.5 pl-3">
          {warning}
        </p>
      ))}
      {write.error && <ErrorNote error={write.error} />}
      <Facts>
        <Fact name="Tool">
          {TOOL_NAME[item.kind]}
          {item.kind === "chisel" && item.tool_version && ` ${item.tool_version}`}
        </Fact>
        <Fact name="Address">
          <span className="font-mono">{String(item.config.url)}</span>
          {item.config.verify_tls === false && <span className="muted">, certificate not checked</span>}
        </Fact>
        <Fact name={item.kind === "ligolo" ? "Proxy on" : "Server on"}>{hostName(hostById.get(item.host_id))}</Fact>
        <Fact name="Last answer">{item.last_success_at ? <Time value={item.last_success_at} age /> : <span className="muted">never</span>}</Fact>
        <Fact name="Checked">
          {item.enabled ? `every ${item.interval_seconds} seconds` : "not while switched off"}
        </Fact>
      </Facts>
    </li>
  );
}

export function ToolsPanel() {
  const { integrations, hosts } = useWorkspace();
  const open = useRecorder();
  const connect = (
    <button type="button" className={`btn ${integrations.length ? "" : "btn-primary"}`} onClick={() => open(hosts.length ? { form: "integration" } : { form: "host" })}>
      {hosts.length ? "Connect a tool" : "Record a host"}
    </button>
  );
  if (integrations.length === 0) {
    return (
      <Empty title="No tunnel tool is connected">
        <p>
          Connect a running Ligolo-ng proxy or Chisel server, and its agents, tunnels and their states are recorded as
          it reports them. Tunnels you declare by hand keep working as before.
          {hosts.length === 0 && " First record the machine the tool runs on."}
        </p>
        {connect}
      </Empty>
    );
  }
  return (
    <section aria-labelledby="tools">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h3 id="tools" className="heading">
          Tunnel tools
        </h3>
        {connect}
      </div>
      <ul>
        {integrations.map((item) => (
          <ToolRow key={item.id} item={item} />
        ))}
      </ul>
    </section>
  );
}
