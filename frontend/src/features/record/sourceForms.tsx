import { useState } from "react";
import { useIntegrationFiles, useScopes } from "../../api/queries";
import type { Integration } from "../../api/types";
import { Loading } from "../../components/common";
import { Field, useHostOptions } from "../../components/form";
import { possibleDuplicates, sameRange } from "../../graph/duplicates";
import { hostName, networkName, shortId } from "../../graph/names";
import type { FormValues } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";
import { ScanAllowed } from "../engagement/scope";
import { RecordForm, text } from "./RecordForm";

interface FormProps {
  onSaved: () => void;
}

const lines = (form: FormData, name: string) =>
  String(form.get(name) ?? "").split(/[\s,]+/).filter(Boolean);

export function HostMergeForm({ id, onSaved }: FormProps & { id: string }) {
  const { hosts, hostById, interfaces } = useWorkspace();
  const options = useHostOptions();
  const host = hostById.get(id);
  if (!host) return <p>This host is no longer recorded.</p>;
  const likely = new Set(possibleDuplicates(host, hosts, interfaces).map((item) => item.id));
  const rest = options.filter((option) => option.value !== id);
  const group = (title: string, items: typeof rest) =>
    items.length > 0 && (
      <optgroup label={title}>
        {items.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </optgroup>
    );
  return (
    <RecordForm
      submitLabel={`Merge into ${hostName(host)}`}
      onSaved={onSaved}
      request={(form) => ({ method: "POST", path: `/hosts/${id}/merge`, body: { duplicate_id: text(form, "duplicate_id") } })}
    >
      <p className="leading-relaxed">
        {hostName(host)} is kept. The other record’s interfaces, routes, tunnels and evidence move to it, and the
        other record is removed. This cannot be undone.
      </p>
      <Field label="The same machine as">
        {(field) => (
          <select {...field} name="duplicate_id" className="field" required defaultValue="">
            <option value="">Choose a host</option>
            {group("Shares an address or hostname", rest.filter((option) => likely.has(option.value)))}
            {group("Other hosts", rest.filter((option) => !likely.has(option.value)))}
          </select>
        )}
      </Field>
    </RecordForm>
  );
}

export function NetworkMergeForm({ id, values = {}, onSaved }: FormProps & { id: string; values?: FormValues }) {
  const { networks, networkById } = useWorkspace();
  const network = networkById.get(id);
  if (!network) return <p>This network is no longer recorded.</p>;
  return (
    <RecordForm
      submitLabel="Merge networks"
      onSaved={onSaved}
      request={(form) => ({ method: "POST", path: `/networks/${id}/merge`, body: { duplicate_id: text(form, "duplicate_id") } })}
    >
      <p className="leading-relaxed">
        Merge only if both records are one and the same network. The same range behind two pivots is usually two
        networks. {networkName(network)} is kept and the other record is removed. This cannot be undone.
      </p>
      <Field label="The same network as">
        {(field) => (
          <select {...field} name="duplicate_id" className="field" required defaultValue={values.duplicate_id ?? ""}>
            <option value="">Choose a network</option>
            {sameRange(network, networks).map((item) => (
              <option key={item.id} value={item.id}>
                {item.label ?? "no label"}, {item.evidence_source} [{shortId(item.id)}]
              </option>
            ))}
          </select>
        )}
      </Field>
    </RecordForm>
  );
}

function Exclusions({ value = [], onChange }: { value?: string[]; onChange?: (exclusions: string[]) => void }) {
  return (
    <Field label="Never contact" hint="Addresses or ranges inside it to leave alone, one per line.">
      {(field) => (
        <textarea {...field} name="exclusions" rows={3} className="field font-mono" defaultValue={value.join("\n")} placeholder="10.10.20.1" onBlur={(e) => onChange?.(e.target.value.split(/[\s,]+/).filter(Boolean))} />
      )}
    </Field>
  );
}

export function ScopeForm({ values = {}, onSaved }: FormProps & { values?: FormValues }) {
  const { operation, networks, networkById } = useWorkspace();
  const [network, setNetwork] = useState(String(values.network_id ?? ""));
  const chosen = networkById.get(network);
  const [cidr, setCidr] = useState(chosen?.cidr ?? "");
  const [exclusions, setExclusions] = useState<string[]>([]);
  return (
    <RecordForm
      submitLabel="Authorise range"
      onSaved={onSaved}
      request={(form) => ({
        method: "POST",
        path: "/discovery/scopes",
        body: {
          operation_id: operation.id,
          cidr: text(form, "cidr"),
          exclusions: lines(form, "exclusions"),
          network_id: network || null,
          label: text(form, "label"),
          authorised: form.has("authorised"),
        },
      })}
    >
      <Field label="Network" hint="Hosts found are recorded on this network. Where a range exists behind several pivots, this says which one you mean.">
        {(field) => (
          <select {...field} className="field" value={network}
            onChange={(e) => {
              setNetwork(e.target.value);
              setCidr(networkById.get(e.target.value)?.cidr ?? "");
            }}
          >
            <option value="">A new network</option>
            {networks.map((item) => (
              <option key={item.id} value={item.id}>
                {networkName(item)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Range" hint="At most 4,096 addresses, a /20.">
        {(field) => (
          <input {...field} key={network} name="cidr" className="field font-mono" placeholder="10.10.20.0/24" defaultValue={chosen?.cidr} onBlur={(e) => setCidr(e.target.value.trim())} required />
        )}
      </Field>
      {!chosen && (
        <Field label="Label">
          {(field) => <input {...field} name="label" className="field" maxLength={255} placeholder="behind pivot-02" />}
        </Field>
      )}
      <Exclusions onChange={setExclusions} />
      <label className="flex items-start gap-2.5">
        <input type="checkbox" name="authorised" required className="mt-0.5 size-4 shrink-0 accent-ember" />
        I am authorised to connect to every address in this range for this assessment.
      </label>
      <p className="muted text-xs leading-relaxed">Nothing is contacted until you start a scan.</p>
      {/* After the box, so that not even a long answer can push it away under the mouse. */}
      <ScanAllowed cidr={cidr} exclusions={exclusions} />
    </RecordForm>
  );
}

export function ScopeEditForm({ id, onSaved }: FormProps & { id: string }) {
  const { operation } = useWorkspace();
  const scope = useScopes(operation.id).data?.find((item) => item.id === id);
  if (!scope) return <p>This range is no longer authorised.</p>;
  return (
    <RecordForm
      submitLabel="Save range"
      onSaved={onSaved}
      request={(form) => ({ method: "PATCH", path: `/discovery/scopes/${id}`, body: { exclusions: lines(form, "exclusions") } })}
    >
      <p>
        <span className="font-mono">{scope.cidr}</span>{" "}
        <span className="muted">The range itself is fixed. Authorise another one to cover more.</span>
      </p>
      <Exclusions value={scope.exclusions} />
    </RecordForm>
  );
}

const TOOLS = { ligolo: "Ligolo-ng", chisel: "Chisel" } as const;

export function IntegrationForm({ id, onSaved }: FormProps & { id?: string }) {
  const { operation, integrations } = useWorkspace();
  const existing = integrations.find((item) => item.id === id);
  const [kind, setKind] = useState<Integration["kind"]>(existing?.kind ?? "ligolo");
  const hostOptions = useHostOptions();
  const files = useIntegrationFiles();
  const config = existing?.config;
  if (files.isPending) return <Loading what="files" />;

  const file = (name: string, label: string, hint: string) => {
    const current = String(config?.[name] ?? "");
    const choices = [...new Set([...(current ? [current] : []), ...(files.data ?? [])])];
    return (
      <Field label={label} hint={hint}>
        {(field) => (
          <select {...field} name={name} className="field font-mono" defaultValue={current} required>
            <option value="">{choices.length ? "Choose a file" : "The integrations folder is empty"}</option>
            {choices.map((choice) => (
              <option key={choice}>{choice}</option>
            ))}
          </select>
        )}
      </Field>
    );
  };

  return (
    <RecordForm
      submitLabel={existing ? "Save connection" : "Connect"}
      onSaved={onSaved}
      request={(form) => {
        const body = {
          name: text(form, "name"),
          host_id: text(form, "host_id"),
          interval_seconds: Number(form.get("interval_seconds")),
          config: {
            url: text(form, "url"),
            verify_tls: form.has("verify_tls"),
            ...(kind === "ligolo"
              ? { username: text(form, "username"), password_file: text(form, "password_file") }
              : { log_file: text(form, "log_file") }),
          },
        };
        return existing
          ? { method: "PATCH", path: `/integrations/${existing.id}`, body }
          : { method: "POST", path: "/integrations", body: { ...body, kind, operation_id: operation.id } };
      }}
    >
      {!existing && (
        <Field label="Tool">
          {(field) => (
            <select {...field} className="field" value={kind} onChange={(e) => setKind(e.target.value as Integration["kind"])}>
              {Object.entries(TOOLS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      <p className="muted leading-relaxed">
        {kind === "ligolo"
          ? "Reads the proxy’s own API: agents, interfaces, routes, listeners and tunnel state. Needs version 0.8 or later with its web API switched on."
          : "Chisel has no management API, so this reads the server’s health check and its log. Needs version 1.12 or later."}{" "}
        It never controls the tool.
      </p>
      <Field label="Name">
        {(field) => <input {...field} key={kind} name="name" className="field" required maxLength={100} defaultValue={existing?.name ?? TOOLS[kind]} />}
      </Field>
      <Field label="Address" hint="As the backend reaches it. From Docker, your own machine is host.docker.internal.">
        {(field) => (
          <input {...field} name="url" className="field font-mono" required placeholder="http://host.docker.internal:8080" defaultValue={String(config?.url ?? "")} />
        )}
      </Field>
      <Field label={kind === "ligolo" ? "Proxy runs on" : "Server runs on"} hint="The recorded host the tunnels start from.">
        {(field) => (
          <select {...field} name="host_id" className="field" required defaultValue={existing?.host_id ?? ""}>
            <option value="">Choose a host</option>
            {hostOptions.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        )}
      </Field>
      {kind === "ligolo" ? (
        <>
          <Field label="User name">
            {(field) => <input {...field} name="username" className="field" required autoComplete="off" defaultValue={String(config?.username ?? "ligolo")} />}
          </Field>
          {file("password_file", "Password file", "A file in the integrations folder holding only the password. The password itself is never stored or shown here.")}
        </>
      ) : (
        file("log_file", "Server log", "The file the Chisel server writes to, in the integrations folder.")
      )}
      <Field label="Check every (seconds)">
        {(field) => (
          <input {...field} name="interval_seconds" type="number" min={5} max={3600} className="field font-mono" defaultValue={existing?.interval_seconds ?? 15} required />
        )}
      </Field>
      <label className="flex items-start gap-2.5">
        <input type="checkbox" name="verify_tls" className="mt-0.5 size-4 shrink-0 accent-ember" defaultChecked={config?.verify_tls !== false} />
        Check the certificate when the address uses https. Turn off only for your own self-signed one.
      </label>
    </RecordForm>
  );
}
