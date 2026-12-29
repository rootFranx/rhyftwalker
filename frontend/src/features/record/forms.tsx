import { useState } from "react";
import type { StateReportResult } from "../../api/types";
import { StateMark, Time } from "../../components/common";
import { Field, useHostOptions } from "../../components/form";
import { hostName, networkName, tunnelEnds, tunnelKind, words } from "../../graph/names";
import { useWorkspace } from "../../state/workspace";
import { RecordForm, text } from "./RecordForm";

interface FormProps {
  onSaved: () => void;
}

const ROLES = ["operator", "pivot", "target", "unknown"];
const TUNNEL_TYPES = ["socks", "port_forward", "reverse_tunnel", "other"];
const TECHNOLOGIES = ["ligolo", "chisel", "manual", "simulated"];
const STATES = ["connected", "reachable", "unknown", "disconnected"];

function Options({ values }: { values: string[] }) {
  return values.map((value) => (
    <option key={value} value={value}>
      {words(value)}
    </option>
  ));
}

function EvidenceField({ value = "manual" }: { value?: string }) {
  return (
    <Field label="Evidence source" hint="Where this came from: a tool, a file, or your own observation.">
      {(field) => (
        <input {...field} name="evidence_source" className="field" defaultValue={value} required maxLength={100} />
      )}
    </Field>
  );
}

export function HostForm({ id, onSaved }: FormProps & { id?: string }) {
  const { operation, hostById } = useWorkspace();
  const host = id ? hostById.get(id) : undefined;
  return (
    <RecordForm
      submitLabel={host ? "Save host" : "Record host"}
      onSaved={onSaved}
      request={(form) => {
        const body = {
          hostname: text(form, "hostname"),
          primary_role: text(form, "primary_role"),
          evidence_source: text(form, "evidence_source"),
        };
        return host
          ? { method: "PATCH", path: `/hosts/${host.id}`, body }
          : { method: "POST", path: "/hosts", body: { ...body, operation_id: operation.id } };
      }}
    >
      <Field label="Hostname" hint="Leave empty if you have not identified it yet.">
        {(field) => (
          <input {...field} name="hostname" className="field font-mono" defaultValue={host?.hostname ?? ""} maxLength={255} />
        )}
      </Field>
      <Field label="Role">
        {(field) => (
          <select {...field} name="primary_role" className="field" defaultValue={host?.primary_role ?? "unknown"}>
            <Options values={ROLES} />
          </select>
        )}
      </Field>
      <EvidenceField value={host?.evidence_source} />
    </RecordForm>
  );
}

export function NetworkForm({ id, onSaved }: FormProps & { id?: string }) {
  const { operation, networkById } = useWorkspace();
  const network = id ? networkById.get(id) : undefined;
  return (
    <RecordForm
      submitLabel={network ? "Save network" : "Record network"}
      onSaved={onSaved}
      request={(form) => {
        const body = { label: text(form, "label"), is_target_scope: form.has("is_target_scope") };
        return network
          ? { method: "PATCH", path: `/networks/${network.id}`, body }
          : {
              method: "POST",
              path: "/networks",
              body: { ...body, operation_id: operation.id, cidr: text(form, "cidr") },
            };
      }}
    >
      {network ? (
        <p>
          <span className="font-mono">{network.cidr}</span>{" "}
          <span className="muted">The range is fixed once recorded.</span>
        </p>
      ) : (
        <Field
          label="CIDR"
          hint="The same range can be recorded more than once. Each stays a separate network."
        >
          {(field) => (
            <input {...field} name="cidr" className="field font-mono" placeholder="10.10.20.0/24" required />
          )}
        </Field>
      )}
      <Field label="Label" hint="Tells apart identical ranges, such as “behind pivot-02”.">
        {(field) => (
          <input {...field} name="label" className="field" defaultValue={network?.label ?? ""} maxLength={255} />
        )}
      </Field>
      <label className="flex items-center gap-2.5">
        <input
          type="checkbox"
          name="is_target_scope"
          className="size-4 accent-ember"
          defaultChecked={network?.is_target_scope}
        />
        Inside the authorised target scope
      </label>
    </RecordForm>
  );
}

export function InterfaceForm({
  id,
  hostId,
  networkId,
  onSaved,
}: FormProps & { id?: string; hostId?: string; networkId?: string }) {
  const { interfaces, networks, hostById } = useWorkspace();
  const hostOptions = useHostOptions();
  const existing = interfaces.find((item) => item.id === id);
  return (
    <RecordForm
      submitLabel={existing ? "Save interface" : "Record interface"}
      onSaved={onSaved}
      request={(form) => {
        const body = {
          network_id: text(form, "network_id"),
          interface_name: text(form, "interface_name"),
        };
        return existing
          ? { method: "PATCH", path: `/network-interfaces/${existing.id}`, body }
          : {
              method: "POST",
              path: "/network-interfaces",
              body: { ...body, host_id: text(form, "host_id"), ip_address: text(form, "ip_address") },
            };
      }}
    >
      {existing ? (
        <p>
          <span className="font-mono">{existing.ip_address}</span>{" "}
          <span className="muted">on {hostName(hostById.get(existing.host_id))}</span>
        </p>
      ) : (
        <>
          <Field label="Host">
            {(field) => (
              <select {...field} name="host_id" className="field" defaultValue={hostId ?? ""} required>
                <option value="">Choose a host</option>
                {hostOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="IP address">
            {(field) => (
              <input {...field} name="ip_address" className="field font-mono" placeholder="10.10.20.5" required />
            )}
          </Field>
        </>
      )}
      <Field label="Network" hint="The address must fall inside the network you choose.">
        {(field) => (
          <select
            {...field}
            name="network_id"
            className="field"
            defaultValue={existing?.network_id ?? networkId ?? ""}
          >
            <option value="">Not placed on a network</option>
            {networks.map((network) => (
              <option key={network.id} value={network.id}>
                {networkName(network)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Interface name">
        {(field) => (
          <input
            {...field}
            name="interface_name"
            className="field font-mono"
            placeholder="eth0"
            defaultValue={existing?.interface_name ?? ""}
            maxLength={100}
          />
        )}
      </Field>
    </RecordForm>
  );
}

export function TunnelForm({ id, sourceId, onSaved }: FormProps & { id?: string; sourceId?: string }) {
  const { operation, tunnelById, hostById } = useWorkspace();
  const hostOptions = useHostOptions();
  const tunnel = id ? tunnelById.get(id) : undefined;
  const [type, setType] = useState<string>(tunnel?.tunnel_type ?? TUNNEL_TYPES[0]);
  const single = type === "port_forward" || type === "reverse_tunnel";
  return (
    <RecordForm
      submitLabel={tunnel ? "Save tunnel" : "Record tunnel"}
      onSaved={onSaved}
      request={(form) => {
        const port = text(form, "listener_port");
        const body = {
          target_host_id: text(form, "target_host_id"),
          listener_port: port === null ? null : Number(port),
          listener_protocol: text(form, "listener_protocol"),
          listener_address: text(form, "listener_address"),
          forwards_to: text(form, "forwards_to"),
          evidence_source: text(form, "evidence_source"),
        };
        return tunnel
          ? { method: "PATCH", path: `/tunnels/${tunnel.id}`, body }
          : {
              method: "POST",
              path: "/tunnels",
              body: {
                ...body,
                operation_id: operation.id,
                source_host_id: text(form, "source_host_id"),
                tunnel_type: text(form, "tunnel_type"),
                technology: text(form, "technology"),
              },
            };
      }}
    >
      {tunnel ? (
        <p>
          {tunnelEnds(tunnel, hostById)} <span className="muted font-mono text-xs">{tunnelKind(tunnel)}</span>
        </p>
      ) : (
        <>
          <Field label="Source host">
            {(field) => (
              <select {...field} name="source_host_id" className="field" defaultValue={sourceId ?? ""} required>
                <option value="">Choose a host</option>
                {hostOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Technology">
              {(field) => (
                <select {...field} name="technology" className="field" defaultValue="manual">
                  <Options values={TECHNOLOGIES} />
                </select>
              )}
            </Field>
            <Field label="Type">
              {(field) => (
                <select {...field} name="tunnel_type" className="field" value={type} onChange={(e) => setType(e.target.value)}>
                  <Options values={TUNNEL_TYPES} />
                </select>
              )}
            </Field>
          </div>
        </>
      )}
      <Field label="Target host" hint="A tunnel with no target is a listener. Routes cannot cross it.">
        {(field) => (
          <select {...field} name="target_host_id" className="field" defaultValue={tunnel?.target_host_id ?? ""}>
            <option value="">No target, listener only</option>
            {hostOptions
              .filter((option) => option.value !== tunnel?.source_host_id)
              .map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
          </select>
        )}
      </Field>
      <div className="grid grid-cols-2 gap-4">
        <Field label="Listener port">
          {(field) => (
            <input
              {...field}
              name="listener_port"
              type="number"
              min={1}
              max={65535}
              className="field font-mono"
              defaultValue={tunnel?.listener_port ?? ""}
            />
          )}
        </Field>
        <Field label="Protocol">
          {(field) => (
            <input
              {...field}
              name="listener_protocol"
              className="field font-mono"
              placeholder="tcp"
              maxLength={16}
              defaultValue={tunnel?.listener_protocol ?? ""}
            />
          )}
        </Field>
      </div>
      <Field label="Listener address" hint="127.0.0.1 accepts connections from the source host only, 0.0.0.0 from other machines too.">
        {(field) => (
          <input {...field} name="listener_address" className="field font-mono" placeholder="127.0.0.1" maxLength={255} defaultValue={tunnel?.listener_address ?? ""} />
        )}
      </Field>
      {single && (
        <Field label="Leads to" hint="Address and port as the target host sees them. A route can only use this one port.">
          {(field) => (
            <input {...field} name="forwards_to" className="field font-mono" placeholder="10.5.0.20:443" maxLength={255} defaultValue={tunnel?.forwards_to ?? ""} />
          )}
        </Field>
      )}
      <EvidenceField value={tunnel?.evidence_source} />
      {!tunnel && (
        <p className="muted text-xs leading-relaxed">
          A new tunnel starts as unknown. Report its state once you have observed it.
        </p>
      )}
    </RecordForm>
  );
}

export function TunnelStateForm({ id, onSaved }: FormProps & { id: string }) {
  const { tunnelById, hostById } = useWorkspace();
  const [rejected, setRejected] = useState<StateReportResult | null>(null);
  const tunnel = tunnelById.get(id);
  if (!tunnel) return <p>This tunnel is no longer recorded.</p>;

  return (
    <div className="space-y-5">
      <div className="space-y-1.5">
        <p>{tunnelEnds(tunnel, hostById)}</p>
        <p className="flex flex-wrap items-center gap-3">
          <StateMark state={tunnel.state} />
          {tunnel.state_updated_at ? <Time value={tunnel.state_updated_at} age /> : <span className="muted">never reported</span>}
        </p>
      </div>
      {rejected && (
        <div role="status" className="border-l-2 border-gold py-1 pl-3 leading-relaxed">
          Logged, but not applied. A more recent report already says this tunnel is {rejected.state}.
          Your report is kept in Events.
        </div>
      )}
      <RecordForm
        submitLabel="Report state"
        onSaved={(result) => {
          const report = result as StateReportResult;
          if (report.applied) onSaved();
          else setRejected(report);
        }}
        request={(form) => {
          const observed = text(form, "occurred_at");
          return {
            method: "PATCH",
            path: `/tunnels/${id}/state`,
            body: {
              state: text(form, "state"),
              source: "user",
              reporter: text(form, "reporter") ?? "manual",
              ...(observed && { occurred_at: new Date(observed).toISOString() }),
            },
          };
        }}
      >
        <fieldset className="space-y-2">
          <legend className="mb-1.5 font-medium">Observed state</legend>
          {STATES.map((state) => (
            <label key={state} className="flex items-center gap-2.5">
              <input type="radio" name="state" value={state} required className="size-4 accent-ember" />
              <StateMark state={state as StateReportResult["state"]} />
            </label>
          ))}
        </fieldset>
        <Field
          label="Observed at"
          hint="Your local time. Leave empty for now. Reports older than the current state are logged but not applied."
        >
          {(field) => <input {...field} name="occurred_at" type="datetime-local" step={1} className="field font-mono" />}
        </Field>
        <Field label="Reported by">
          {(field) => <input {...field} name="reporter" className="field" defaultValue="manual" maxLength={100} />}
        </Field>
      </RecordForm>
    </div>
  );
}

export function DependencyForm({ id, dependentId, onSaved }: FormProps & { id?: string; dependentId?: string }) {
  const { tunnels, hostById, dependencies } = useWorkspace();
  const existing = dependencies.find((item) => item.id === id);
  const options = tunnels.map((tunnel) => (
    <option key={tunnel.id} value={tunnel.id}>
      {tunnelEnds(tunnel, hostById)}, {tunnelKind(tunnel)} [{tunnel.id.slice(0, 8)}]
    </option>
  ));
  return (
    <RecordForm
      submitLabel={existing ? "Save changes" : "Record dependency"}
      onSaved={onSaved}
      request={(form) => ({
        method: existing ? "PATCH" : "POST",
        path: existing ? `/dependencies/${existing.id}` : "/dependencies",
        body: {
          dependent_tunnel_id: text(form, "dependent_tunnel_id"),
          depends_on_tunnel_id: text(form, "depends_on_tunnel_id"),
          dependency_type: text(form, "dependency_type"),
        },
      })}
    >
      <Field label="This tunnel">
        {(field) => (
          <select {...field} name="dependent_tunnel_id" className="field" defaultValue={existing?.dependent_tunnel_id ?? dependentId ?? ""} required>
            <option value="">Choose a tunnel</option>
            {options}
          </select>
        )}
      </Field>
      <Field label="Stops working if this one fails">
        {(field) => (
          <select {...field} name="depends_on_tunnel_id" className="field" defaultValue={existing?.depends_on_tunnel_id ?? ""} required>
            <option value="">Choose a tunnel</option>
            {options}
          </select>
        )}
      </Field>
      <Field label="Because of">
        {(field) => (
          <select {...field} name="dependency_type" className="field" defaultValue={existing?.dependency_type}>
            <option value="routing">Routing: its traffic travels through the other tunnel</option>
            <option value="process">Process: both run in the same process or session</option>
            <option value="host_availability">Host availability: both need the same host up</option>
          </select>
        )}
      </Field>
    </RecordForm>
  );
}
