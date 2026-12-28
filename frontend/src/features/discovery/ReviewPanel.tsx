import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { request } from "../../api/client";
import { useObservations } from "../../api/queries";
import type { Host, Network, Provenance, RecordType, Tunnel } from "../../api/types";
import { Empty, ErrorNote, Loading } from "../../components/common";
import { LastSeen, TrustMark } from "../../components/trust";
import { refKey, type EntityRef } from "../../graph/model";
import { hostName, networkName, tunnelEnds, tunnelKind } from "../../graph/names";
import { useWorkspace, useWorkspacePath } from "../../state/workspace";
import { ConflictNote, openConflicts, useReview, type ReviewItem } from "../evidence/Evidence";

interface Row {
  ref: EntityRef;
  name: string;
  detail: string;
  record: Provenance;
  /** What is decided together: a host with its own interfaces and routes. */
  items: ReviewItem[];
}

function useWaiting(): [string, Row[]][] {
  const { hosts, networks, tunnels, interfaces, routes, hostById, networkById } = useWorkspace();
  const waiting = <T extends Provenance>(items: T[]) => items.filter((item) => item.review_status === "discovered");
  const count = (n: number, noun: string) => `${n} ${n === 1 ? noun : `${noun}s`}`;
  const row = (type: RecordType, id: string, rest: Omit<Row, "ref" | "items">, extra: ReviewItem[] = []): Row => ({
    ref: { type, id },
    items: [{ type, id }, ...extra],
    ...rest,
  });
  const waitingInterfaces = waiting(interfaces);
  const waitingRoutes = waiting(routes);
  const groups: [string, Row[]][] = [
    [
      "Hosts",
      waiting(hosts).map((host) => {
        const own = waitingInterfaces.filter((item) => item.host_id === host.id);
        const table = waitingRoutes.filter((item) => item.host_id === host.id);
        const all = interfaces.filter((i) => i.host_id === host.id);
        // A host known only by its address would otherwise read as that address twice.
        const addresses = all.map((i) => i.ip_address).filter((address) => address !== hostName(host));
        const on = [...new Set(all.flatMap((i) => networkById.get(i.network_id ?? "") ?? []))].map(networkName);
        return row(
          "host",
          host.id,
          {
            name: hostName(host),
            detail: [all.length ? addresses.join(", ") : "no address", on.length > 0 && `on ${on.join(", ")}`, table.length > 0 && count(table.length, "route")].filter(Boolean).join(", "),
            record: host,
          },
          [...own.map((i) => ({ type: "interface" as const, id: i.id })), ...table.map((r) => ({ type: "route" as const, id: r.id }))],
        );
      }),
    ],
    [
      "Networks",
      waiting(networks).map((network) =>
        row("network", network.id, {
          name: networkName(network),
          detail: count(interfaces.filter((i) => i.network_id === network.id).length, "address").replace("addresss", "addresses"),
          record: network,
        }),
      ),
    ],
    [
      "Tunnels",
      waiting(tunnels).map((tunnel) =>
        row("tunnel", tunnel.id, { name: tunnelEnds(tunnel, hostById), detail: `${tunnelKind(tunnel)}, ${tunnel.state}`, record: tunnel }),
      ),
    ],
    [
      // Those on hosts already accepted; the rest are decided with their host.
      "New addresses and routes on accepted hosts",
      [
        ...waitingInterfaces
          .filter((i) => hostById.get(i.host_id)?.review_status === "confirmed")
          .map((i) => row("interface", i.id, { name: i.ip_address, detail: hostName(hostById.get(i.host_id)), record: i })),
        ...waitingRoutes
          .filter((r) => hostById.get(r.host_id)?.review_status === "confirmed")
          .map((r) => row("route", r.id, { name: r.destination, detail: `route on ${hostName(hostById.get(r.host_id))}`, record: r })),
      ],
    ],
  ];
  // Numeric, so .2 comes before .10.
  return groups.map(([title, rows]) => [title, rows.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))]);
}

function Differences() {
  const { operation, hostById, networkById, tunnelById } = useWorkspace();
  const observations = useObservations(operation.id);
  if (observations.error) return <ErrorNote error={observations.error} />;
  const open = observations.data?.filter((item) => openConflicts(item).length > 0) ?? [];
  if (open.length === 0) return null;
  const name = (type: RecordType, id: string) => {
    if (type === "host") return hostName(hostById.get(id));
    const network = networkById.get(id);
    if (network) return networkName(network);
    const tunnel = tunnelById.get(id);
    return tunnel ? tunnelEnds(tunnel, hostById) : type;
  };
  return (
    <section aria-labelledby="differences" className="space-y-4">
      <h3 id="differences" className="heading">
        Sources that disagree with the record
      </h3>
      <ul className="space-y-5">
        {open.map((item) => (
          <li key={item.id} className="space-y-2">
            <p className="font-medium">{name(item.entity_type, item.entity_id)}</p>
            {openConflicts(item).map(([field, conflict]) => (
              <ConflictNote key={field} observation={item} field={field} conflict={conflict} />
            ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Kept so they are not discovered afresh, and can be brought back. */
function Rejected() {
  const { operation, hostById } = useWorkspace();
  const [shown, setShown] = useState(false);
  const review = useReview();
  const rejected = useQuery({
    queryKey: ["op", operation.id, "rejected"],
    enabled: shown,
    queryFn: async ({ signal }) => {
      const params = { operation_id: operation.id, include_rejected: "true" };
      const only = async <T extends Provenance>(path: string) =>
        (await request<T[]>(path, { params, signal })).filter((item) => item.review_status === "rejected");
      const [hosts, networks, tunnels] = await Promise.all([only<Host>("/hosts"), only<Network>("/networks"), only<Tunnel>("/tunnels")]);
      const names = new Map([...hostById, ...hosts.map((h) => [h.id, h] as const)]);
      return [
        ...hosts.map((h) => ({ type: "host" as const, id: h.id, name: hostName(h) })),
        ...networks.map((n) => ({ type: "network" as const, id: n.id, name: networkName(n) })),
        ...tunnels.map((t) => ({ type: "tunnel" as const, id: t.id, name: tunnelEnds(t, names) })),
      ];
    },
  });
  return (
    <section className="border-t border-blood/60 pt-5">
      <button type="button" className="link" aria-expanded={shown} onClick={() => setShown(!shown)}>
        {shown ? "Hide rejected records" : "Show rejected records"}
      </button>
      {shown && rejected.isPending && <Loading what="rejected records" />}
      {rejected.error && <ErrorNote error={rejected.error} />}
      {review.error && <ErrorNote error={review.error} />}
      {shown && rejected.data?.length === 0 && <p className="muted mt-3">Nothing has been rejected.</p>}
      {shown && (
        <ul className="mt-3">
          {rejected.data?.map((item) => (
            <li key={item.id} className="flex items-center justify-between gap-4 border-b border-blood/50 py-1.5">
              <span>
                {item.name} <span className="muted">{item.type}</span>
              </span>
              <button type="button" className="btn btn-quiet" disabled={review.isPending} onClick={() => review.decide("accept", [{ type: item.type, id: item.id }])}>
                Restore and accept
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function ReviewPanel() {
  const groups = useWaiting();
  const path = useWorkspacePath();
  const review = useReview();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const rows = groups.flatMap(([, items]) => items);
  // A chosen row disappears once decided, here or elsewhere.
  const selected = rows.filter((row) => chosen.has(refKey(row.ref)));
  const toggle = (keys: string[], on: boolean) =>
    setChosen((current) => new Set(on ? [...current, ...keys] : [...current].filter((key) => !keys.includes(key))));

  return (
    <div className="space-y-10">
      {rows.length === 0 ? (
        <Empty title="Nothing is waiting for review">
          <p>Records that a scan, a machine’s interfaces or a tunnel tool report appear here until you accept or reject them.</p>
        </Empty>
      ) : (
        <>
          <div className="sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b border-blood bg-void py-3">
            <label className="flex items-center gap-2.5">
              <input
                type="checkbox"
                className="size-4 accent-ember"
                checked={selected.length === rows.length}
                onChange={(e) => toggle(rows.map((row) => refKey(row.ref)), e.target.checked)}
              />
              {selected.length ? `${selected.length} of ${rows.length} chosen` : `Choose all ${rows.length}`}
            </label>
            <button type="button" className="btn btn-primary" disabled={!selected.length || review.isPending} onClick={() => review.decide("accept", selected.flatMap((row) => row.items))}>
              Accept
            </button>
            <button type="button" className="btn" disabled={!selected.length || review.isPending} onClick={() => review.decide("reject", selected.map((row) => row.items[0]))}>
              Reject
            </button>
            {review.error && <ErrorNote error={review.error} />}
          </div>
          {groups.map(
            ([title, items]) =>
              items.length > 0 && (
                <section key={title} aria-label={title}>
                  <h3 className="heading mb-1">
                    {title} <span className="muted font-normal">({items.length})</span>
                  </h3>
                  <ul>
                    {items.map((row) => {
                      const key = refKey(row.ref);
                      return (
                        <li key={key} className="flex items-start gap-3 border-b border-blood/50 py-2.5">
                          <input type="checkbox" aria-label={`Choose ${row.name}`} className="mt-1 size-4 shrink-0 accent-ember" checked={chosen.has(key)} onChange={(e) => toggle([key], e.target.checked)} />
                          <div className="min-w-0 flex-1">
                            <Link className="link" to={path("topology", { sel: key })}>
                              {row.name}
                            </Link>
                            <p className="muted break-words font-mono text-xs leading-5">{row.detail}</p>
                          </div>
                          <div className="hidden text-right text-xs leading-5 sm:block">
                            <p>{row.record.evidence_source}</p>
                            {row.record.is_stale ? <TrustMark record={row.record} /> : <LastSeen record={row.record} />}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ),
          )}
        </>
      )}
      <Differences />
      <Rejected />
    </div>
  );
}
