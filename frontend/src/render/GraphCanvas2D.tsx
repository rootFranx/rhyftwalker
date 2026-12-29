import cytoscape, { type CollectionReturnValue, type Core, type EdgeSingular, type ElementDefinition, type StylesheetJson } from "cytoscape";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type ReactNode } from "react";
import type { Tone } from "../graph/emphasis";
import type { EntityRef } from "../graph/model";
import { exposeForE2E, markSettledForE2E, prefersReducedMotion, type CanvasHandle } from "./canvas";
import { HoverCard } from "./HoverCard";
import { LabelLayer, labelSize, type Body, type Label } from "./labels";
import { INFERNO, TONE_COLOR } from "./palette";

export interface CanvasNode {
  id: string;
  ref: EntityRef;
  label: string;
  tone: Tone;
  color: string;
  shape: "diamond" | "hexagon" | "rectangle" | "ellipse" | "triangle" | "round-rectangle";
  size: { width: number; height: number };
  /** Solid for an accepted record, empty for one nobody has vouched for. */
  fill?: string;
  /** Broken outline: no source sees it any longer. */
  broken?: boolean;
  /** Draws a second ring: a network inside the authorised scope. */
  double?: boolean;
  /** Puts the label inside the shape instead of beneath it. */
  boxed?: boolean;
  /** Written beneath the name. */
  detail?: string;
  /** Which names go first when there is no room for all. Lower is more important. */
  priority?: number;
  /** Put there by hand. */
  pinned?: boolean;
  /** The ground other nodes stand on: beneath everything, and no handle to drag by. */
  ground?: boolean;
  /** What moves along when this is dragged. */
  carries?: string[];
  position: { x: number; y: number };
}

export interface CanvasEdge {
  id: string;
  ref: EntityRef | null;
  source: string;
  target: string;
  label: string;
  tone: Tone;
  color: string;
  line: "solid" | "dashed" | "dotted";
  directed: boolean;
}

interface Props {
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  onSelect: (ref: EntityRef | null) => void;
  label: string;
  /** Lets nodes be dragged, and says where one was put. */
  onMove?: (id: string, position: { x: number; y: number }) => void;
  /** What to say about something the pointer rests on. */
  describe?: (id: string) => ReactNode;
}

/** From this many elements on, links are left out while the view is being moved. */
const MANY = 700;

const STYLE: StylesheetJson = [
  {
    selector: "node",
    style: {
      shape: "data(shape)" as never,
      "z-index-compare": "manual",
      "z-index": 5,
      width: "data(width)",
      height: "data(height)",
      "background-color": "data(fill)",
      "border-width": 2,
      "border-color": "data(color)",
      color: INFERNO.ivory,
      "font-family": "IBM Plex Mono",
      "font-size": 11,
      "line-height": 1.35,
      "text-wrap": "wrap",
    },
  },
  // Other names lie over the canvas, where they keep their size and make room for each other.
  { selector: "node[?boxed]", style: { label: "data(label)", "text-valign": "center" } },
  { selector: "node[?ground]", style: { "z-index": 0, "border-width": 1.5 } },
  { selector: "node[?double]", style: { "border-style": "double", "border-width": 6 } },
  { selector: "node[?broken]", style: { "border-style": "dashed", "border-width": 2 } },
  {
    selector: "edge",
    style: {
      // Bezier spreads parallel edges, so each stays separately clickable.
      "curve-style": "bezier",
      "z-index-compare": "manual",
      "z-index": 2,
      "control-point-step-size": 46,
      width: 2,
      "line-color": "data(color)",
      "line-style": "data(line)" as never,
      "target-arrow-color": "data(color)",
      "arrow-scale": 1.1,
      color: INFERNO.ivory,
      "font-family": "IBM Plex Mono",
      "font-size": 10,
      "text-outline-color": INFERNO.void,
      "text-outline-width": 3,
    },
  },
  { selector: "edge[?directed]", style: { "target-arrow-shape": "triangle" } },
  { selector: "[tone = 'dimmed']", style: { opacity: 0.3 } },
  { selector: "node[tone = 'critical']", style: { "border-width": 5 } },
  { selector: "node[tone = 'selected']", style: { "border-width": 4, "background-color": INFERNO.blood } },
  { selector: "edge[tone = 'highlighted'], edge[tone = 'critical']", style: { width: 4 } },
  { selector: "edge[tone = 'selected']", style: { width: 6, label: "data(label)", "z-index": 4 } },
];

function definitions(nodes: CanvasNode[], edges: CanvasEdge[], movable: boolean): ElementDefinition[] {
  return [
    ...nodes.map(({ position, size, color, ...node }): ElementDefinition => ({
      group: "nodes",
      data: { fill: INFERNO.surface, ...node, ...size, color: TONE_COLOR[node.tone] ?? color },
      position: { ...position },
      grabbable: movable && !node.ground,
      // Dragging the ground moves the view, as dragging the background does.
      pannable: Boolean(node.ground),
    })),
    ...edges.map(({ color, ...edge }): ElementDefinition => ({
      group: "edges",
      data: { ...edge, color: TONE_COLOR[edge.tone] ?? color },
    })),
  ];
}

/** Room for the controls and the legend that lie over the canvas. */
const INSET = { top: 70, bottom: 120, side: 70 };

/** Where to look from to see these, without blowing a few of them up to fill the page. */
function viewOf(cy: Core, elements: CollectionReturnValue) {
  const box = elements.boundingBox();
  const [width, height] = [cy.width() - 2 * INSET.side, cy.height() - INSET.top - INSET.bottom];
  const zoom = Math.max(0.05, Math.min(1.4, width / Math.max(box.w, 1), height / Math.max(box.h, 1)));
  return {
    zoom,
    pan: {
      x: cy.width() / 2 - (zoom * (box.x1 + box.x2)) / 2,
      y: INSET.top + height / 2 - (zoom * (box.y1 + box.y2)) / 2,
    },
  };
}
const fitAll = (cy: Core) => cy.viewport(viewOf(cy, cy.elements()));

const GraphCanvas2D = forwardRef<CanvasHandle, Props>(function GraphCanvas2D(
  { nodes, edges, onSelect, label, onMove, describe },
  ref,
) {
  const container = useRef<HTMLDivElement>(null);
  const core = useRef<Core>();
  /** True once someone has moved the view, which is then theirs to keep. */
  const moved = useRef(false);
  const latest = useRef({ onSelect, onMove });
  latest.current = { onSelect, onMove };
  const movable = Boolean(onMove);
  const [hover, setHover] = useState<{ id: string; x: number; y: number; width: number; height: number } | null>(null);
  const hovered = useRef<string | null>(null);
  const many = useRef(nodes.length + edges.length > MANY);

  useEffect(() => {
    const cy = cytoscape({
      container: container.current,
      style: STYLE,
      minZoom: 0.05,
      maxZoom: 4,
      boxSelectionEnabled: false,
      autounselectify: true,
      hideEdgesOnViewport: many.current,
    });
    const labels = new LabelLayer(container.current!);
    let frame = 0;
    const write = () => {
      frame = 0;
      const zoom = cy.zoom();
      const names: Label[] = [];
      const bodies: Body[] = [];
      cy.nodes().forEach((node) => {
        const { boxed, label: name, detail: more, tone, priority = 10, pinned, ground, id } = node.data() as CanvasNode;
        if (boxed || !name) return;
        const at = node.renderedPosition();
        const half = node.renderedHeight() / 2;
        if (!ground && half > 5) bodies.push({ id, x: at.x - half * 0.8, y: at.y - half * 0.8, width: half * 1.6, height: half * 1.6 });
        const marked = id === hovered.current || (tone !== "normal" && tone !== "dimmed");
        // Too small to be told from its neighbours.
        if (!marked && half < 5) return;
        if (at.x < -80 || at.x > cy.width() + 80 || at.y + half < -20 || at.y + half > cy.height() + 20) return;
        const detail = more && (marked || ground || zoom > 0.75) ? more : "";
        const size = labelSize(name, detail, pinned);
        names.push({
          id, name, detail, pinned, kind: ground ? "network" : "host", dim: tone === "dimmed",
          ...size, x: at.x - size.width / 2, y: at.y + half + 4, priority: priority - (id === hovered.current ? 5 : 0),
        });
      });
      labels.draw(names, bodies);
    };
    const later = () => {
      if (!frame) frame = requestAnimationFrame(write);
    };
    cy.on("viewport resize add remove data position", later);
    cy.on("tap", (event) => {
      latest.current.onSelect(event.target === cy ? null : (event.target.data("ref") as EntityRef | null));
    });
    cy.on("mousemove", (event) => {
      const id = event.target === cy ? null : (event.target.id() as string);
      if (id === null && hovered.current === null) return;
      hovered.current = id;
      setHover(id === null ? null : { id, x: event.renderedPosition.x, y: event.renderedPosition.y, width: cy.width(), height: cy.height() });
      later();
    });
    const leave = () => {
      hovered.current = null;
      setHover(null);
      later();
    };
    container.current!.addEventListener("mouseleave", leave);
    cy.on("grab", leave);
    let held: { x: number; y: number } | null = null;
    cy.on("grab", "node", (event) => {
      held = { ...event.target.position() };
    });
    cy.on("drag", "node", (event) => {
      const at = event.target.position() as { x: number; y: number };
      const by = { x: at.x - held!.x, y: at.y - held!.y };
      held = { ...at };
      for (const id of (event.target.data("carries") as string[] | undefined) ?? []) cy.getElementById(id).shift(by);
    });
    cy.on("dragfree", "node", (event) => latest.current.onMove?.(event.target.id(), { ...event.target.position() }));
    cy.on("scrollzoom dragpan pinchzoom", () => {
      moved.current = true;
    });
    // Opening a side panel narrows the canvas, which would otherwise crop the graph.
    let size = { width: cy.width(), height: cy.height() };
    cy.on("resize", () => {
      const next = { width: cy.width(), height: cy.height() };
      if (moved.current) cy.panBy({ x: (next.width - size.width) / 2, y: (next.height - size.height) / 2 });
      else fitAll(cy);
      size = next;
    });
    core.current = cy;
    exposeForE2E((id) => {
      const element = cy.getElementById(id);
      if (element.empty()) return null;
      const point = element.isNode()
        ? element.renderedPosition()
        : (element as unknown as EdgeSingular).renderedMidpoint();
      const box = container.current!.getBoundingClientRect();
      return { x: box.left + point.x, y: box.top + point.y };
    });
    return () => {
      cancelAnimationFrame(frame);
      labels.dispose();
      cy.destroy();
      core.current = undefined;
    };
  }, []);

  useEffect(() => {
    const cy = core.current;
    if (!cy) return;
    const next = definitions(nodes, edges, movable);
    const ids = new Set(next.map((element) => element.data.id));
    let structureChanged = false;

    cy.batch(() => {
      const gone = cy.elements().filter((element) => !ids.has(element.id()));
      structureChanged = gone.nonempty();
      gone.remove();
      for (const element of next) {
        const existing = cy.getElementById(element.data.id!);
        if (existing.empty()) {
          cy.add(element);
          structureChanged = true;
          continue;
        }
        const { source, target, ...data } = element.data;
        existing.data(data);
        if (existing.isEdge() && (existing.data("source") !== source || existing.data("target") !== target)) {
          existing.move({ source, target });
        }
        if (element.position) existing.position(element.position);
      }
    });

    // A state change recolours in place; only new or removed objects move things.
    if (!structureChanged) return;
    if (!moved.current) fitAll(cy);
    markSettledForE2E(true);
  }, [nodes, edges, movable]);

  useImperativeHandle(ref, () => {
    const duration = prefersReducedMotion() ? 0 : 300;
    return {
      fit() {
        moved.current = false;
        if (core.current) core.current.animate(viewOf(core.current, core.current.elements()), { duration });
      },
      zoomBy(factor) {
        const cy = core.current;
        if (!cy) return;
        moved.current = true;
        cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
      },
      focus(elementIds) {
        const cy = core.current;
        const elements = cy?.elements().filter((element) => elementIds.includes(element.id()));
        if (!cy || !elements?.nonempty()) return;
        moved.current = true;
        cy.animate(viewOf(cy, elements), { duration });
      },
      show(elementIds) {
        const cy = core.current;
        const elements = cy?.elements().filter((element) => elementIds.includes(element.id()));
        if (!cy || !elements?.nonempty()) return;
        const { x1, x2, y1, y2 } = elements.renderedBoundingBox();
        if (x1 < 0 || y1 < 0 || x2 > cy.width() || y2 > cy.height()) this.focus(elementIds);
      },
    };
  }, []);

  const card = hover && describe?.(hover.id);
  return (
    <div className="absolute inset-0 overflow-hidden" data-testid="graph-2d">
      <div ref={container} className="absolute inset-0" role="img" aria-label={label} />
      {card && <HoverCard {...hover}>{card}</HoverCard>}
    </div>
  );
});

export default GraphCanvas2D;
