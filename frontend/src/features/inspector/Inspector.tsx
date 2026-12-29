import { Link } from "react-router-dom";
import { useImpact } from "../../api/queries";
import type { Provenance, RecordType, Tunnel } from "../../api/types";
import { ErrorNote, Fact, Facts, StateMark, Time } from "../../components/common";
import { HowKnown, LastSeen, TrustMark } from "../../components/trust";
import { possibleDuplicates, sameRange } from "../../graph/duplicates";
import type { EntityRef } from "../../graph/model";
import { hostName, networkName, routeVia, shortId, tunnelEnds, tunnelKind } from "../../graph/names";
import { StandingMark, useStanding } from "../engagement/scope";
import { Disputes, EvidenceList, ReviewBar } from "../evidence/Evidence";
import { Notes } from "../evidence/Notes";
import { OpenPorts } from "../evidence/Ports";
import { RemoveButton } from "../record/RemoveRecord";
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

function Trust({ record }: { record: Provenance }) {
  return (
    <>
      <Fact name="Record">
        <TrustMark record={record} />
      </Fact>
      <Fact name="Known">
        <HowKnown record={record} />
      </Fact>
      {record.last_observed_at && (
        <Fact name="Last seen">
          <LastSeen record={record} />
        </Fact>
      )}
    </>
  );
}

function Evidence({ type, id }: { type: RecordType; id: string }) {
  return (
    <>
      <Section title="Notes">
        <Notes type={type} id={id} />
      </Section>
      <Section title="What sources report">
        <EvidenceList id={id} />
      </Section>
    </>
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
          <span className="muted">no tool has confirmed it</span>
        )}
      </Fact>
      <Fact name="From">{end(tunnel.source_host_id)}</Fact>
      <Fact name="To">{end(tunnel.target_host_id)}</Fact>
      <Fact name="Kind">
        <span className="font-mono text-xs">{tunnelKind(tunnel)}</span>
      </Fact>
      {tunnel.listener_address && (
        <Fact name="Listens at">
          <span className="font-mono text-xs">{tunnel.listener_address}</span>
        </Fact>
      )}
      {(tunnel.tunnel_type === "port_forward" || tunnel.tunnel_type === "reverse_tunnel") && (
        <Fact name="Leads to">
          {tunnel.forwards_to ? <span className="font-mono text-xs">{tunnel.forwards_to}</span> : <span className="muted">not recorded</span>}
        </Fact>
      )}
      <Trust record={tunnel} />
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
  const { operation, tunnels, tunnelById, hostById, routes } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  const impact = useImpact(operation.id, tunnel.id);
  const carried = routes.filter((route) => route.tunnel_id === tunnel.id);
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
      <ReviewBar item={{ type: "tunnel", id: tunnel.id }} record={tunnel} />
      <Disputes id={tunnel.id} />
      <div className="flex flex-wrap gap-2">
        <button type="button" className={`btn ${tunnel.review_status === "discovered" ? "" : "btn-primary"}`} onClick={() => open({ form: "tunnel-state", id: tunnel.id })}>
          Report state
        </button>
        <button type="button" className="btn" onClick={() => open({ form: "tunnel-edit", id: tunnel.id })}>
          Edit
        </button>
        <Link className="btn" to={path("tunnels", { sel: `tunnel:${tunnel.id}` })}>
          Full record
        </Link>
        <RemoveButton type="tunnel" id={tunnel.id} record={tunnel} />
      </div>
      <TunnelFacts tunnel={tunnel} onSelect={onSelect} />
      {carried.length > 0 && (
        <Section title="Networks routed through it">
          <ul className="space-y-1.5">
            {carried.map((route) => (
              <li key={route.id}>
                <EntityButton target={route.network_id ? { type: "network", id: route.network_id } : { type: "route", id: route.id }} onSelect={onSelect}>
                  <span className="font-mono">{route.destination}</span>
                </EntityButton>
              </li>
            ))}
          </ul>
        </Section>
      )}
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
      <Evidence type="tunnel" id={tunnel.id} />
    </>
  );
}

function HostInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { hosts, hostById, networkById, interfaces, tunnels, routes } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  const host = hostById.get(id)!;
  const standing = useStanding("hosts", id);
  const own = interfaces.filter((item) => item.host_id === id);
  const table = routes.filter((route) => route.host_id === id);
  const twins = possibleDuplicates(host, hosts, interfaces);
  const attached = tunnels.filter((t) => t.source_host_id === id || t.target_host_id === id);
  return (
    <>
      <header>
        <p className="muted text-xs">Host</p>
        <h2 className="break-words text-lg font-medium leading-snug">{hostName(host)}</h2>
        {!host.hostname && host.observed_name && <p className="muted">Hostname not identified</p>}
      </header>
      <ReviewBar item={{ type: "host", id }} record={host} />
      <Disputes id={id} />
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
        <RemoveButton type="host" id={id} record={host} />
      </div>
      <Facts>
        <Fact name="Role">
          {host.primary_role}
          {host.is_important && ", important"}
        </Fact>
        {standing && (
          <Fact name="Scope">
            <StandingMark standing={standing} />
          </Fact>
        )}
        <Trust record={host} />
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
      <Section title="Open ports">
        <OpenPorts hostId={id} />
      </Section>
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
        <button type="button" className="btn" onClick={() => open({ form: "interface", values: { host_id: id } })}>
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
      <Section title={`Routing table (${table.length})`}>
        {table.length === 0 ? (
          <p className="muted">None recorded.</p>
        ) : (
          <ul className="max-h-60 space-y-1.5 overflow-y-auto">
            {table.map((route) => (
              <li key={route.id}>
                <EntityButton target={{ type: "route", id: route.id }} onSelect={onSelect}>
                  <span className="font-mono text-xs">{routeVia(route)}</span>
                </EntityButton>
              </li>
            ))}
          </ul>
        )}
        <button type="button" className="btn" onClick={() => open({ form: "route", values: { host_id: id } })}>
          Add route
        </button>
      </Section>
      {twins.length > 0 && (
        <Section title="Possibly the same host">
          <p className="muted">These share an address or hostname. That is normal behind different pivots.</p>
          <ul className="space-y-1.5">
            {twins.map((twin) => (
              <li key={twin.id}>
                <EntityButton target={{ type: "host", id: twin.id }} onSelect={onSelect}>
                  {hostName(twin)}
                </EntityButton>
              </li>
            ))}
          </ul>
          <button type="button" className="btn" onClick={() => open({ form: "host-merge", id })}>
            Merge…
          </button>
        </Section>
      )}
      <Evidence type="host" id={id} />
    </>
  );
}

function NetworkInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { networkById, networks, interfaces, hostById, routes } = useWorkspace();
  const open = useRecorder();
  const network = networkById.get(id)!;
  const standing = useStanding("networks", id);
  const members = interfaces.filter((item) => item.network_id === id);
  const twins = sameRange(network, networks);
  const ways = routes.filter((route) => route.network_id === id && !members.some((m) => m.host_id === route.host_id));
  return (
    <>
      <header>
        <p className="muted text-xs">Network</p>
        <h2 className="break-words text-lg font-medium leading-snug">{network.label ?? network.cidr}</h2>
        <p className="font-mono">{network.cidr}</p>
      </header>
      <ReviewBar item={{ type: "network", id }} record={network} />
      <Disputes id={id} />
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => open({ form: "network-edit", id })}>
          Edit
        </button>
        <button type="button" className="btn" onClick={() => open({ form: "interface", values: { network_id: id } })}>
          Add interface
        </button>
        <RemoveButton type="network" id={id} record={network} />
      </div>
      <Facts>
        <Trust record={network} />
        <Fact name="Scope">
          {network.is_target_scope ? "authorised target" : "not marked in scope"} <StandingMark standing={standing} />
        </Fact>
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
          <button type="button" className="btn" onClick={() => open({ form: "network-merge", id })}>
            Merge…
          </button>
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
      {ways.length > 0 && (
        <Section title="Hosts with a route to it">
          <ul className="space-y-1.5">
            {ways.map((route) => (
              <li key={route.id}>
                <EntityButton target={{ type: "route", id: route.id }} onSelect={onSelect}>
                  {hostName(hostById.get(route.host_id))}
                </EntityButton>{" "}
                <span className="muted">{route.gateway ? `via ${route.gateway}` : route.interface_name}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
      <Evidence type="network" id={id} />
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
      <ReviewBar item={{ type: "interface", id }} record={item} />
      <Disputes id={id} />
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => open({ form: "interface-edit", id })}>
          Edit
        </button>
        <RemoveButton type="interface" id={id} record={item} />
      </div>
      <Facts>
        <Trust record={item} />
        <Fact name="Name">{item.interface_name ?? <span className="muted">not recorded</span>}</Fact>
        <Fact name="MAC">{item.mac_address ? <span className="font-mono">{item.mac_address}</span> : <span className="muted">not recorded</span>}</Fact>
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
      <Evidence type="interface" id={id} />
    </>
  );
}

function RouteInspector({ id, onSelect }: { id: string; onSelect: Select }) {
  const { routes, hostById, networkById, tunnelById } = useWorkspace();
  const open = useRecorder();
  const route = routes.find((candidate) => candidate.id === id)!;
  const network = route.network_id ? networkById.get(route.network_id) : undefined;
  const tunnel = route.tunnel_id ? tunnelById.get(route.tunnel_id) : undefined;
  return (
    <>
      <header>
        <p className="muted text-xs">Routing table entry</p>
        <h2 className="font-mono text-lg font-medium">{route.destination}</h2>
      </header>
      <p className="muted">
        The host is configured to send traffic for this range here. That does not show that anything answers.
      </p>
      <ReviewBar item={{ type: "route", id }} record={route} />
      <Disputes id={id} />
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => open({ form: "route-edit", id })}>
          Edit
        </button>
        <RemoveButton type="route" id={id} record={route} />
      </div>
      <Facts>
        <Trust record={route} />
        <Fact name="On host">
          <EntityButton target={{ type: "host", id: route.host_id }} onSelect={onSelect}>
            {hostName(hostById.get(route.host_id))}
          </EntityButton>
        </Fact>
        <Fact name="Gateway">{route.gateway ? <span className="font-mono">{route.gateway}</span> : <span className="muted">{route.tunnel_id ? "none, goes into a tunnel" : "directly attached"}</span>}</Fact>
        {route.protocol && <Fact name="Lets through">{route.protocol.toUpperCase()} only</Fact>}
        <Fact name="Interface">{route.interface_name ?? <span className="muted">not recorded</span>}</Fact>
        <Fact name="Metric">{route.metric ?? <span className="muted">not recorded</span>}</Fact>
        <Fact name="Network">
          {network ? (
            <EntityButton target={{ type: "network", id: network.id }} onSelect={onSelect}>
              {networkName(network)}
            </EntityButton>
          ) : (
            <span className="muted">not linked to a recorded network</span>
          )}
        </Fact>
        {tunnel && (
          <Fact name="Through">
            <EntityButton target={{ type: "tunnel", id: tunnel.id }} onSelect={onSelect}>
              {tunnelEnds(tunnel, hostById)}
            </EntityButton>
          </Fact>
        )}
        <Fact name="ID">
          <span className="break-all font-mono text-xs">{route.id}</span>
        </Fact>
      </Facts>
      <Evidence type="route" id={id} />
    </>
  );
}

export function Inspector({ selection, onSelect }: { selection: EntityRef; onSelect: Select }) {
  const { hostById, networkById, tunnelById, interfaces, routes } = useWorkspace();
  const { type, id } = selection;
  const tunnel = type === "tunnel" ? tunnelById.get(id) : undefined;
  let body = <p className="muted">This record is not part of the current operation.</p>;
  if (tunnel) body = <TunnelInspector tunnel={tunnel} onSelect={onSelect} />;
  else if (type === "host" && hostById.has(id)) body = <HostInspector id={id} onSelect={onSelect} />;
  else if (type === "network" && networkById.has(id)) body = <NetworkInspector id={id} onSelect={onSelect} />;
  else if (type === "interface" && interfaces.some((item) => item.id === id))
    body = <InterfaceInspector id={id} onSelect={onSelect} />;
  else if (type === "route" && routes.some((item) => item.id === id)) body = <RouteInspector id={id} onSelect={onSelect} />;
  return <div className="space-y-4">{body}</div>;
}
