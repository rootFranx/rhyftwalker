import { Component, lazy, Suspense, useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useTrace, useWeakPoints } from "../../api/analysis";
import { useImpact } from "../../api/queries";
import type { TunnelState } from "../../api/types";
import { Empty, ErrorNote, Loading, StateMark } from "../../components/common";
import { HostPicker } from "../../components/form";
import { impactEmphasis, mergeEmphasis, routeEmphasis, routeLegs, spofEmphasis } from "../../graph/emphasis";
import { filterGraph, parseHidden, toggleHidden } from "../../graph/filter";
import { refKey, type EntityRef } from "../../graph/model";
import { prefersReducedMotion, webglAvailable, type CanvasHandle } from "../../render/canvas";
import GraphCanvas2D from "../../render/GraphCanvas2D";
import { useRecorder } from "../../state/recorder";
import { useSelection, useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { Inspector } from "../inspector/Inspector";
import { OutcomeMark, outcomeName, Reasons, Standing, Steps } from "../routes/parts";
import { FilterMenu } from "./FilterMenu";
import { Finder } from "./Finder";
import { News, useChanges } from "./News";
import { toCanvas2D } from "./view2d";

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
  const shown = useMemo(() => filterGraph(graph, hidden), [graph, hidden]);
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

  const emphasis = useMemo(
    () =>
      mergeEmphasis([
        route ? routeEmphasis(route) : null,
        spofData ? spofEmphasis(spofData) : null,
        impactData ? impactEmphasis(impactData) : null,
      ]),
    [route, spofData, impactData],
  );
  const flat = useMemo(() => toCanvas2D(shown, selection, emphasis), [shown, selection, emphasis]);
  const failure = trace.error ?? spof.error ?? impact.error;

  const routeLinks = useMemo(() => (route && !route.steps.some((step) => step.blocked) ? routeLegs(route) : []), [route]);
  const find = (ref: EntityRef) => {
    const drawn = [...shown.nodes, ...shown.links].some((item) => refKey(item.ref) === refKey(ref));
    // Asking for something by name outranks having hidden its kind earlier.
    update({ sel: refKey(ref), ...(drawn ? {} : { hide: null }) });
    canvas.current?.focus(refKey(ref));
  };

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

  const spofCount = spofData
    ? spofData.single_point_of_failure_hosts.length + spofData.single_point_of_failure_tunnels.length
    : 0;

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="flex min-h-[22rem] min-w-0 flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-blood/60 px-4 py-2.5">
          <HostPicker label="From" value={from} exclude={to} networks placeholder="any host" onChange={(id) => update({ from: id, path: null, as: null, spof: id ? params.get("spof") : null })} />
          <HostPicker label="to" value={to} exclude={from} networks placeholder="choose to trace a route" onChange={(id) => update({ to: id, path: null, as: null, port: null, protocol: null })} />
          {port && <span className="font-mono text-xs">{protocol ?? "tcp"}/{port}</span>}
          {meanings.length > 1 && (
            <label className="flex items-center gap-2">
              <span className="muted">meaning</span>
              <select className="field max-w-64" value={String(meanings.indexOf(meaning))} onChange={(e) => update({ as: e.target.value, path: null })}>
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
                  onClick={() => update({ path: key, sel: null })}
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
          {emphasis && (
            <button type="button" className="btn btn-quiet" onClick={() => update({ from: null, to: null, path: null, as: null, port: null, protocol: null, spof: null, impact: null })}>
              Clear analysis
            </button>
          )}
          {failure && <ErrorNote error={failure} />}
        </div>
        <div className="relative min-h-0 flex-1 overflow-hidden">
          {use3D ? (
            <CanvasBoundary onFail={dropTo2D}>
              <Suspense fallback={<div className="p-6"><Loading what="3D view" /></div>}>
                <TopologyCanvas3D ref={canvas} graph={shown} selection={selection} emphasis={emphasis} route={routeLinks} changes={latest} onSelect={select} onUnavailable={dropTo2D} />
              </Suspense>
            </CanvasBoundary>
          ) : (
            <GraphCanvas2D ref={canvas} nodes={flat.nodes} edges={flat.edges} onSelect={select} label="Topology diagram. Use the search field to reach any object by keyboard." />
          )}
          <div className="absolute left-4 top-4 flex flex-wrap items-start gap-2">
            <Finder onSelect={find} />
            <FilterMenu hidden={hidden} left={shown.nodes.length} total={graph.nodes.length} onChange={(value) => update({ hide: value })} />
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
              </ul>
            </div>
            <p className="muted max-w-md text-right">
              Shows the last recorded state, not live traffic.
              {use3D && !prefersReducedMotion() && " Moving marks mean a tunnel is recorded as connected."}
              <br />
              {use3D
                ? "Drag to rotate, right-drag to pan, scroll to zoom"
                : webgl
                  ? "Drag to pan, scroll to zoom"
                  : "WebGL is not available, so this is the 2D view. Drag to pan, scroll to zoom"}
            </p>
          </div>
        </div>
      </div>
      {!selection && meaning && (
        <aside aria-label="Route" className="max-h-[50%] space-y-4 overflow-y-auto border-t border-blood bg-surface p-5 lg:max-h-none lg:w-[22rem] lg:shrink-0 lg:border-l lg:border-t-0">
          <h2 className="heading">{choice ? `${choice.name} to ${meaning.label}` : meaning.label}</h2>
          {route ? (
            <>
              <p>
                <OutcomeMark outcome={route.outcome} label={outcomeName(route.outcome, !route.steps.some((step) => step.doubts.length > 0))} />
              </p>
              <p className="muted leading-relaxed">
                {route.outcome !== "unreachable" && `${route.carries}. `}Weakest evidence: <Standing of={route} />
              </p>
              <Steps route={route} />
            </>
          ) : (
            <Reasons reasons={meaning.reasons} />
          )}
          <Link className="link inline-block" to={path("routes", { from, to, port: params.get("port"), protocol: params.get("protocol") })}>
            Compare every route
          </Link>
        </aside>
      )}
      {selection && (
        <aside aria-label="Selected object" className="max-h-[50%] overflow-y-auto border-t border-blood bg-surface p-5 lg:max-h-none lg:w-[22rem] lg:shrink-0 lg:border-l lg:border-t-0">
          <div className="mb-2 flex justify-between">
            <button type="button" className="btn btn-quiet -ml-1.5" onClick={() => canvas.current?.focus(refKey(selection))}>
              Centre
            </button>
            {selection.type === "network" && (
              <button type="button" className="btn btn-quiet" onClick={() => update({ hide: toggleHidden(hidden, refKey(selection)) })}>
                {hidden.has(refKey(selection)) ? "Show segment" : "Hide segment"}
              </button>
            )}
            <button type="button" className="btn btn-quiet -mr-1.5" onClick={() => select(null)}>
              Close
            </button>
          </div>
          <Inspector selection={selection} onSelect={select} />
        </aside>
      )}
    </div>
  );
}
