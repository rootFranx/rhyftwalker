import { Link } from "react-router-dom";
import { useImpact } from "../../api/queries";
import type { Tunnel } from "../../api/types";
import { ErrorNote, Fact, Facts, StateMark, Time } from "../../components/common";
import type { EntityRef } from "../../graph/model";
import { hostName, networkName, shortId, tunnelEnds, tunnelKind } from "../../graph/names";
import { useRecorder } from "../../state/recorder";
import { useWorkspace, useWorkspacePath } from "../../state/workspace";

type Select = (ref: EntityRef) => void;

function EntityButton({ target, onSelect, children }: { target: EntityRef; onSelect: Select; children: React.ReactNode }) {
  return (
    <button type="button" className="link text-left" onClick={() => onSelect(target)}>
      {children}
    </button>
  );
}

function TunnelRow({ tunnel, onSelect }: { tunnel: Tunnel; onSelect: Select }) {
  const { hostById } = useWorkspace();
  return (
    <li className="space-y-0.5">
      <EntityButton target={{ type: "tunnel", id: tunnel.id }} onSelect={onSelect}>
        {tunnelEnds(tunnel, hostById)}
      </EntityButton>
      <div className="flex flex-wrap gap-x-3 text-xs">
        <StateMark state={tunnel.state} />
        <span className="muted font-mono">{tunnelKind(tunnel)}</span>
      </div>
    </li>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2.5 border-t border-blood/60 pt-4">
      <h3 className="font-medium">{title}</h3>
      {children}
    </section>
  );
}

export function TunnelFacts({ tunnel, onSelect }: { tunnel: Tunnel; onSelect?: Select }) {
  const { hostById } = useWorkspace();
  const end = (id: string | null) => {
    if (!id) return <span className="muted">none, listener only</span>;
    const name = hostName(hostById.get(id));
    return onSelect ? (
      <EntityButton target={{ type: "host", id }} onSelect={onSelect}>
        {name}
      </EntityButton>
    ) : (
      name
    );
  };
  return (
    <Facts>
      <Fact name="State">
        <StateMark state={tunnel.state} />
      </Fact>
      <Fact name="Reported">
        {tunnel.state_updated_at ? <Time value={tunnel.state_updated_at} age /> : <span className="muted">never</span>}
      </Fact>
      <Fact name="Verified">
        {tunnel.last_verified_at ? (
          <Time value={tunnel.last_verified_at} age />
        ) : (
          <span className="muted">never probed</span>
        )}
      </Fact>
      <Fact name="From">{end(tunnel.source_host_id)}</Fact>
      <Fact name="To">{end(tunnel.target_host_id)}</Fact>
      <Fact name="Kind">
        <span className="font-mono text-xs">{tunnelKind(tunnel)}</span>
      </Fact>
      <Fact name="Evidence">{tunnel.evidence_source}</Fact>
      <Fact name="Recorded">
        <Time value={tunnel.created_at} />
      </Fact>
      <Fact name="ID">
        <span className="break-all font-mono text-xs">{tunnel.id}</span>
      </Fact>
    </Facts>
  );
}

function TunnelInspector({ tunnel, onSelect }: { tunnel: Tunnel; onSelect: Select }) {
  const { operation, tunnels, tunnelById, hostById } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  const impact = useImpact(operation.id, tunnel.id);
  const ends = [tunnel.source_host_id, tunnel.target_host_id];
  const parallel = tunnels.filter(
    (other) =>
      other.id !== tunnel.id &&
      tunnel.target_host_id !== null &&
      ends.includes(other.source_host_id) &&
      ends.includes(other.target_host_id),
  );
  return (
    <>
      <header>
        <p className="muted text-xs">Tunnel</p>
        <h2 className="text-lg font-medium leading-snug">{tunnelEnds(tunnel, hostById)}</h2>
      </header>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-primary" onClick={() => open({ form: "tunnel-state", id: tunnel.id })}>
          Report state
        </button>
        <button type="button" className="btn" onClick={() => open({ form: "tunnel-edit", id: tunnel.id })}>
          Edit
        </button>
      </div>
      <TunnelFacts tunnel={tunnel} onSelect={onSelect} />
      {parallel.length > 0 && (
        <Section title={`Parallel tunnels (${parallel.length})`}>
          <ul className="space-y-3">
            {parallel.map((other) => (
              <TunnelRow key={other.id} tunnel={other} onSelect={onSelect} />
            ))}
          </ul>
        </Section>
      )}
      <Section title="If this tunnel fails">
        {impact.error && <ErrorNote error={impact.error} />}
        {impact.data?.impacted_tunnel_ids.length === 0 && (
          <p className="muted">No recorded tunnel depends on it.</p>
        )}
        <ul className="space-y-3">
          {impact.data?.impacted_tunnel_ids.map((id) => {
            const other = tunnelById.get(id);
            return other && <TunnelRow key={id} tunnel={other} onSelect={onSelect} />;
          })}
        </ul>
        <Link className="link mt-3 inline-block" to={path("dependencies", { sel: `tunnel:${tunnel.id}` })}>
          Open in Dependencies
        </Link>
      </Section>
    </>
  );
}

function HostInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { hostById, networkById, interfaces, tunnels } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  const host = hostById.get(id)!;
  const own = interfaces.filter((item) => item.host_id === id);
  const attached = tunnels.filter((t) => t.source_host_id === id || t.target_host_id === id);
  return (
    <>
      <header>
        <p className="muted text-xs">Host</p>
        <h2 className="break-words text-lg font-medium leading-snug">{hostName(host)}</h2>
      </header>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => open({ form: "host-edit", id })}>
          Edit
        </button>
        <Link className="btn" to={path("hosts", { sel: `host:${id}` })}>
          Full record
        </Link>
        <Link className="btn" to={path("routes", { from: id })}>
          Routes from here
        </Link>
      </div>
      <Facts>
        <Fact name="Role">{host.primary_role}</Fact>
        <Fact name="Evidence">{host.evidence_source}</Fact>
        <Fact name="Recorded">
          <Time value={host.created_at} />
        </Fact>
        <Fact name="Updated">
          <Time value={host.updated_at} />
        </Fact>
        <Fact name="ID">
          <span className="break-all font-mono text-xs">{host.id}</span>
        </Fact>
      </Facts>
      <Section title="Interfaces">
        {own.length === 0 && <p className="muted">None recorded.</p>}
        <ul className="space-y-2">
          {own.map((item) => {
            const network = item.network_id ? networkById.get(item.network_id) : undefined;
            return (
              <li key={item.id}>
                <span className="font-mono">{item.ip_address}</span>{" "}
                {network ? (
                  <EntityButton target={{ type: "network", id: network.id }} onSelect={onSelect}>
                    {networkName(network)}
                  </EntityButton>
                ) : (
                  <span className="muted">not on a network</span>
                )}
              </li>
            );
          })}
        </ul>
        <button type="button" className="btn" onClick={() => open({ form: "interface", hostId: id })}>
          Add interface
        </button>
      </Section>
      <Section title="Tunnels">
        {attached.length === 0 && <p className="muted">None recorded.</p>}
        <ul className="space-y-3">
          {attached.map((tunnel) => (
            <TunnelRow key={tunnel.id} tunnel={tunnel} onSelect={onSelect} />
          ))}
        </ul>
      </Section>
    </>
  );
}

function NetworkInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { networkById, networks, interfaces, hostById } = useWorkspace();
  const open = useRecorder();
  const network = networkById.get(id)!;
  const members = interfaces.filter((item) => item.network_id === id);
  const twins = networks.filter((other) => other.id !== id && other.cidr === network.cidr);
  return (
    <>
      <header>
        <p className="muted text-xs">Network</p>
        <h2 className="break-words text-lg font-medium leading-snug">{network.label ?? network.cidr}</h2>
        <p className="font-mono">{network.cidr}</p>
      </header>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => open({ form: "network-edit", id })}>
          Edit
        </button>
        <button type="button" className="btn" onClick={() => open({ form: "interface", networkId: id })}>
          Add interface
        </button>
      </div>
      <Facts>
        <Fact name="Scope">{network.is_target_scope ? "authorised target" : "not marked in scope"}</Fact>
        <Fact name="Recorded">
          <Time value={network.created_at} />
        </Fact>
        <Fact name="Updated">
          <Time value={network.updated_at} />
        </Fact>
        <Fact name="ID">
          <span className="break-all font-mono text-xs">{network.id}</span>
        </Fact>
      </Facts>
      {twins.length > 0 && (
        <Section title="Same range, different network">
          <ul className="space-y-1.5">
            {twins.map((twin) => (
              <li key={twin.id}>
                <EntityButton target={{ type: "network", id: twin.id }} onSelect={onSelect}>
                  {twin.label ?? shortId(twin.id)}
                </EntityButton>
              </li>
            ))}
          </ul>
        </Section>
      )}
      <Section title="Hosts on this network">
        {members.length === 0 && <p className="muted">None recorded.</p>}
        <ul className="space-y-1.5">
          {members.map((item) => (
            <li key={item.id}>
              <EntityButton target={{ type: "host", id: item.host_id }} onSelect={onSelect}>
                {hostName(hostById.get(item.host_id))}
              </EntityButton>{" "}
              <span className="font-mono">{item.ip_address}</span>
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}

function InterfaceInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { interfaces, hostById, networkById } = useWorkspace();
  const open = useRecorder();
  const item = interfaces.find((candidate) => candidate.id === id)!;
  const network = item.network_id ? networkById.get(item.network_id) : undefined;
  return (
    <>
      <header>
        <p className="muted text-xs">Interface</p>
        <h2 className="font-mono text-lg font-medium">{item.ip_address}</h2>
      </header>
      <div>
        <button type="button" className="btn" onClick={() => open({ form: "interface-edit", id })}>
          Edit
        </button>
      </div>
      <Facts>
        <Fact name="Name">{item.interface_name ?? <span className="muted">not recorded</span>}</Fact>
        <Fact name="Host">
          <EntityButton target={{ type: "host", id: item.host_id }} onSelect={onSelect}>
            {hostName(hostById.get(item.host_id))}
          </EntityButton>
        </Fact>
        <Fact name="Network">
          {network ? (
            <EntityButton target={{ type: "network", id: network.id }} onSelect={onSelect}>
              {networkName(network)}
            </EntityButton>
          ) : (
            <span className="muted">not on a network</span>
          )}
        </Fact>
        <Fact name="Recorded">
          <Time value={item.created_at} />
        </Fact>
        <Fact name="ID">
          <span className="break-all font-mono text-xs">{item.id}</span>
        </Fact>
      </Facts>
    </>
  );
}

export function Inspector({ selection, onSelect }: { selection: EntityRef; onSelect: Select }) {
  const { hostById, networkById, tunnelById, interfaces } = useWorkspace();
  const { type, id } = selection;
  const tunnel = type === "tunnel" ? tunnelById.get(id) : undefined;
  let body = <p className="muted">This record is not part of the current operation.</p>;
  if (tunnel) body = <TunnelInspector tunnel={tunnel} onSelect={onSelect} />;
  else if (type === "host" && hostById.has(id)) body = <HostInspector id={id} onSelect={onSelect} />;
  else if (type === "network" && networkById.has(id)) body = <NetworkInspector id={id} onSelect={onSelect} />;
  else if (type === "interface" && interfaces.some((item) => item.id === id))
    body = <InterfaceInspector id={id} onSelect={onSelect} />;
  return <div className="space-y-4">{body}</div>;
}
