import { Component, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useTrace, useWeakPoints } from "../../api/analysis";
import { useAttention, useImpact } from "../../api/queries";
import type { TunnelState } from "../../api/types";
import { Empty, ErrorNote, Loading, StateMark } from "../../components/common";
import { HostPicker } from "../../components/form";
import { impactEmphasis, mergeEmphasis, neighbourhood, routeEmphasis, routeLegs, spofEmphasis, stepElements } from "../../graph/emphasis";
import { filterGraph, parseHidden, toggleHidden } from "../../graph/filter";
import { foldAtFirst, foldEmphasis, foldGraph, homesOf } from "../../graph/groups";
import { layoutGraph } from "../../graph/layout";
import { refKey, type EntityRef } from "../../graph/model";
import { webglAvailable, type CanvasHandle } from "../../render/canvas";
import GraphCanvas2D from "../../render/GraphCanvas2D";
import { useRecorder } from "../../state/recorder";
import { useSelection, useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { Inspector } from "../inspector/Inspector";
import { OutcomeMark } from "../routes/parts";
import { ArrangeMenu } from "./ArrangeMenu";
import { FilterMenu } from "./FilterMenu";
import { Finder } from "./Finder";
import { Hovered } from "./Hovered";
import { News, useChanges } from "./News";
import { RoutePanel } from "./RoutePanel";
import { useArrangement } from "./useArrangement";
import { SCALE, toCanvas2D } from "./view2d";

const TopologyCanvas3D = lazy(() => import("../../render/TopologyCanvas3D"));
const STATES: TunnelState[] = ["connected", "reachable", "unknown", "disconnected"];

const RECORD_KEY = [
  ["confirmed", "bg-ivory"],
  ["discovered, not confirmed", ""],
  ["stale", "border-dashed"],
] as const;

/** A driver can refuse WebGL after the capability check passed. */
class CanvasBoundary extends Component<{ onFail: () => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError = () => ({ failed: true });
  componentDidCatch() {
    this.props.onFail();
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export default function TopologyPage() {
  const { operation, graph } = useWorkspace();
  const [params, update] = useViewParams();
  const [selection, select] = useSelection();
  const open = useRecorder();
  const path = useWorkspacePath();
  const canvas = useRef<CanvasHandle>(null);
  const [webgl, setWebgl] = useState(webglAvailable);
  const dropTo2D = useCallback(() => setWebgl(false), []);
  const use3D = webgl && params.get("view") !== "2d";
  const hide = params.get("hide");
  const hidden = useMemo(() => parseHidden(hide), [hide]);
  const { arrangement, ready, change } = useArrangement(operation.id);
  const { pins } = arrangement;

  // Everything is placed as if nothing were hidden, so a filter leaves the rest where it was.
  const homes = useMemo(() => homesOf(graph), [graph]);
  const [atFirst] = useState(() => foldAtFirst(graph));
  const chosen = arrangement.folded ?? atFirst;
  const visible = useMemo(() => filterGraph(graph, hidden), [graph, hidden]);
  const folded = useMemo(() => {
    const drawn = new Set(visible.nodes.map((node) => node.id));
    return new Set(chosen.filter((id) => drawn.has(id)));
  }, [visible, chosen]);
  const layout = useMemo(() => layoutGraph(foldGraph(graph, folded, homes).graph, pins), [graph, folded, homes, pins]);
  const { graph: shown, within } = useMemo(() => foldGraph(visible, folded, homes), [visible, folded, homes]);
  // What was merged away or removed since keeps its place in the arrangement, but is no longer there.
  const pinned = useMemo(() => new Set(graph.nodes.map((node) => node.id).filter((id) => pins[id])), [graph, pins]);
  const grouped = useMemo(() => [...new Set(homes.values())], [homes]);
  const { latest, unread, dismiss } = useChanges(graph);

  const from = params.get("from");
  const to = params.get("to");
  const showSpof = params.get("spof") === "1";
  const showImpact = params.get("impact") === "1";
  const port = Number(params.get("port")) || undefined;
  const protocol = params.get("protocol") === "udp" ? ("udp" as const) : undefined;

  const trace = useTrace(from, to, { k: 5, port, protocol });
  const meanings = trace.data?.interpretations ?? [];
  const meaning = meanings[Number(params.get("as") ?? 0)] ?? meanings[0];
  // Blocked routes are numbered on their own: they are no alternatives.
  const choices = [
    ...(meaning?.routes ?? []).map((item, index) => ({ item, key: String(index), name: `Route ${index + 1}` })),
    ...(meaning?.unavailable ?? []).map((item, index) => ({ item, key: `x${index}`, name: `Blocked ${index + 1}` })),
  ];
  const choice = choices.find(({ key }) => key === (params.get("path") ?? "0")) ?? choices[0];
  const route = choice?.item;

  const spof = useWeakPoints(showSpof ? from : null, to);
  const spofData = showSpof && from ? spof.data : undefined;

  const selectedTunnel = selection?.type === "tunnel" ? selection.id : null;
  const impact = useImpact(operation.id, showImpact ? selectedTunnel : null);
  const impactData = showImpact && selectedTunnel ? impact.data : undefined;

  const stepAsked = Number(params.get("step") ?? NaN);
  const step = route?.steps[stepAsked] ? stepAsked : null;
  const analysis = useMemo(
    () =>
      mergeEmphasis([
        route ? { ...routeEmphasis(route), current: new Set(step === null ? [] : stepElements(route.steps[step])) } : null,
        spofData ? spofEmphasis(spofData) : null,
        impactData ? impactEmphasis(impactData) : null,
      ]),
    [route, step, spofData, impactData],
  );
  const emphasis = useMemo(() => {
    // What is selected inside a folded network is shown by the network.
    const inside = selection && within.get(refKey(selection));
    const place = inside ? { highlighted: new Set<string>(), critical: new Set<string>(), current: new Set([inside]) } : null;
    if (analysis) return mergeEmphasis([foldEmphasis(analysis, within), place]);
    const around = selection && neighbourhood(shown, selection);
    return around?.kept?.size ? around : place;
  }, [analysis, selection, shown, within]);

  const attention = useAttention(operation.id).data;
  const alarmKey = (attention ?? [])
    .filter((item) => item.subject && item.alert && !item.alert.acknowledged_at)
    .map((item) => `${item.subject!.type}:${item.subject!.id}`)
    .sort()
    .join(",");
  const alarms = useMemo(() => new Set(alarmKey.split(",").filter(Boolean).map((id) => within.get(id) ?? id)), [alarmKey, within]);

  const flat = useMemo(
    () => (use3D ? { nodes: [], edges: [] } : toCanvas2D(shown, layout, pinned, selection, emphasis)),
    [use3D, shown, layout, pinned, selection, emphasis],
  );
  const failure = trace.error ?? spof.error ?? impact.error;

  const routeLinks = useMemo(() => {
    if (!route || route.steps.some((item) => item.blocked)) return [];
    return routeLegs(step === null ? route.steps : [route.steps[step]]);
  }, [route, step]);

  // Something can only be looked at once it is drawn, which may take a change of its own.
  const lookAt = useRef<string[] | null>(null);
  useEffect(() => {
    if (!lookAt.current) return;
    canvas.current?.focus(lookAt.current);
    lookAt.current = null;
  });
  // What is chosen is brought into view, if it is not in it already.
  const chosenIds = (selection ? [refKey(selection)] : route ? [...routeEmphasis(route).highlighted] : []).map((id) => within.get(id) ?? id).join();
  const showChosen = useCallback(() => {
    if (chosenIds) canvas.current?.show(chosenIds.split(","));
  }, [chosenIds]);
  useEffect(showChosen, [showChosen]);
  const fold = (ids: string[]) => change({ folded: ids });
  const find = (ref: EntityRef) => {
    const key = refKey(ref);
    const drawn = [...visible.nodes, ...visible.links].some((item) => refKey(item.ref) === key);
    lookAt.current = [key];
    // Asking for something by name outranks having hidden or folded it earlier.
    const home = within.get(key) ?? (drawn ? undefined : homes.get(key));
    if (home && folded.has(home)) fold(chosen.filter((id) => id !== home));
    update({ sel: key, ...(drawn ? {} : { hide: null }) });
  };
  const goTo = (index: number | null) => {
    const ids = index === null ? [...routeEmphasis(route!).highlighted] : stepElements(route!.steps[index]);
    lookAt.current = ids.map((id) => within.get(id) ?? id);
    update({ step: index === null ? null : String(index) });
  };
  const put = (id: string, x: number, z: number) => change({ pins: { ...pins, [id]: { x, z } } });
  const release = (id: string) => change({ pins: Object.fromEntries(Object.entries(pins).filter(([key]) => key !== id)) });
  const describe = (id: string) => <Hovered id={id} />;

  if (graph.nodes.length === 0) {
    return (
      <div className="p-6">
        <Empty title="Nothing to draw yet">
          <p>The topology is built from recorded hosts, networks and tunnels. Start with the machine you operate from.</p>
          <button type="button" className="btn btn-primary" onClick={() => open({ form: "host" })}>
            Record a host
          </button>{" "}
          <Link className="btn" to={path("discovery", { tab: "interfaces" })}>
            Collect from a machine
          </Link>
        </Empty>
      </div>
    );
  }

  const selected = selection && refKey(selection);
  const spofCount = spofData
    ? spofData.single_point_of_failure_hosts.length + spofData.single_point_of_failure_tunnels.length
    : 0;

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="flex min-h-[22rem] min-w-0 flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-blood/60 px-4 py-2.5">
          <HostPicker label="From" value={from} exclude={to} networks placeholder="any host" onChange={(id) => update({ from: id, path: null, step: null, as: null, spof: id ? params.get("spof") : null })} />
          <HostPicker label="to" value={to} exclude={from} networks placeholder="choose to trace a route" onChange={(id) => update({ to: id, path: null, step: null, as: null, port: null, protocol: null })} />
          {port && <span className="font-mono text-xs">{protocol ?? "tcp"}/{port}</span>}
          {meanings.length > 1 && (
            <label className="flex items-center gap-2">
              <span className="muted">meaning</span>
              <select className="field max-w-64" value={String(meanings.indexOf(meaning))} onChange={(e) => update({ as: e.target.value, path: null, step: null })}>
                {meanings.map((item, index) => (
                  <option key={index} value={index}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          {choices.length > 0 && (
            <div role="group" aria-label="Route shown" className="flex flex-wrap gap-1">
              {choices.map(({ item, key, name }) => (
                <button
                  key={item.key + key}
                  type="button"
                  aria-pressed={item === route}
                  className={`btn px-2 ${item === route ? "border-gold text-gold" : ""}`}
                  onClick={() => update({ path: key, step: null, sel: null })}
                >
                  <OutcomeMark outcome={item.outcome} label={name} />
                </button>
              ))}
            </div>
          )}
          {trace.data?.detail && <span>{trace.data.detail}</span>}
          {meaning?.routes.length === 0 && <span>No recorded route.</span>}
          <label className={`flex items-center gap-2 ${from ? "" : "opacity-40"}`}>
            <input type="checkbox" className="size-4 accent-crimson" disabled={!from || from.startsWith("network:")} checked={showSpof} onChange={(e) => update({ spof: e.target.checked ? "1" : null })} />
            Single points of failure
          </label>
          {showSpof && spofData && (
            <span role="status" className="muted">
              {spofCount === 0 ? "none found" : `${spofCount} found`}
            </span>
          )}
          <label className={`flex items-center gap-2 ${selectedTunnel ? "" : "opacity-40"}`}>
            <input type="checkbox" className="size-4 accent-crimson" disabled={!selectedTunnel} checked={showImpact} onChange={(e) => update({ impact: e.target.checked ? "1" : null })} />
            Impact of selected tunnel
          </label>
          {analysis && (
            <button type="button" className="btn btn-quiet" onClick={() => update({ from: null, to: null, path: null, step: null, as: null, port: null, protocol: null, spof: null, impact: null })}>
              Clear analysis
            </button>
          )}
          {failure && <ErrorNote error={failure} />}
        </div>
        <div className="relative min-h-0 flex-1 overflow-hidden">
          {!ready ? (
            <div className="p-6 pt-20"><Loading what="topology" /></div>
          ) : use3D ? (
            <CanvasBoundary onFail={dropTo2D}>
              <Suspense fallback={<div className="p-6 pt-20"><Loading what="3D view" /></div>}>
                <TopologyCanvas3D
                  ref={canvas}
                  graph={shown}
                  layout={layout}
                  pinned={pinned}
                  selection={selection}
                  emphasis={emphasis}
                  route={routeLinks}
                  changes={latest}
                  alarms={alarms}
                  camera={arrangement.camera}
                  onOpen={showChosen}
                  onCamera={(camera) => change({ camera })}
                  onMove={put}
                  onSelect={select}
                  onUnavailable={dropTo2D}
                  describe={describe}
                />
              </Suspense>
            </CanvasBoundary>
          ) : (
            <GraphCanvas2D
              ref={canvas}
              nodes={flat.nodes}
              edges={flat.edges}
              onSelect={select}
              onMove={(id, { x, y }) => {
                const home = layout.places.get(homes.get(id) ?? "") ?? { x: 0, z: 0 };
                put(id, x / SCALE - home.x, y / SCALE - home.z);
              }}
              describe={(id) => describe(id.replace(/^ground:/, ""))}
              label="Topology diagram. Use the search field to reach any object by keyboard."
            />
          )}
          <div className="absolute left-4 top-4 flex flex-wrap items-start gap-2">
            <Finder onSelect={find} />
            <FilterMenu hidden={hidden} left={shown.nodes.length} total={graph.nodes.length} onChange={(value) => update({ hide: value })} />
            <ArrangeMenu
              use3D={use3D}
              networks={grouped.length}
              folded={grouped.filter((id) => folded.has(id)).length}
              pinned={pinned.size}
              onLookFrom={(where) => canvas.current?.lookFrom?.(where)}
              onFoldAll={(all) => fold(all ? grouped : [])}
              onRelease={() => change({ pins: {} })}
            />
          </div>
          <div className="absolute right-4 top-4 flex flex-col items-stretch gap-1 bg-void">
            <button type="button" className="btn" aria-label="Zoom in" onClick={() => canvas.current?.zoomBy(1.3)}>+</button>
            <button type="button" className="btn" aria-label="Zoom out" onClick={() => canvas.current?.zoomBy(1 / 1.3)}>−</button>
            <button type="button" className="btn" onClick={() => canvas.current?.fit()}>Fit</button>
            {webgl && (
              <button type="button" className="btn" onClick={() => update({ view: use3D ? "2d" : null })}>
                {use3D ? "2D" : "3D"}
              </button>
            )}
          </div>
          <div className="pointer-events-none absolute inset-x-4 bottom-3 flex flex-wrap items-end justify-between gap-x-6 gap-y-1 text-xs">
            <div className="space-y-1.5">
              <News changes={unread} onSelect={find} onDismiss={dismiss} />
              <div className="-m-1.5 w-fit space-y-1.5 bg-void/80 p-1.5">
              <ul className="flex flex-wrap gap-x-4 gap-y-1" aria-label="Tunnel states">
                {STATES.map((state) => (
                  <li key={state}>
                    <StateMark state={state} />
                  </li>
                ))}
              </ul>
              <ul className="flex flex-wrap gap-x-4 gap-y-1" aria-label="Records">
                {RECORD_KEY.map(([name, className]) => (
                  <li key={name} className="flex items-center gap-2">
                    <span className={`size-2.5 border border-ivory ${className}`} aria-hidden="true" />
                    {name}
                  </li>
                ))}
                {use3D && alarms.size > 0 && (
                  <li className="flex items-center gap-2">
                    <span className="size-2.5 rounded-full border-2 border-crimson" aria-hidden="true" />
                    alert not acknowledged
                  </li>
                )}
              </ul>
              </div>
            </div>
            <p className="muted -m-1.5 bg-void/80 p-1.5 text-right">
              Shows the last recorded state, not live traffic.
              <br />
              {use3D
                ? "Drag to turn, right-drag to move, scroll to zoom. Drag an object to pin it."
                : webgl
                  ? "Drag to move, scroll to zoom. Drag an object to pin it."
                  : "WebGL is not available, so this is the 2D view. Drag to move, scroll to zoom."}
            </p>
          </div>
        </div>
      </div>
      {!selection && meaning && (
        <RoutePanel
          name={choice?.name}
          meaning={meaning}
          route={route}
          step={step}
          onStep={goTo}
          compare={{ from, to, port: params.get("port"), protocol: params.get("protocol") }}
        />
      )}
      {selection && (
        <aside aria-label="Selected object" className="panel">
          <div className="-mx-1.5 mb-3 flex flex-wrap items-center gap-x-1">
            <button type="button" className="btn btn-quiet" onClick={() => canvas.current?.focus([within.get(selected!) ?? selected!])}>
              Centre
            </button>
            {grouped.includes(selected!) && (
              <button type="button" className="btn btn-quiet" onClick={() => fold(folded.has(selected!) ? chosen.filter((id) => id !== selected) : [...chosen, selected!])}>
                {folded.has(selected!) ? "Unfold" : "Fold"}
              </button>
            )}
            {selection.type === "network" && (
              <button type="button" className="btn btn-quiet" onClick={() => update({ hide: toggleHidden(hidden, selected!) })}>
                {hidden.has(selected!) ? "Show segment" : "Hide segment"}
              </button>
            )}
            {pinned.has(selected!) && (
              <button type="button" className="btn btn-quiet" title="Lets it go back to where it would be placed" onClick={() => release(selected!)}>
                Unpin
              </button>
            )}
            <button type="button" className="btn btn-quiet ml-auto" onClick={() => select(null)}>
              Close
            </button>
          </div>
          <Inspector selection={selection} onSelect={select} />
        </aside>
      )}
    </div>
  );
}
