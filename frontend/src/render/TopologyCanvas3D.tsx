import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
} from "react";
import ForceGraph3D, { type ForceGraphMethods } from "react-force-graph-3d";
import * as THREE from "three";
import type { Change } from "../graph/changes";
import { toneOf, type Emphasis, type Leg } from "../graph/emphasis";
import { refKey, type EntityRef, type GraphLink, type GraphNode, type InfrastructureGraph } from "../graph/model";
import { exposeForE2E, markSettledForE2E, prefersReducedMotion, type CanvasHandle } from "./canvas";
import { INFERNO, STATE_COLOR, TONE_COLOR } from "./palette";
import { curveOf } from "./curve";
import { Effects, Flow } from "./effects";
import { label, nodeSignature, paintNode } from "./nodeObject";
import { useSize } from "./useSize";

type Point3D = { x?: number; y?: number; z?: number };
/** fx, fy and fz pin a node where it stands. */
type Node3D = GraphNode & Point3D & { fx?: number; fy?: number; fz?: number; __threeObj?: THREE.Group };
type Link3D = Omit<GraphLink, "source" | "target"> & {
  source: string | Node3D;
  target: string | Node3D;
  __curve?: THREE.Curve<THREE.Vector3>;
};

interface Props {
  graph: InfrastructureGraph;
  selection: EntityRef | null;
  emphasis: Emphasis | null;
  /** Links of the route being shown, in the order it takes them. */
  route: Leg[];
  /** What the latest reading of the record changed. */
  changes: Change[];
  onSelect: (ref: EntityRef | null) => void;
  /** Called when the GPU context disappears; the page then switches to 2D. */
  onUnavailable: () => void;
}

/** Arrowheads ignore alpha, so links are dimmed by mixing towards the black behind them. */
const dim = (hex: string) => `#${new THREE.Color(hex).multiplyScalar(0.12).getHexString()}`;

/** Tooltips are inserted as HTML, and names are user-supplied. */
const escapeHtml = (value: string) =>
  value.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);

/** Above this, only the machines you work from, networks and highlighted objects are named. */
const LABEL_LIMIT = 150;
/** Above this, marks move only on the tunnels an analysis or selection singles out. */
const FLOW_LIMIT = 60;
/** Above this, plain attachments are drawn as hairlines, not tubes. */
const TUBE_LIMIT = 400;
/** A first import can add hundreds of records; ringing them all would say nothing. */
const PULSE_LIMIT = 24;

const EMPTY = new THREE.Object3D();

/** Beside the arrowhead, not on it. */
function placeSign(sign: THREE.Object3D, _: unknown, link: object): boolean {
  const point = along(link as Link3D, 0.4);
  if (point) sign.position.copy(point);
  return false;
}

function describe(item: Node3D | Link3D): string {
  const notes = [
    "state" in item && item.state && `recorded as ${item.state}`,
    item.discovered && "discovered, not confirmed",
    item.stale && "stale",
  ].filter(Boolean);
  return escapeHtml([item.label, ...notes].join(", "));
}

const vector = (p: Point3D) => new THREE.Vector3(p.x, p.y, p.z);

/** A point along a link, 0 at its source, following its curve. */
function along(link: Link3D | undefined, t: number): THREE.Vector3 | null {
  if (!link || typeof link.source === "string" || typeof link.target === "string") return null;
  if (link.source.x === undefined || link.target.x === undefined) return null;
  return link.__curve?.getPoint(t) ?? vector(link.source).lerp(vector(link.target), t);
}

const TopologyCanvas3D = forwardRef<CanvasHandle, Props>(function TopologyCanvas3D(
  { graph, selection, emphasis, route, changes, onSelect, onUnavailable },
  ref,
) {
  const [container, size] = useSize<HTMLDivElement>();
  const engine = useRef<ForceGraphMethods<Node3D, Link3D>>();
  const placed = useRef(new Map<string, Node3D>());
  const hasFitted = useRef(false);
  const effects = useRef<Effects>();
  const flow = useRef<Flow>();
  const still = prefersReducedMotion();
  const moveMs = still ? 0 : 500;

  // The engine writes positions onto the objects it is given. Reusing them by
  // id keeps the layout still when a refresh only changes recorded state.
  const data = useMemo(() => {
    const nodes = graph.nodes.map((node): Node3D => Object.assign(placed.current.get(node.id) ?? {}, node));
    // Hidden nodes stay in the map, so they return to where they were.
    for (const node of nodes) placed.current.set(node.id, node);
    return { nodes, links: graph.links.map((link): Link3D => ({ ...link })) };
  }, [graph]);

  const fit = useCallback(() => engine.current?.zoomToFit(moveMs, 10), [moveMs]);

  useImperativeHandle(
    ref,
    () => ({
      fit,
      zoomBy(factor) {
        const fg = engine.current;
        if (!fg) return;
        const target = (fg.controls() as { target: THREE.Vector3 }).target;
        const position = fg.camera().position.clone().sub(target).divideScalar(factor).add(target);
        fg.cameraPosition(position, target, moveMs / 2);
      },
      focus(elementId) {
        const node = placed.current.get(elementId);
        const link = data.links.find((item) => item.id === elementId);
        const point = node
          ? vector(node)
          : along(link, 0.5);
        const fg = engine.current;
        if (!fg || !point) return;
        const offset = fg.camera().position.clone().sub(point).setLength(160);
        fg.cameraPosition(point.clone().add(offset), point, moveMs);
      },
    }),
    [data, fit, moveMs],
  );

  useEffect(() => {
    const fg = engine.current;
    if (!fg) return;
    fg.d3Force("charge")?.strength(-130);
    fg.d3Force("link")?.distance((link: Link3D) => (link.kind === "tunnel" ? 64 : 40));
    // Distance fades towards black, which is what gives the graph its depth. The
    // fade follows the camera, so a large graph seen from afar stays as bright.
    const fog = new THREE.FogExp2(INFERNO.void, 0);
    const scene = fg.scene();
    const { target } = fg.controls() as { target: THREE.Vector3 };
    scene.fog = fog;
    scene.onBeforeRender = (_renderer, _scene, camera) => {
      fog.density = 0.38 / Math.max(1, camera.position.distanceTo(target));
    };
    const playing = new Effects(fg.scene());
    effects.current = playing;
    const marks = new Flow(fg.scene());
    flow.current = marks;
    const canvas = fg.renderer().domElement;
    canvas.addEventListener("webglcontextlost", onUnavailable);
    return () => {
      playing.stop();
      marks.stop();
      canvas.removeEventListener("webglcontextlost", onUnavailable);
    };
  }, [onUnavailable]);

  useEffect(() => {
    exposeForE2E((id) => {
      const fg = engine.current;
      const node = data.nodes.find((item) => item.id === id);
      const point = node ?? along(data.links.find((item) => item.id === id), 0.5);
      if (!fg || !point) return null;
      const local = fg.graph2ScreenCoords(point.x ?? 0, point.y ?? 0, point.z ?? 0);
      const box = fg.renderer().domElement.getBoundingClientRect();
      return { x: box.left + local.x, y: box.top + local.y };
    });
  }, [data]);

  // Curved links are only redrawn while the engine is ticking. Settled nodes are
  // pinned, so waking it repaints the links without moving anything.
  useEffect(() => {
    if (!hasFitted.current) return;
    // d3ReheatSimulation() would do, but it throws in three-forcegraph 1.44, so
    // the graph object is asked directly.
    const graphObject = engine.current?.scene().children.find((child) => "resetCountdown" in child);
    (graphObject as { resetCountdown(): void } | undefined)?.resetCountdown();
  }, [selection, emphasis]);

  const labelAll = data.nodes.length <= LABEL_LIMIT;
  const paint = useCallback(
    (node: Node3D, group: THREE.Group) => {
      const tone = toneOf(node, selection, emphasis);
      const labelled = labelAll || node.kind === "network" || node.role === "operator" || node.role === "pivot";
      const signature = nodeSignature(node, tone, labelled);
      if (group.userData.signature === signature) return;
      group.userData.signature = signature;
      paintNode(group, node, tone, labelled);
    },
    [selection, emphasis, labelAll],
  );
  const latestPaint = useRef(paint);
  latestPaint.current = paint;
  // The library throws every object away when this function changes, so it never
  // does. A change of look repaints just the nodes it affects.
  const nodeThreeObject = useCallback((node: Node3D) => {
    const group = new THREE.Group();
    latestPaint.current(node, group);
    return group;
  }, []);
  useEffect(() => {
    for (const node of data.nodes) if (node.__threeObj) paint(node, node.__threeObj);
  }, [data, paint]);

  const middleOf = useCallback(
    (id: string) => {
      const node = data.nodes.find((item) => item.id === id);
      if (node) return node.x === undefined ? null : vector(node);
      return along(data.links.find((item) => item.id === id), 0.5);
    },
    [data],
  );
  const latestMiddle = useRef(middleOf);
  latestMiddle.current = middleOf;
  const pulse = useCallback(
    (id: string, color: string) =>
      effects.current?.pulse(() => latestMiddle.current(id), color, () => engine.current!.camera()),
    [],
  );

  const selectedKey = selection && refKey(selection);
  useEffect(() => {
    if (selectedKey && !still) pulse(selectedKey, INFERNO.gold);
  }, [selectedKey, still, pulse]);

  useEffect(() => {
    if (still || changes.length > PULSE_LIMIT) return;
    for (const change of changes) pulse(change.id, change.state ? STATE_COLOR[change.state] : INFERNO.ivory);
  }, [changes, still, pulse]);

  const routeKey = JSON.stringify(route);
  const latestLinks = useRef(data.links);
  latestLinks.current = data.links;
  useEffect(() => {
    const legs = still ? [] : (JSON.parse(routeKey) as Leg[]);
    effects.current?.trace(
      legs.map(({ id, reversed }) => (t: number) =>
        along(latestLinks.current.find((link) => link.id === id), reversed ? 1 - t : t),
      ),
      INFERNO.gold,
    );
  }, [routeKey, still]);

  const tone = useCallback(
    (link: Link3D) => toneOf(link, selection, emphasis),
    [selection, emphasis],
  );
  const linkColor = useCallback(
    (link: Link3D) => {
      const current = tone(link);
      const recorded = link.state ? STATE_COLOR[link.state] : INFERNO.blood;
      const base = link.stale ? `#${new THREE.Color(recorded).multiplyScalar(0.5).getHexString()}` : recorded;
      return TONE_COLOR[current] ?? (current === "dimmed" ? dim(base) : base);
    },
    [tone],
  );
  const linkWidth = useCallback(
    (link: Link3D) => {
      const current = tone(link);
      if (current === "selected") return 2.6;
      if (current === "highlighted" || current === "critical") return 1.8;
      if (link.kind === "tunnel") return link.state === "connected" ? 1.3 : 0.9;
      return data.links.length > TUBE_LIMIT ? 0 : link.kind === "route" ? 0.2 : 0.4;
    },
    [tone, data],
  );

  // The library can draw these itself, but its version needs a newer three.js.
  useEffect(() => {
    const up = still ? [] : data.links.filter((link) => link.state === "connected" && !link.stale);
    const marked = up.filter((link) => {
      const current = tone(link);
      return current !== "dimmed" && (up.length <= FLOW_LIMIT || current !== "normal");
    });
    flow.current?.show(marked.map((link) => (t: number) => along(link, t)), INFERNO.gold);
  }, [data, tone, still]);
  /** Only a tunnel nobody can vouch for, or one that is down, carries a sign. */
  const linkSign = useCallback((link: Link3D) => {
    if (link.state !== "disconnected" && link.state !== "unknown") return EMPTY.clone();
    return label(link.state === "unknown" ? "?" : "×", STATE_COLOR[link.state], 7);
  }, []);

  return (
    <div ref={container} className="absolute inset-0" data-testid="topology-3d">
      <ForceGraph3D<Node3D, Link3D>
        ref={engine}
        width={size.width}
        height={size.height}
        graphData={data}
        backgroundColor={INFERNO.void}
        controlType="orbit"
        showNavInfo={false}
        enableNodeDrag={false}
        warmupTicks={60}
        cooldownTicks={still ? 0 : 90}
        nodeThreeObject={nodeThreeObject}
        nodeLabel={(node) => describe(node)}
        linkLabel={(link) => describe(link)}
        linkColor={linkColor}
        linkWidth={linkWidth}
        linkOpacity={0.9}
        linkCurvature={(link) => curveOf(link).curvature}
        linkCurveRotation={(link) => curveOf(link).rotation}
        linkThreeObject={linkSign}
        linkThreeObjectExtend
        linkPositionUpdate={placeSign}
        linkDirectionalArrowLength={(link) => (link.kind === "tunnel" ? 5 : link.kind === "route" ? 3 : 0)}
        linkDirectionalArrowRelPos={0.62}
        linkDirectionalArrowColor={linkColor}
        linkHoverPrecision={3}
        onNodeClick={(node) => onSelect(node.ref)}
        onLinkClick={(link) => onSelect(link.ref)}
        onBackgroundClick={() => onSelect(null)}
        onEngineStop={() => {
          for (const node of placed.current.values()) {
            node.fx = node.x;
            node.fy = node.y;
            node.fz = node.z;
          }
          if (!hasFitted.current) fit();
          hasFitted.current = true;
          window.setTimeout(() => markSettledForE2E(true), moveMs + 200);
        }}
      />
    </div>
  );
});

export default TopologyCanvas3D;
