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
import SpriteText from "three-spritetext";
import { toneOf, type Emphasis, type Tone } from "../graph/emphasis";
import type { EntityRef, GraphLink, GraphNode, InfrastructureGraph } from "../graph/model";
import { exposeForE2E, markSettledForE2E, prefersReducedMotion, type CanvasHandle } from "./canvas";
import { INFERNO, STATE_COLOR, TONE_COLOR } from "./palette";
import { curveOf } from "./curve";
import { useSize } from "./useSize";

type Point3D = { x?: number; y?: number; z?: number };
/** fx, fy and fz pin a node where it stands. */
type Node3D = GraphNode & Point3D & { fx?: number; fy?: number; fz?: number };
type Link3D = Omit<GraphLink, "source" | "target"> & {
  source: string | Node3D;
  target: string | Node3D;
  __curve?: THREE.Curve<THREE.Vector3>;
};

interface Props {
  graph: InfrastructureGraph;
  selection: EntityRef | null;
  emphasis: Emphasis | null;
  onSelect: (ref: EntityRef | null) => void;
  /** Called when the GPU context disappears; the page then switches to 2D. */
  onUnavailable: () => void;
}

const withAlpha = (hex: string, alpha: number) =>
  `${hex}${Math.round(alpha * 255).toString(16).padStart(2, "0")}`;

/** Arrowheads ignore alpha, so links are dimmed by mixing towards the black behind them. */
const dim = (hex: string) => `#${new THREE.Color(hex).multiplyScalar(0.12).getHexString()}`;

/** Tooltips are inserted as HTML, and names are user-supplied. */
const escapeHtml = (value: string) =>
  value.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);

function geometryFor(node: GraphNode): THREE.BufferGeometry {
  if (node.kind === "network") return new THREE.TorusGeometry(8, node.inScope ? 1.6 : 0.7, 8, 40);
  if (node.kind === "listener") return new THREE.TetrahedronGeometry(3);
  switch (node.role) {
    case "operator":
      return new THREE.OctahedronGeometry(7);
    case "pivot":
      return new THREE.CylinderGeometry(5, 5, 5, 6);
    case "target":
      return new THREE.BoxGeometry(8, 8, 8);
    default:
      return new THREE.SphereGeometry(4.5, 16, 12);
  }
}

function buildNode(node: GraphNode, tone: Tone): THREE.Object3D {
  const base = node.kind === "network" ? INFERNO.blood : INFERNO.ivory;
  const color = TONE_COLOR[tone] ?? base;
  const dimmed = tone === "dimmed";
  const group = new THREE.Group();
  group.add(
    new THREE.Mesh(
      geometryFor(node),
      new THREE.MeshLambertMaterial({
        color,
        emissive: color,
        emissiveIntensity: tone === "normal" ? 0.15 : 0.45,
        transparent: dimmed,
        opacity: dimmed ? 0.25 : 1,
        wireframe: node.role === "unknown",
      }),
    ),
  );
  if (node.kind === "network") {
    // Fills the ring, so clicking inside a network selects it and not a link behind it.
    group.add(
      new THREE.Mesh(
        new THREE.SphereGeometry(7.5, 20, 14),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: dimmed ? 0.06 : 0.22, depthWrite: false }),
      ),
    );
  }
  if (tone === "selected" || tone === "critical") {
    // A cage as well as a colour, so the mark survives colour blindness.
    group.add(
      new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(node.kind === "network" ? 13 : 11)),
        new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.7 }),
      ),
    );
  }
  const label = new SpriteText(node.label, 5.5, dimmed ? withAlpha(INFERNO.ivory, 0.35) : INFERNO.ivory);
  label.fontFace = "IBM Plex Mono";
  label.fontSize = 48;
  label.material.depthWrite = false;
  label.position.set(0, -15, 0);
  group.add(label);
  return group;
}

const TopologyCanvas3D = forwardRef<CanvasHandle, Props>(function TopologyCanvas3D(
  { graph, selection, emphasis, onSelect, onUnavailable },
  ref,
) {
  const [container, size] = useSize<HTMLDivElement>();
  const engine = useRef<ForceGraphMethods<Node3D, Link3D>>();
  const placed = useRef(new Map<string, Node3D>());
  const hasFitted = useRef(false);
  const moveMs = prefersReducedMotion() ? 0 : 500;

  // The engine writes positions onto the objects it is given. Reusing them by
  // id keeps the layout still when a refresh only changes recorded state.
  const data = useMemo(() => {
    const nodes = graph.nodes.map((node) => Object.assign(placed.current.get(node.id) ?? {}, node));
    placed.current = new Map(nodes.map((node) => [node.id, node]));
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
          ? new THREE.Vector3(node.x, node.y, node.z)
          : link?.__curve?.getPoint(0.5) ?? linkMidpoint(link);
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
    fg.d3Force("charge")?.strength(-160);
    fg.d3Force("link")?.distance((link: Link3D) => (link.kind === "tunnel" ? 80 : 45));
    const canvas = fg.renderer().domElement;
    canvas.addEventListener("webglcontextlost", onUnavailable);
    return () => canvas.removeEventListener("webglcontextlost", onUnavailable);
  }, [onUnavailable]);

  useEffect(() => {
    exposeForE2E((id) => {
      const fg = engine.current;
      const node = placed.current.get(id);
      const link = data.links.find((item) => item.id === id);
      const point = node ?? link?.__curve?.getPoint(0.5) ?? linkMidpoint(link);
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

  const nodeThreeObject = useCallback(
    (node: Node3D) => buildNode(node, toneOf(node, selection, emphasis)),
    [selection, emphasis],
  );
  const tone = useCallback(
    (link: Link3D) => toneOf(link, selection, emphasis),
    [selection, emphasis],
  );
  const linkColor = useCallback(
    (link: Link3D) => {
      const current = tone(link);
      const base = link.state ? STATE_COLOR[link.state] : INFERNO.blood;
      return TONE_COLOR[current] ?? (current === "dimmed" ? dim(base) : base);
    },
    [tone],
  );
  const linkWidth = useCallback(
    (link: Link3D) => {
      const current = tone(link);
      if (current === "selected") return 2.6;
      if (current === "highlighted" || current === "critical") return 1.8;
      return link.kind === "tunnel" ? 1 : 0.4;
    },
    [tone],
  );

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
        cooldownTicks={prefersReducedMotion() ? 0 : 90}
        nodeThreeObject={nodeThreeObject}
        nodeLabel={(node) => escapeHtml(node.label)}
        linkLabel={(link) => escapeHtml(link.state ? `${link.label}, ${link.state}` : link.label)}
        linkColor={linkColor}
        linkWidth={linkWidth}
        linkOpacity={0.9}
        linkCurvature={(link) => curveOf(link).curvature}
        linkCurveRotation={(link) => curveOf(link).rotation}
        linkDirectionalArrowLength={(link) => (link.kind === "tunnel" ? 5 : 0)}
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

function linkMidpoint(link: Link3D | undefined): THREE.Vector3 | null {
  if (!link || typeof link.source === "string" || typeof link.target === "string") return null;
  const at = (node: Node3D) => new THREE.Vector3(node.x, node.y, node.z);
  return at(link.source).add(at(link.target)).divideScalar(2);
}

export default TopologyCanvas3D;
