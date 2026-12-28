import cytoscape, { type Core, type EdgeSingular, type ElementDefinition, type StylesheetJson } from "cytoscape";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { Tone } from "../graph/emphasis";
import type { EntityRef } from "../graph/model";
import { exposeForE2E, markSettledForE2E, prefersReducedMotion, type CanvasHandle } from "./canvas";
import { confusion, type Point } from "./clarity";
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
  /** Fixed position. Without one, the force layout places the node. */
  position?: { x: number; y: number };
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
}

const STYLE: StylesheetJson = [
  {
    selector: "node",
    style: {
      label: "data(label)",
      shape: "data(shape)" as never,
      width: "data(width)",
      height: "data(height)",
      "background-color": "data(fill)",
      "border-width": 2,
      "border-color": "data(color)",
      color: INFERNO.ivory,
      "font-family": "IBM Plex Mono",
      "font-size": 11,
      "line-height": 1.35,
      "text-valign": "bottom",
      "text-margin-y": 6,
      "text-wrap": "wrap",
      "text-outline-color": INFERNO.void,
      "text-outline-width": 2,
    },
  },
  { selector: "node[?boxed]", style: { "text-valign": "center", "text-margin-y": 0, "text-outline-width": 0 } },
  { selector: "node[?double]", style: { "border-style": "double", "border-width": 6 } },
  { selector: "node[?broken]", style: { "border-style": "dashed", "border-width": 2 } },
  {
    selector: "edge",
    style: {
      // Bezier spreads parallel edges, so each stays separately clickable.
      "curve-style": "bezier",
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
  { selector: "node[tone = 'selected']", style: { "border-width": 5, "background-color": INFERNO.blood } },
  { selector: "edge[tone = 'highlighted'], edge[tone = 'critical']", style: { width: 4 } },
  { selector: "edge[tone = 'selected']", style: { width: 6, label: "data(label)", "z-index": 10 } },
];

function definitions(nodes: CanvasNode[], edges: CanvasEdge[]): ElementDefinition[] {
  return [
    ...nodes.map(({ position, size, color, ...node }): ElementDefinition => ({
      group: "nodes",
      data: { fill: INFERNO.surface, ...node, ...size, color: TONE_COLOR[node.tone] ?? color },
      position: position && { ...position },
    })),
    ...edges.map(({ color, ...edge }): ElementDefinition => ({
      group: "edges",
      data: { ...edge, color: TONE_COLOR[edge.tone] ?? color },
    })),
  ];
}

/**
 * Places nodes by force. A first layout is tried from several starting rings and
 * the clearest result kept. The starts are fixed, so the same data always gives
 * the same picture. Later additions settle in from where everything already is.
 */
function arrange(cy: Core, fromScratch: boolean) {
  const settle = () =>
    cy
      .layout({
        name: "cose",
        animate: false,
        randomize: false,
        fit: false,
        nodeRepulsion: () => 90_000,
        idealEdgeLength: () => 110,
        // Every link pulls its ends together, so a parallel bundle would be the
        // shortest gap on the page. Weakening each one leaves it room to fan out.
        edgeElasticity: (edge) => 32 * edge.parallelEdges().length ** 3,
        nodeOverlap: 30,
        componentSpacing: 90,
      })
      .run();
  if (!fromScratch) {
    settle();
    return;
  }

  const count = cy.nodes().length;
  const radius = 60 * Math.sqrt(count);
  const links = cy.edges().map((edge) => ({ source: edge.source().id(), target: edge.target().id() }));
  let best: { score: number; positions: Map<string, Point> } | undefined;
  for (let attempt = 0; attempt < (count > 60 ? 1 : 8); attempt++) {
    cy.nodes().positions((_, index) => {
      const angle = (2 * Math.PI * index * (attempt + 1)) / count;
      const distance = radius * (0.6 + (0.8 * index) / count);
      return { x: distance * Math.cos(angle), y: distance * Math.sin(angle) };
    });
    settle();
    const positions = new Map(cy.nodes().map((node) => [node.id(), { ...node.position() }]));
    const score = confusion(positions, links);
    if (!best || score < best.score) best = { score, positions };
    if (score === 0) break;
  }
  cy.nodes().positions((node) => best!.positions.get(node.id())!);
}

/** Shows everything, without blowing a small graph up to fill the page. */
function fitAll(cy: Core) {
  cy.fit(undefined, 60);
  if (cy.zoom() > 1.4) {
    cy.zoom(1.4);
    cy.center();
  }
}

const GraphCanvas2D = forwardRef<CanvasHandle, Props>(function GraphCanvas2D(
  { nodes, edges, onSelect, label },
  ref,
) {
  const container = useRef<HTMLDivElement>(null);
  const core = useRef<Core>();
  /** True once someone has moved the view, which is then theirs to keep. */
  const moved = useRef(false);
  const select = useRef(onSelect);
  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const cy = cytoscape({
      container: container.current,
      style: STYLE,
      minZoom: 0.1,
      maxZoom: 4,
      boxSelectionEnabled: false,
      autounselectify: true,
    });
    cy.on("tap", (event) => {
      select.current(event.target === cy ? null : (event.target.data("ref") as EntityRef | null));
    });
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
      cy.destroy();
      core.current = undefined;
    };
  }, []);

  useEffect(() => {
    const cy = core.current;
    if (!cy) return;
    const next = definitions(nodes, edges);
    const ids = new Set(next.map((element) => element.data.id));
    const wasEmpty = cy.elements().empty();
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
    if (nodes.some((node) => !node.position)) arrange(cy, wasEmpty);
    if (!moved.current) fitAll(cy);
    markSettledForE2E(true);
  }, [nodes, edges]);

  useImperativeHandle(ref, () => {
    const duration = prefersReducedMotion() ? 0 : 300;
    return {
      fit() {
        moved.current = false;
        core.current?.animate({ fit: { eles: core.current.elements(), padding: 60 } }, { duration });
      },
      zoomBy(factor) {
        const cy = core.current;
        if (!cy) return;
        moved.current = true;
        cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
      },
      focus(elementId) {
        const cy = core.current;
        const element = cy?.getElementById(elementId);
        if (!cy || !element?.nonempty()) return;
        moved.current = true;
        cy.animate({ center: { eles: element } }, { duration });
      },
    };
  }, []);

  return (
    <div
      ref={container}
      className="absolute inset-0"
      role="img"
      aria-label={label}
      data-testid="graph-2d"
    />
  );
});

export default GraphCanvas2D;
