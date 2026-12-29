import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useImpact, useWrite } from "../../api/queries";
import type { Dependency } from "../../api/types";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Empty, ErrorNote, Loading, StateMark, Time } from "../../components/common";
import { assembleDependencies } from "../../graph/assemble";
import { impactEmphasis, toneOf } from "../../graph/emphasis";
import { tunnelEnds, tunnelKind, words } from "../../graph/names";
import type { CanvasHandle } from "../../render/canvas";
import GraphCanvas2D, { type CanvasEdge, type CanvasNode } from "../../render/GraphCanvas2D";
import { INFERNO, STATE_COLOR } from "../../render/palette";
import { Notes } from "../evidence/Notes";
import { useRecorder } from "../../state/recorder";
import { useSelection, useWorkspace, useWorkspacePath } from "../../state/workspace";

const COLUMN = 330;
const ROW = 90;
const LINE = { routing: "solid", process: "dashed", host_availability: "dotted" } as const;

function DependencyActions({ dependency, name }: { dependency: Dependency; name: string }) {
  const { operation } = useWorkspace();
  const open = useRecorder();
  const write = useWrite(operation.id);
  const [asking, setAsking] = useState(false);
  if (operation.status === "archived") return null;
  return (
    <div className="-ml-1.5 flex gap-1">
      <button type="button" className="btn btn-quiet" aria-label={`Correct dependency on ${name}`} onClick={() => open({ form: "dependency-edit", id: dependency.id })}>
        Correct
      </button>
      <button type="button" className="btn btn-quiet" aria-label={`Remove dependency on ${name}`} onClick={() => setAsking(true)}>
        Remove
      </button>
      {asking && (
        <ConfirmDialog
          title={`Remove the dependency on ${name}?`}
          action="Remove dependency"
          ready
          busy={write.isPending}
          error={write.error}
          onConfirm={() => write.mutate({ method: "DELETE", path: `/dependencies/${dependency.id}` })}
          onClose={() => setAsking(false)}
        >
          <p>Both tunnels stay. A failure of {name} will no longer count against this one.</p>
        </ConfirmDialog>
      )}
    </div>
  );
}

export default function DependenciesPage() {
  const { operation, tunnels, dependencies, tunnelById, hostById } = useWorkspace();
  const [selection, select] = useSelection();
  const open = useRecorder();
  const path = useWorkspacePath();
  const canvas = useRef<CanvasHandle>(null);

  const selected = selection?.type === "tunnel" ? tunnelById.get(selection.id) : undefined;
  const impact = useImpact(operation.id, selected?.id ?? null);
  const impactData = selected ? impact.data : undefined;
  const graph = useMemo(
    () => assembleDependencies(tunnels, dependencies, hostById),
    [tunnels, dependencies, hostById],
  );

  const view = useMemo(() => {
    const emphasis = impactData ? impactEmphasis(impactData) : null;
    const spreads = (id: string) => emphasis?.critical.has(id) || emphasis?.highlighted.has(id);
    const nodes = graph.nodes.map(
      (node): CanvasNode => ({
        id: node.id,
        ref: node.ref,
        label: node.label,
        tone: toneOf(node, selection, emphasis),
        color: STATE_COLOR[node.state],
        shape: "rectangle",
        size: { width: 230, height: 48 },
        boxed: true,
        position: { x: node.layer * COLUMN, y: node.order * ROW },
      }),
    );
    const edges = graph.links.map(
      (link): CanvasEdge => ({
        ...link,
        ref: null,
        label: words(link.type),
        tone: !emphasis ? "normal" : spreads(link.source) && spreads(link.target) ? "critical" : "dimmed",
        color: INFERNO.ivory,
        line: LINE[link.type],
        directed: true,
      }),
    );
    return { nodes, edges };
  }, [graph, selection, impactData]);

  if (dependencies.length === 0) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="No dependencies recorded">
          <p>
            {tunnels.length < 2
              ? "Dependencies link two tunnels, so record at least two first."
              : "When one tunnel runs through another, record it here. You can then see everything a failure would take down."}
          </p>
          <button type="button" className="btn btn-primary" onClick={() => open({ form: tunnels.length < 2 ? "tunnel" : "dependency" })}>
            {tunnels.length < 2 ? "Record a tunnel" : "Record a dependency"}
          </button>
        </Empty>
      </div>
    );
  }

  const direct = selected ? dependencies.filter((d) => d.dependent_tunnel_id === selected.id) : [];
  const impacted = impactData?.impacted_tunnel_ids ?? [];

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="relative min-h-[20rem] min-w-0 flex-1 overflow-hidden">
        <GraphCanvas2D ref={canvas} nodes={view.nodes} edges={view.edges} onSelect={select} label="Dependency diagram. The tunnel picker beside it selects the same objects." />
        <p className="pointer-events-none absolute left-5 right-40 top-4 bg-void/80">
          Failure spreads left to right, along the arrows.
        </p>
        <div className="absolute right-4 top-4 flex gap-1 bg-void">
          <button type="button" className="btn" aria-label="Zoom in" onClick={() => canvas.current?.zoomBy(1.3)}>+</button>
          <button type="button" className="btn" aria-label="Zoom out" onClick={() => canvas.current?.zoomBy(1 / 1.3)}>−</button>
          <button type="button" className="btn" onClick={() => canvas.current?.fit()}>Fit</button>
        </div>
        <ul className="pointer-events-none absolute bottom-3 left-5 flex flex-wrap gap-x-6 text-xs" aria-label="Dependency types">
          {Object.entries(LINE).map(([type, style]) => (
            <li key={type} className="flex items-center gap-2">
              <span className="w-7 border-t-2 border-ivory" style={{ borderTopStyle: style }} aria-hidden="true" />
              {words(type)}
            </li>
          ))}
        </ul>
      </div>
      <aside aria-label="Failure impact" className="panel space-y-5">
        <label className="block space-y-1.5">
          <span className="font-medium">What if this tunnel fails?</span>
          <select className="field" value={selected?.id ?? ""} onChange={(e) => select(e.target.value ? { type: "tunnel", id: e.target.value } : null)}>
            <option value="">Choose a tunnel</option>
            {tunnels.map((tunnel) => (
              <option key={tunnel.id} value={tunnel.id}>
                {tunnelEnds(tunnel, hostById)}, {tunnelKind(tunnel)}
              </option>
            ))}
          </select>
        </label>
        {selected && (
          <>
            <p className="flex flex-wrap items-baseline gap-x-3">
              <StateMark state={selected.state} />
              <span className="muted text-xs">
                {selected.state_updated_at ? <>reported <Time value={selected.state_updated_at} age /></> : "never reported"}
                {selected.last_verified_at ? <>, confirmed by its tool <Time value={selected.last_verified_at} age /></> : ", confirmed by no tool"}
              </span>
            </p>
            <section aria-live="polite">
              <h2 className="text-2xl font-medium tracking-tight">
                {impactData ? (impacted.length === 0 ? "Nothing else goes down" : `${impacted.length} more ${impacted.length === 1 ? "tunnel goes" : "tunnels go"} down`) : null}
              </h2>
              {impact.isPending && <Loading what="impact" />}
              {impact.error && <ErrorNote error={impact.error} />}
              <ul className="mt-3">
                {impacted.map((id) => {
                  const tunnel = tunnelById.get(id);
                  return (
                    tunnel && (
                      <li key={id} className="border-b border-blood/50 py-2">
                        <button type="button" className="link text-left" onClick={() => select({ type: "tunnel", id })}>
                          {tunnelEnds(tunnel, hostById)}
                        </button>
                        <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs">
                          <StateMark state={tunnel.state} />
                          <span className="muted font-mono">{tunnelKind(tunnel)}</span>
                        </div>
                      </li>
                    )
                  );
                })}
              </ul>
            </section>
            <section>
              <h3 className="mb-2 font-medium">It relies directly on</h3>
              {direct.length === 0 && <p className="muted">No recorded tunnel.</p>}
              <ul className="space-y-2">
                {direct.map((dependency) => {
                  const tunnel = tunnelById.get(dependency.depends_on_tunnel_id);
                  return (
                    tunnel && (
                      <li key={dependency.id}>
                        <button type="button" className="link text-left" onClick={() => select({ type: "tunnel", id: tunnel.id })}>
                          {tunnelEnds(tunnel, hostById)}
                        </button>{" "}
                        <span className="muted">for {words(dependency.dependency_type)}</span>
                        <DependencyActions dependency={dependency} name={tunnelEnds(tunnel, hostById)} />
                      </li>
                    )
                  );
                })}
              </ul>
            </section>
            <section>
              <h3 className="mb-2 font-medium">Notes on this tunnel</h3>
              <Notes key={selected.id} type="tunnel" id={selected.id} />
            </section>
            <Link className="link block w-fit" to={path("topology", { sel: `tunnel:${selected.id}`, impact: "1" })}>
              Show impact on topology
            </Link>
          </>
        )}
        <button type="button" className="btn" onClick={() => open({ form: "dependency", values: { dependent_tunnel_id: selected?.id } })}>
          Record a dependency
        </button>
        {graph.unlinkedTunnelIds.length > 0 && (
          <p className="muted">
            Not drawn: {graph.unlinkedTunnelIds.length}{" "}
            {graph.unlinkedTunnelIds.length === 1 ? "tunnel has" : "tunnels have"} no recorded dependency.
          </p>
        )}
      </aside>
    </div>
  );
}
