import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import type { TunnelState } from "../api/types";
import type { Leg, Tone } from "../graph/emphasis";
import type { Layout } from "../graph/layout";
import type { EntityRef, GraphLink, GraphNode, InfrastructureGraph } from "../graph/model";
import { middleOfCurve } from "./curve";
import { LabelLayer, labelSize, type Body, type Label } from "./labels";
import { labelOf, labelPriority } from "./naming";
import { INFERNO, STATE_COLOR, TONE_COLOR } from "./palette";

export interface CameraState {
  position: [number, number, number];
  target: [number, number, number];
}

export interface SceneEvents {
  onSelect(ref: EntityRef | null): void;
  /** The pointer rests on something, or on nothing any more. Pixels from the top left of the canvas. */
  onHover(id: string | null, x: number, y: number): void;
  /** Something was dragged to a new place. For a host on a network, counted from the middle of it. */
  onMove(id: string, x: number, z: number): void;
  /** Null while it is where a view first opens, so that it opens fitted to what is there by then. */
  onCamera(camera: CameraState | null): void;
  /** The GPU context is gone. */
  onLost(): void;
}

/** From where the topology is first looked at: in front, from above, with the operator on the left. */
export const OPENING = new THREE.Vector3(0, 0.95, 1).normalize();
const ABOVE = new THREE.Vector3(0, 1, 0.001).normalize();
const UP = new THREE.Vector3(0, 1, 0);

/** Above this, things jump to a new place instead of travelling there. */
const TRAVEL_LIMIT = 1500;
const TRAVEL_MS = 650;
/** Above this, the thinnest lines are drawn the cheap way. */
const LEAN = 400;
const CLICK_PX = 5;

const color = (hex: string, strength = 1) => new THREE.Color(hex).multiplyScalar(strength);
const ease = (t: number) => 1 - (1 - t) ** 3;
const glide = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

type Shape = "operator" | "pivot" | "target" | "unknown" | "listener";
const SHAPES: Record<Shape, { solid: THREE.BufferGeometry; size: number; lift: number }> = {
  operator: { solid: new THREE.OctahedronGeometry(8.5), size: 8.5, lift: 9 },
  pivot: { solid: new THREE.CylinderGeometry(8.2, 8.2, 6, 6), size: 8, lift: 3.6 },
  target: { solid: new THREE.BoxGeometry(8.5, 8.5, 8.5), size: 6, lift: 4.75 },
  unknown: { solid: new THREE.IcosahedronGeometry(4.6), size: 4.6, lift: 4.8 },
  listener: { solid: new THREE.ConeGeometry(3.2, 6, 4), size: 3.2, lift: 3.4 },
};
const shapeOf = (node: GraphNode): Shape => (node.kind === "listener" ? "listener" : (node.role ?? "unknown"));

/** Edges as point pairs, whole and as dashes. */
const EDGES = Object.fromEntries(
  Object.entries(SHAPES).map(([shape, { solid }]) => {
    const whole = [...(new THREE.EdgesGeometry(solid).getAttribute("position").array as Float32Array)];
    const broken: number[] = [];
    for (let i = 0; i < whole.length; i += 6) {
      const at = (t: number) => [0, 1, 2].map((k) => whole[i + k] + (whole[i + 3 + k] - whole[i + k]) * t);
      for (const [from, to] of [[0, 0.22], [0.39, 0.61], [0.78, 1]]) broken.push(...at(from), ...at(to));
    }
    return [shape, { whole, broken }];
  }),
) as Record<Shape, { whole: number[]; broken: number[] }>;

const DISC = new THREE.CylinderGeometry(1, 1, 1, 72);
const HUB = new THREE.CylinderGeometry(3.4, 3.4, 0.9, 32);
const FLOOR = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
const PORT = new THREE.OctahedronGeometry(1.5);
const ARROW = new THREE.ConeGeometry(2.1, 6.5, 10);

type Style = "solid" | "dashed" | "dotted";
const DASH: Record<Style, [number, number]> = { solid: [1, 0], dashed: [5, 3.6], dotted: [1.5, 2.8] };
const STYLE_OF: Record<TunnelState, Style> = { connected: "solid", reachable: "solid", unknown: "dashed", disconnected: "dotted" };

interface Strand {
  link: GraphLink;
  tone: Tone;
  color: THREE.Color;
  /** What it looked like before its state changed, until the new colour has run along it. */
  was: THREE.Color | null;
  width: number;
  style: Style;
  points: THREE.Vector3[];
}

/** One draw call for every line of the same width and pattern. */
class Lines {
  private readonly parts = new Map<string, { object: LineSegments2; positions: number[]; colors: number[] }>();
  /** Lines the GPU draws by itself, a pixel wide. Lines with a width cost many times as much. */
  private readonly thin = {
    object: new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ vertexColors: true })),
    positions: [] as number[],
    colors: [] as number[],
  };
  /** Set for a large graph, where the thinnest lines are drawn that way. */
  lean = false;

  constructor(
    private readonly scene: THREE.Scene,
    private readonly resolution: THREE.Vector2,
  ) {
    this.thin.object.frustumCulled = false;
    scene.add(this.thin.object);
  }

  begin() {
    [this.thin.positions, this.thin.colors] = [[], []];
    for (const part of this.parts.values()) [part.positions, part.colors] = [[], []];
  }
  private part(width: number, style: Style) {
    const key = `${width}|${style}`;
    let part = this.parts.get(key);
    if (!part) {
      const [dashSize, gapSize] = DASH[style];
      const material = new LineMaterial({ linewidth: width, vertexColors: true, dashed: style !== "solid", dashSize, gapSize, resolution: this.resolution });
      const object = new LineSegments2(new LineSegmentsGeometry(), material);
      object.frustumCulled = false;
      object.renderOrder = width;
      this.scene.add(object);
      part = { object, positions: [], colors: [] };
      this.parts.set(key, part);
    }
    return part;
  }
  add(points: THREE.Vector3[], tint: (index: number) => THREE.Color, width: number, style: Style) {
    const { positions, colors } = this.lean && width < 1.5 && style === "solid" ? this.thin : this.part(width, style);
    for (let i = 1; i < points.length; i++) {
      const [a, b, c] = [points[i - 1], points[i], tint(i - 1)];
      positions.push(a.x, a.y, a.z, b.x, b.y, b.z);
      colors.push(c.r, c.g, c.b, c.r, c.g, c.b);
    }
  }
  end() {
    this.thin.object.geometry.dispose();
    this.thin.object.visible = this.thin.positions.length > 0;
    this.thin.object.geometry = new THREE.BufferGeometry()
      .setAttribute("position", new THREE.Float32BufferAttribute(this.thin.positions, 3))
      .setAttribute("color", new THREE.Float32BufferAttribute(this.thin.colors, 3));
    for (const { object, positions, colors } of this.parts.values()) {
      object.visible = positions.length > 0;
      object.geometry.dispose();
      if (!object.visible) continue;
      const geometry = new LineSegmentsGeometry();
      geometry.setPositions(positions);
      geometry.setColors(colors);
      object.geometry = geometry;
      if ((object.material as LineMaterial).dashed) object.computeLineDistances();
    }
  }
  dispose() {
    this.thin.object.geometry.dispose();
    this.thin.object.material.dispose();
    for (const { object } of this.parts.values()) {
      object.geometry.dispose();
      (object.material as LineMaterial).dispose();
    }
  }
}

function signTexture(text: string, hex: string): THREE.Texture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const context = canvas.getContext("2d")!;
  context.fillStyle = INFERNO.void;
  context.beginPath();
  context.arc(32, 32, 26, 0, 7);
  context.fill();
  context.fillStyle = hex;
  context.font = '600 46px "IBM Plex Mono", monospace';
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillText(text, 32, 34);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/** Darker towards the edge, so a network reads as a surface that things stand on. */
function plateTexture(): THREE.Texture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 256;
  const context = canvas.getContext("2d")!;
  const gradient = context.createRadialGradient(128, 128, 0, 128, 128, 128);
  gradient.addColorStop(0, "#2A060C");
  gradient.addColorStop(1, "#110205");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 256, 256);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/**
 * Draws the infrastructure and lets an operator move around in it.
 *
 * It draws a frame when something changed and none otherwise. Nothing moves by
 * itself, with one exception that says something: a ring that breathes marks
 * what has an alert nobody has acknowledged. Every other motion answers a
 * change in the record or something the operator did, and then ends.
 */
export class TopologyScene {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private readonly camera = new THREE.PerspectiveCamera(38, 1, 1, 60_000);
  private readonly controls: OrbitControls;
  private readonly resolution = new THREE.Vector2(1, 1);
  private readonly lines: Lines;
  private readonly labels: LabelLayer;
  private readonly signs = new Map<string, THREE.SpriteMaterial>();
  private readonly solid = new THREE.MeshLambertMaterial({ flatShading: true });
  private readonly flat = new THREE.MeshBasicMaterial();
  private readonly floor = new THREE.MeshBasicMaterial({ color: "#0B0203", depthWrite: false });
  private readonly surface = new THREE.MeshBasicMaterial({ map: plateTexture() });
  /** Replaced whenever the graph or its look changes. */
  private drawn = new THREE.Group();
  private readonly alarmRings = new THREE.Group();

  private graph: InfrastructureGraph = { nodes: [], links: [] };
  private nodeById = new Map<string, GraphNode>();
  private linkById = new Map<string, Strand>();
  private layout: Layout = { places: new Map(), radius: new Map(), homes: new Map(), tiers: [] };
  private readonly now = new Map<string, THREE.Vector3>();
  private grown = new Map<string, number>();
  private strands: Strand[] = [];
  private toneOf: (item: GraphNode | GraphLink) => Tone = () => "normal";
  private pinned = new Set<string>();
  private alarms = new Set<string>();
  private meshes: { mesh: THREE.InstancedMesh; ids: string[]; matrix(id: string, into: THREE.Matrix4): void }[] = [];

  private readonly motions = new Set<(now: number) => boolean>();
  private stopTravel: (() => void) | null = null;
  private stopFlight: (() => void) | null = null;
  private frame = 0;
  private hovered: string | null = null;
  private press: { x: number; y: number; id: string | null; moves: string[]; from: THREE.Vector3 | null; dragging: boolean } | null = null;
  private cameraTimer = 0;
  private lastCamera = "";
  /** Everything is in view because the scene put it there, and nobody has moved since. */
  private untouched = false;
  private atOpening = false;
  /** What was asked to be seen, until someone looks elsewhere. */
  private watched: string[] = [];
  private gone = false;

  constructor(
    container: HTMLElement,
    private readonly events: SceneEvents,
    private readonly still: boolean,
  ) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor(INFERNO.void);
    const canvas = this.renderer.domElement;
    canvas.className = "block touch-none";
    container.append(canvas);
    this.labels = new LabelLayer(container);

    this.lines = new Lines(this.scene, this.resolution);
    this.scene.add(new THREE.HemisphereLight("#FFF3E4", "#2A0508", 2.2));
    const lamp = new THREE.DirectionalLight("#FFE9D0", 2.4);
    lamp.position.set(-0.6, 1.4, 0.9);
    this.scene.add(lamp, this.drawn, this.alarmRings);

    canvas.addEventListener("pointerdown", this.onDown);
    canvas.addEventListener("pointermove", this.onPointer);
    canvas.addEventListener("pointerup", this.onUp);
    canvas.addEventListener("pointercancel", this.onCancel);
    canvas.addEventListener("pointerleave", this.onLeave);
    canvas.addEventListener("webglcontextlost", this.onLost);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = !this.still;
    this.controls.dampingFactor = 0.12;
    this.controls.zoomToCursor = true;
    this.controls.screenSpacePanning = false;
    this.controls.maxPolarAngle = Math.PI * 0.47;
    this.controls.minDistance = 40;
    this.controls.addEventListener("start", () => {
      this.stopFlight?.();
      this.untouched = this.atOpening = false;
      this.watched = [];
    });
    this.controls.addEventListener("change", () => {
      this.invalidate();
      // The end of a glide goes on for a while without moving anything visibly.
      const state = JSON.stringify(this.cameraState());
      if (state === this.lastCamera) return;
      this.lastCamera = state;
      window.clearTimeout(this.cameraTimer);
      this.cameraTimer = window.setTimeout(this.tellCamera, 250);
    });
  }

  private readonly tellCamera = () => {
    window.clearTimeout(this.cameraTimer);
    this.cameraTimer = 0;
    this.events.onCamera(this.atOpening ? null : this.cameraState());
  };

  dispose() {
    // Leaving while it still glides must not lose where it was turned to.
    if (this.cameraTimer) this.tellCamera();
    this.gone = true;
    cancelAnimationFrame(this.frame);
    this.motions.clear();
    this.controls.dispose();
    this.clearDrawn();
    this.lines.dispose();
    for (const sign of this.signs.values()) {
      sign.map?.dispose();
      sign.dispose();
    }
    this.surface.map?.dispose();
    for (const material of [this.solid, this.flat, this.floor, this.surface]) material.dispose();
    this.renderer.domElement.removeEventListener("webglcontextlost", this.onLost);
    // Shapes outlive this scene, and each renderer that drew one waits for it to be
    // disposed of. Without this none of them would ever be let go. They are sent to the
    // graphics card again when next drawn.
    for (const shared of SHARED) shared.dispose();
    this.renderer.dispose();
    // A browser allows about sixteen contexts and is slow to collect the unused ones.
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
    this.labels.dispose();
  }

  resize(width: number, height: number) {
    if (width === 0 || height === 0) return;
    this.renderer.setSize(width, height);
    this.resolution.set(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    // A side panel took room away. Someone who has not looked elsewhere still wants to see it all.
    if (this.untouched) {
      const opening = this.atOpening;
      this.fit(undefined, undefined, true);
      // Still where it opened, only fitted to another size.
      this.atOpening = opening;
    } else if (this.watched.length) this.show(this.watched, true);
    // Drawn at once: resizing clears the canvas, and a frame later is a visible flash.
    this.draw();
  }

  // -- what is drawn ---------------------------------------------------------

  setData(graph: InfrastructureGraph, layout: Layout, pinned: Set<string>) {
    const first = this.now.size === 0;
    const before = new Map(this.strands.map((strand) => [strand.link.id, strand]));
    this.graph = graph;
    this.layout = layout;
    this.pinned = pinned;
    this.nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
    const from = new Map<string, THREE.Vector3>();
    const isNew = new Set<string>();
    for (const node of graph.nodes) {
      const place = layout.places.get(node.id)!;
      const known = this.now.get(node.id);
      if (!known) isNew.add(node.id);
      // What appears comes out of the network it is on.
      const origin = known ?? this.now.get(layout.homes.get(node.id) ?? "") ?? place;
      from.set(node.id, new THREE.Vector3(origin.x, origin.y, origin.z));
    }
    for (const id of [...this.now.keys()]) if (!this.nodeById.has(id)) this.now.delete(id);

    this.restyle(before);
    const recoloured = this.strands.some((strand) => strand.was);
    const moved = [...from].some(([id, at]) => at.distanceTo(layout.places.get(id) as THREE.Vector3) > 0.01);
    this.stopTravel?.();
    if (first || this.still || graph.nodes.length > TRAVEL_LIMIT || !(moved || recoloured || isNew.size)) {
      for (const [id, place] of layout.places) this.now.set(id, new THREE.Vector3(place.x, place.y, place.z));
      this.grown.clear();
      for (const strand of this.strands) strand.was = null;
      this.place(1);
      return;
    }
    for (const id of isNew) this.grown.set(id, 0);
    this.stopTravel = this.play(TRAVEL_MS, (t) => {
      const along = ease(t);
      for (const [id, at] of from) {
        const goal = layout.places.get(id)!;
        this.now.set(id, new THREE.Vector3(at.x + (goal.x - at.x) * along, at.y + (goal.y - at.y) * along, at.z + (goal.z - at.z) * along));
      }
      for (const id of isNew) this.grown.set(id, along);
      this.place(t);
    }, () => {
      this.grown.clear();
      for (const strand of this.strands) strand.was = null;
    });
  }

  setLook(toneOf: (item: GraphNode | GraphLink) => Tone, alarms: Set<string>) {
    this.toneOf = toneOf;
    this.alarms = alarms;
    this.restyle(new Map(this.strands.map((strand) => [strand.link.id, strand])), true);
    this.place(1);
    if (alarms.size && !this.still && !this.breathing) this.breathe();
  }

  /** Decides how everything looks and makes what is needed to draw it. Placing it is separate. */
  private restyle(before: Map<string, Strand>, onlyLook = false) {
    this.clearDrawn();
    const byShape = new Map<Shape, { ids: string[]; tints: THREE.Color[] }>();
    const plates: { ids: string[]; tints: THREE.Color[] } = { ids: [], tints: [] };
    const hubs: { ids: string[]; tints: THREE.Color[] } = { ids: [], tints: [] };
    for (const node of this.graph.nodes) {
      const tone = this.toneOf(node);
      const lit = TONE_COLOR[tone];
      const strength = tone === "dimmed" ? 0.22 : 1;
      if (node.kind === "network") {
        hubs.ids.push(node.id);
        hubs.tints.push(color(lit ?? INFERNO.crimson, (lit ? 1 : 0.55) * strength));
        // A network nobody has vouched for is only an outline.
        if (node.discovered) continue;
        plates.ids.push(node.id);
        plates.tints.push(new THREE.Color("#FFFFFF").multiplyScalar(tone === "dimmed" ? 0.35 : lit ? 1.7 : 1));
        continue;
      }
      const group = byShape.get(shapeOf(node)) ?? { ids: [], tints: [] };
      byShape.set(shapeOf(node), group);
      group.ids.push(node.id);
      const body = node.discovered ? 0 : node.stale ? 0.12 : node.role === "unknown" || node.kind === "listener" ? 0.22 : 0.42;
      group.tints.push(color(lit ?? INFERNO.ivory, (lit ? Math.max(body, 0.3) : body) * strength));
    }

    const instanced = (geometry: THREE.BufferGeometry, material: THREE.Material, ids: string[], tints: THREE.Color[], matrix: (id: string, into: THREE.Matrix4) => void) => {
      if (ids.length === 0) return;
      const mesh = new THREE.InstancedMesh(geometry, material, ids.length);
      tints.forEach((tint, index) => mesh.setColorAt(index, tint));
      mesh.frustumCulled = false;
      this.drawn.add(mesh);
      this.meshes.push({ mesh, ids, matrix });
    };
    const size = new THREE.Vector3();
    const none = new THREE.Quaternion();
    const at = new THREE.Vector3();
    instanced(DISC, this.surface, plates.ids, plates.tints, (id, into) => {
      const radius = Math.max(0.01, this.radiusOf(id) * this.scaleOf(id));
      into.compose(at.copy(this.now.get(id)!).setY(this.now.get(id)!.y - 1.6), none, size.set(radius, 1.6, radius));
    });
    instanced(HUB, this.flat, hubs.ids, hubs.tints, (id, into) => {
      const scale = Math.max(0.01, this.scaleOf(id));
      into.compose(at.copy(this.now.get(id)!), none, size.set(scale, scale, scale));
    });
    for (const [shape, { ids, tints }] of byShape) {
      instanced(SHAPES[shape].solid, this.solid, ids, tints, (id, into) => {
        const scale = Math.max(0.01, this.scaleOf(id));
        into.compose(at.copy(this.now.get(id)!).setY(this.now.get(id)!.y + SHAPES[shape].lift * scale), none, size.set(scale, scale, scale));
      });
    }

    this.strands = this.graph.links.map((link) => {
      const tone = this.toneOf(link);
      const recorded = link.state ? STATE_COLOR[link.state] : link.kind === "route" ? INFERNO.ivory : INFERNO.blood;
      const strength = (link.kind === "route" ? 0.42 : link.kind === "membership" ? 1.15 : 1) * (link.stale ? 0.5 : 1);
      const lit = TONE_COLOR[tone];
      const tint = lit ? color(lit) : color(recorded, strength * (tone === "dimmed" ? 0.2 : 1));
      const width = tone === "selected" ? 5 : lit ? 4 : link.kind !== "tunnel" ? 1.2 : link.state === "connected" ? 2.8 : 2;
      const old = before.get(link.id);
      const was = old && link.state && old.link.state !== link.state ? old.color : onlyLook ? (old?.was ?? null) : null;
      return { link, tone, color: tint, was, width, style: link.state ? STYLE_OF[link.state] : link.kind === "route" ? "dotted" : "solid", points: [] };
    });
    this.linkById = new Map(this.strands.map((strand) => [strand.link.id, strand]));
    const directed = this.strands.filter(({ link }) => link.kind !== "membership");
    const ports = this.strands.filter(({ link }) => link.kind === "membership");
    const ahead = new THREE.Vector3();
    instanced(ARROW, this.flat, directed.map(({ link }) => link.id), directed.map((strand) => strand.color), (id, into) => {
      const { points, width } = this.linkById.get(id)!;
      if (points.length < 2) return into.makeScale(0, 0, 0);
      const middle = Math.round((points.length - 1) * 0.7);
      const [a, b] = [points[Math.max(0, middle - 1)], points[middle]];
      const scale = (this.linkById.get(id)!.link.kind === "route" ? 0.6 : 0.85) + width * 0.07;
      into.compose(b, new THREE.Quaternion().setFromUnitVectors(UP, ahead.subVectors(b, a).normalize()), size.set(scale, scale, scale));
    });
    instanced(PORT, this.flat, ports.map(({ link }) => link.id), ports.map(({ tone, link }) => color(TONE_COLOR[tone] ?? INFERNO.ivory, tone === "dimmed" ? 0.15 : TONE_COLOR[tone] ? 1 : link.discovered || link.stale ? 0.3 : 0.62)), (id, into) => {
      const port = this.portOf(this.linkById.get(id)!);
      if (port) into.makeTranslation(port);
      else into.makeScale(0, 0, 0);
    });
    for (const { link, tone } of directed) {
      if (link.state !== "disconnected" && link.state !== "unknown") continue;
      const sprite = new THREE.Sprite(this.sign(link.state, tone === "dimmed"));
      sprite.scale.setScalar(9);
      sprite.userData.link = link.id;
      this.drawn.add(sprite);
    }

    if (this.layout.tiers.length > 1) {
      for (const { left, right, y, back, front } of this.layout.tiers) {
        const floor = new THREE.Mesh(FLOOR, this.floor);
        floor.position.set((left + right) / 2, y - FLOOR_DROP - 0.3, (back + front) / 2);
        floor.scale.set(right - left, 1, front - back);
        // Beneath everything, also what leads down to the next step.
        floor.renderOrder = -1;
        this.drawn.add(floor);
      }
    }

    for (const ring of [...this.alarmRings.children]) this.alarmRings.remove(ring);
    for (const id of this.alarms) {
      if (!this.nodeById.has(id) && !this.linkById.has(id)) continue;
      const ring = new THREE.Mesh(ALARM_RING, ALARM_MATERIAL);
      ring.userData.id = id;
      this.alarmRings.add(ring);
    }
  }

  private clearDrawn() {
    for (const { mesh } of this.meshes) mesh.dispose();
    this.meshes = [];
    this.drawn.clear();
  }

  private sign(state: "disconnected" | "unknown", dimmed: boolean): THREE.SpriteMaterial {
    const key = `${state}|${dimmed}`;
    let material = this.signs.get(key);
    if (!material) {
      material = new THREE.SpriteMaterial({ map: signTexture(state === "unknown" ? "?" : "×", STATE_COLOR[state]), transparent: true, opacity: dimmed ? 0.6 : 1, depthWrite: false });
      this.signs.set(key, material);
    }
    return material;
  }

  private readonly scaleOf = (id: string) => this.grown.get(id) ?? 1;
  private readonly radiusOf = (id: string) => this.layout.radius.get(id) ?? 0;

  /** Where links meet a node: the middle of its body, or the hub of a network. */
  private anchor(id: string): THREE.Vector3 {
    const node = this.nodeById.get(id)!;
    const point = this.now.get(id)!.clone();
    point.y += node.kind === "network" ? 1 : SHAPES[shapeOf(node)].lift;
    return point;
  }

  /** The interface itself, drawn where the host meets its network. */
  private portOf({ link, points }: Strand): THREE.Vector3 | null {
    if (points.length < 2) return null;
    const [host, network] = [points[0], points.at(-1)!];
    const inside = this.layout.homes.get(link.source) === link.target;
    const length = host.distanceTo(network);
    return host.clone().lerp(network, inside ? Math.min(0.5, 11 / length) : 1);
  }

  private curve({ link }: Strand): THREE.Vector3[] {
    if (!this.now.has(link.source) || !this.now.has(link.target)) return [];
    const [a, b] = [this.anchor(link.source), this.anchor(link.target)];
    if (link.kind === "membership") {
      a.y = this.now.get(link.source)!.y + 0.6;
      b.y = this.now.get(link.target)!.y + 0.6;
      // From elsewhere it ends at the edge of the network, not across the hosts on it.
      if (this.layout.homes.get(link.source) !== link.target) {
        const out = new THREE.Vector3(a.x - b.x, 0, a.z - b.z);
        if (out.length() > this.radiusOf(link.target)) b.add(out.setLength(this.radiusOf(link.target)));
      }
      return [a, b];
    }
    const length = a.distanceTo(b);
    if (length < 0.1) return [];
    // Pulled twice as far as the curve is to go, which is what a quadratic curve needs.
    const pull = middleOfCurve(a, b, link).multiplyScalar(2).addScaledVector(a, -0.5).addScaledVector(b, -0.5);
    const steps = this.graph.links.length > 1200 ? 10 : 26;
    const whole = new THREE.QuadraticBezierCurve3(a, pull, b);
    const trim = (id: string) => {
      const node = this.nodeById.get(id)!;
      return Math.min(0.3, (node.kind === "network" ? 6 : SHAPES[shapeOf(node)].size + 1.5) / length);
    };
    const [start, end] = [trim(link.source), 1 - trim(link.target)];
    return Array.from({ length: steps + 1 }, (_, i) => whole.getPoint(start + ((end - start) * i) / steps));
  }

  /** Puts everything where it is now. `t` is how far a change of colour has run along its line. */
  private place(t: number) {
    const matrix = new THREE.Matrix4();
    for (const strand of this.strands) strand.points = this.curve(strand);
    for (const { mesh, ids, matrix: compute } of this.meshes) {
      ids.forEach((id, index) => {
        compute(id, matrix);
        mesh.setMatrixAt(index, matrix);
      });
      mesh.instanceMatrix.needsUpdate = true;
    }
    for (const child of this.drawn.children) {
      const id = child.userData.link as string | undefined;
      const points = id && this.linkById.get(id)?.points;
      if (points && points.length) child.position.copy(points[Math.round((points.length - 1) / 2)]);
    }

    this.lines.lean = this.graph.nodes.length > LEAN;
    this.lines.begin();
    for (const { points, color: tint, was, width, style } of this.strands) {
      this.lines.add(points, (index) => (was && index / points.length > t ? was : tint), width, style);
    }
    for (const node of this.graph.nodes) this.outline(node);
    for (const { left, right, y, back, front } of this.layout.tiers) {
      if (this.layout.tiers.length < 2) break;
      const corners = [[left, front], [right, front], [right, back], [left, back], [left, front]].map(([x, z]) => new THREE.Vector3(x, y - FLOOR_DROP, z));
      this.lines.add(corners, () => TIER_TINT, 1, "solid");
    }
    this.lines.end();
    this.placeAlarms(1);
    this.invalidate();
  }

  private outline(node: GraphNode) {
    const tone = this.toneOf(node);
    const lit = TONE_COLOR[tone];
    const strength = tone === "dimmed" ? 0.22 : 1;
    const at = this.now.get(node.id)!;
    const scale = this.scaleOf(node.id);
    const circle = (radius: number, y: number, tint: THREE.Color, width: number, style: Style, sides = 72) =>
      this.lines.add(
        Array.from({ length: sides + 1 }, (_, i) => new THREE.Vector3(at.x + radius * Math.cos((2 * Math.PI * i) / sides), at.y + y, at.z + radius * Math.sin((2 * Math.PI * i) / sides))),
        () => tint, width, style,
      );
    const mark = lit && (tone === "selected" || tone === "critical");
    if (node.kind === "network") {
      const radius = this.radiusOf(node.id) * scale;
      const tint = color(lit ?? INFERNO.crimson, (lit ? 1 : 0.72) * strength);
      const style: Style = node.stale ? "dashed" : node.discovered ? "dotted" : "solid";
      circle(radius, 0, tint, mark ? 3 : 1.6, style);
      if (node.inScope) circle(radius + 3.5, 0, tint, 1.2, style);
      // The hosts folded into it, as a stack.
      if (node.folded) for (const y of [4, 8, 12]) circle(radius * 0.74, y, tint, 1.6, "solid", 6);
      return;
    }
    const shape = shapeOf(node);
    const edges = EDGES[shape][node.stale ? "broken" : "whole"];
    const tint = color(lit ?? INFERNO.ivory, (lit ? 1 : node.role === "unknown" || node.kind === "listener" ? 0.55 : 0.95) * strength);
    const lift = SHAPES[shape].lift;
    const point = (i: number) => new THREE.Vector3(at.x + edges[i] * scale, at.y + (edges[i + 1] + lift) * scale, at.z + edges[i + 2] * scale);
    for (let i = 0; i < edges.length; i += 6) this.lines.add([point(i), point(i + 3)], () => tint, mark ? 2.4 : 1.2, "solid");
    // Your own machine, and what the others are counted from.
    if (node.role === "operator" && !lit) circle(13, 0.3, color(INFERNO.ember, strength), 2, "solid", 48);
    if (mark) {
      circle(13, 0.3, tint, 2.4, "solid", 48);
      circle(17, 0.3, tint, 1.2, tone === "critical" ? "dashed" : "solid", 48);
    }
  }

  // -- motion ----------------------------------------------------------------

  /** Runs `step` from 0 to 1. Returns what ends it early. */
  private play(duration: number, step: (t: number) => void, after?: () => void): () => void {
    const start = performance.now();
    const motion = (now: number) => {
      const t = Math.min(1, Math.max(0, (now - start) / duration));
      step(t);
      if (t < 1) return true;
      after?.();
      return false;
    };
    this.motions.add(motion);
    step(0);
    this.invalidate();
    return () => this.motions.delete(motion);
  }

  private breathing = false;
  private breathe() {
    this.breathing = true;
    this.motions.add((now) => {
      this.placeAlarms((Math.sin(now / 520) + 1) / 2);
      this.breathing = this.alarmRings.children.length > 0;
      return this.breathing;
    });
    this.invalidate();
  }

  private placeAlarms(breath: number) {
    for (const ring of this.alarmRings.children) {
      const point = this.middleOf(ring.userData.id as string);
      ring.visible = point !== null;
      if (!point) continue;
      ring.position.copy(point);
      const id = ring.userData.id as string;
      // Around the mark on a tunnel it faces the viewer. Around a place it lies on the ground.
      if (this.nodeById.has(id)) ring.rotation.set(-Math.PI / 2, 0, 0);
      else ring.quaternion.copy(this.camera.quaternion);
      const radius = this.linkById.has(id) ? 5.5 : (this.radiusOf(id) || 13) + 5;
      ring.scale.setScalar(radius + (this.linkById.has(id) ? 2.5 : 6) * breath);
    }
    ALARM_MATERIAL.opacity = 0.9 - 0.55 * breath;
  }

  /** A ring that opens around something that has just changed, once. */
  pulse(id: string, hex: string) {
    if (this.still) return;
    const material = new THREE.MeshBasicMaterial({ color: hex, transparent: true, side: THREE.DoubleSide, depthWrite: false });
    const ring = new THREE.Mesh(PULSE_RING, material);
    this.scene.add(ring);
    this.play(1000, (t) => {
      const point = this.middleOf(id);
      ring.visible = point !== null;
      if (point) ring.position.copy(point);
      ring.quaternion.copy(this.camera.quaternion);
      ring.scale.setScalar((this.radiusOf(id) || 9) + 34 * ease(t));
      material.opacity = 0.9 * (1 - t);
    }, () => {
      this.scene.remove(ring);
      material.dispose();
    });
  }

  private stopTrace: (() => void) | null = null;
  /** One marker walks a route from start to end, once, to show which way it runs. */
  trace(legs: Leg[]) {
    this.stopTrace?.();
    this.stopTrace = null;
    if (this.still || legs.length === 0) return;
    const material = new THREE.MeshBasicMaterial({ color: INFERNO.ivory });
    const marker = new THREE.Mesh(new THREE.SphereGeometry(3, 18, 12), material);
    this.scene.add(marker);
    const end = () => {
      this.scene.remove(marker);
      marker.geometry.dispose();
      material.dispose();
      this.invalidate();
    };
    const stop = this.play(Math.min(6000, legs.length * 750), (t) => {
      const along = Math.min(t * legs.length, legs.length - 1e-6);
      const { id, reversed } = legs[Math.floor(along)];
      const part = glide(along % 1);
      const point = this.along(id, reversed ? 1 - part : part);
      marker.visible = point !== null;
      if (point) marker.position.copy(point);
    }, end);
    this.stopTrace = () => {
      stop();
      end();
    };
  }

  // -- the camera ------------------------------------------------------------

  cameraState(): CameraState {
    const round = (value: THREE.Vector3) => value.toArray().map((part) => Math.round(part * 10) / 10) as [number, number, number];
    return { position: round(this.camera.position), target: round(this.controls.target) };
  }

  setCamera(state: CameraState, atOnce = false) {
    this.watched = [];
    this.fly(new THREE.Vector3(...state.position), new THREE.Vector3(...state.target), atOnce);
  }

  private fly(position: THREE.Vector3, target: THREE.Vector3, atOnce = false) {
    this.stopFlight?.();
    this.untouched = this.atOpening = false;
    const [fromPosition, fromTarget] = [this.camera.position.clone(), this.controls.target.clone()];
    const move = (t: number) => {
      this.camera.position.lerpVectors(fromPosition, position, glide(t));
      this.controls.target.lerpVectors(fromTarget, target, glide(t));
      this.camera.lookAt(this.controls.target);
      this.controls.update();
    };
    if (atOnce || this.still) move(1);
    else this.stopFlight = this.play(700, move);
  }

  zoomBy(factor: number) {
    const { target } = this.controls;
    this.fly(this.camera.position.clone().sub(target).divideScalar(factor).add(target), target.clone());
  }

  /** Shows all of it, or only what is named, from the direction it is seen from now. */
  fit(ids?: string[], direction?: THREE.Vector3, atOnce = false) {
    const points = this.pointsOf(ids ?? this.nodeById.keys());
    if (points.length === 0) return;
    const forward = (direction ?? this.camera.position.clone().sub(this.controls.target)).clone().normalize();
    const right = new THREE.Vector3().crossVectors(UP, forward).normalize();
    const up = new THREE.Vector3().crossVectors(forward, right);
    // Room for the controls that lie over the canvas.
    const tall = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * 0.8;
    const wide = tall * this.camera.aspect * 1.08;
    const centre = new THREE.Box3().setFromPoints(points).getCenter(new THREE.Vector3());
    let distance = 0;
    for (let pass = 0; pass < 5; pass++) {
      const seen = points.map((point) => {
        const from = point.clone().sub(centre);
        return { x: from.dot(right), y: from.dot(up), near: from.dot(forward) };
      });
      distance = Math.max(150, ...seen.map(({ x, y, near }) => near + Math.max(Math.abs(x) / wide, Math.abs(y) / tall)));
      const middle = (pick: "x" | "y") => {
        const values = seen.map((item) => item[pick] / (distance - item.near));
        return ((Math.min(...values) + Math.max(...values)) / 2) * distance;
      };
      centre.addScaledVector(right, middle("x")).addScaledVector(up, middle("y"));
    }
    // Close up there is nothing to gain from being any closer.
    if (ids) distance = Math.max(distance * 1.25, 230);
    this.fly(centre.clone().addScaledVector(forward, distance), centre, atOnce);
    this.untouched = !ids;
    this.atOpening = !ids && direction === OPENING;
    this.watched = ids ?? [];
  }

  /** Moves the view only if part of what is named is out of it. */
  show(ids: string[], atOnce = false) {
    const [width, height] = [this.resolution.x, this.resolution.y];
    this.watched = ids;
    this.camera.updateMatrixWorld();
    const hidden = this.pointsOf(ids).some((point) => {
      const at = this.toScreen(point);
      return !at || at.x < 10 || at.x > width - 10 || at.y < 50 || at.y > height - 50;
    });
    if (hidden) this.fit(ids, undefined, atOnce);
  }

  /** The outline of these, which is what has to be in view. */
  private pointsOf(ids: Iterable<string>): THREE.Vector3[] {
    const points: THREE.Vector3[] = [];
    for (const id of ids) {
      points.push(...(this.linkById.get(id)?.points ?? []));
      const at = this.layout.places.get(id);
      if (!at) continue;
      const radius = this.radiusOf(id) || 14;
      for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) points.push(new THREE.Vector3(at.x + dx * radius, at.y, at.z + dz * radius));
      points.push(new THREE.Vector3(at.x, at.y + 14, at.z));
    }
    return points;
  }

  open(camera: CameraState | null) {
    if (camera) this.setCamera(camera, true);
    else this.fit(undefined, OPENING, true);
  }
  lookFrom(where: "front" | "above") {
    this.fit(undefined, where === "above" ? ABOVE : OPENING);
  }

  // -- where things are ------------------------------------------------------

  /** A point along a link, 0 at its source. */
  private along(id: string, t: number): THREE.Vector3 | null {
    const points = this.linkById.get(id)?.points;
    if (!points?.length) return null;
    const at = Math.min(Math.max(t, 0), 1) * (points.length - 1);
    const index = Math.min(Math.floor(at), points.length - 2);
    return points[index].clone().lerp(points[index + 1], at - index);
  }

  private middleOf(id: string): THREE.Vector3 | null {
    if (this.nodeById.has(id) && this.now.has(id)) return this.anchor(id);
    const strand = this.linkById.get(id);
    return strand?.link.kind === "membership" ? this.portOf(strand) : this.along(id, 0.5);
  }

  private readonly projected = new THREE.Vector3();
  private toScreen(point: THREE.Vector3): { x: number; y: number; depth: number } | null {
    const depth = this.projected.copy(point).applyMatrix4(this.camera.matrixWorldInverse).z;
    if (depth > -1) return null;
    this.projected.applyMatrix4(this.camera.projectionMatrix);
    return { x: ((this.projected.x + 1) / 2) * this.resolution.x, y: ((1 - this.projected.y) / 2) * this.resolution.y, depth: -depth };
  }
  /** Pixels per unit of the scene, that far away. */
  private readonly pixels = (depth: number) => this.resolution.y / (2 * depth * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)));

  screenPosition(id: string): { x: number; y: number } | null {
    const point = this.middleOf(id);
    const at = point && this.toScreen(point);
    if (!at) return null;
    const box = this.renderer.domElement.getBoundingClientRect();
    return { x: box.left + at.x, y: box.top + at.y };
  }

  /** How long one frame takes from start to pixels, for the performance checks. */
  timeFrame(): number {
    const start = performance.now();
    this.draw();
    // Reading a pixel back waits until it has really been drawn.
    const context = this.renderer.getContext();
    context.readPixels(0, 0, 1, 1, context.RGBA, context.UNSIGNED_BYTE, new Uint8Array(4));
    return performance.now() - start;
  }

  private groundAt(x: number, y: number, height: number): THREE.Vector3 | null {
    const pointer = new THREE.Vector2((x / this.resolution.x) * 2 - 1, 1 - (y / this.resolution.y) * 2);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, this.camera);
    return ray.ray.intersectPlane(new THREE.Plane(UP, -height), new THREE.Vector3());
  }

  /** What is under the pointer: a body, then a line close by, then the ground of a network. */
  private pick(x: number, y: number): string | null {
    let best: { id: string; depth: number } | null = null;
    for (const node of this.graph.nodes) {
      const at = this.toScreen(this.anchor(node.id));
      if (!at) continue;
      const size = node.kind === "network" ? 5.5 : SHAPES[shapeOf(node)].size;
      if (Math.hypot(at.x - x, at.y - y) <= Math.max(6, size * this.pixels(at.depth) * 1.1) && (!best || at.depth < best.depth)) best = { id: node.id, depth: at.depth };
    }
    if (best) return best.id;
    let nearest = { id: null as string | null, distance: 7 };
    for (const strand of this.strands) {
      const seen = strand.points.map((point) => this.toScreen(point));
      const bias = strand.link.kind === "tunnel" ? 0 : 2;
      for (let i = 1; i < seen.length; i++) {
        const [a, b] = [seen[i - 1], seen[i]];
        if (!a || !b) continue;
        const [dx, dy] = [b.x - a.x, b.y - a.y];
        const t = Math.min(1, Math.max(0, ((x - a.x) * dx + (y - a.y) * dy) / (dx * dx + dy * dy || 1)));
        const distance = Math.hypot(a.x + t * dx - x, a.y + t * dy - y) + bias;
        if (distance < nearest.distance) nearest = { id: strand.link.id, distance };
      }
    }
    if (nearest.id) return nearest.id;
    let ground: { id: string; depth: number } | null = null;
    for (const [id, radius] of this.layout.radius) {
      const at = this.now.get(id);
      const hit = at && this.groundAt(x, y, at.y);
      if (!at || !hit || Math.hypot(hit.x - at.x, hit.z - at.z) > radius) continue;
      const depth = hit.distanceTo(this.camera.position);
      if (!ground || depth < ground.depth) ground = { id, depth };
    }
    return ground?.id ?? null;
  }

  // -- the pointer -----------------------------------------------------------

  private local(event: PointerEvent) {
    const box = this.renderer.domElement.getBoundingClientRect();
    return { x: event.clientX - box.left, y: event.clientY - box.top };
  }

  private readonly onDown = (event: PointerEvent) => {
    if (event.button !== 0 || !event.isPrimary) {
      this.press = null;
      return;
    }
    const { x, y } = this.local(event);
    const id = this.pick(x, y);
    const node = id ? this.nodeById.get(id) : undefined;
    const at = node && this.now.get(node.id);
    // A network is taken by its hub. Its ground is too large not to turn the view with.
    const seen = at && this.toScreen(this.anchor(node.id));
    const byHub = node?.kind !== "network" || (seen && Math.hypot(seen.x - x, seen.y - y) <= Math.max(6, 6 * this.pixels(seen.depth)));
    const movable = node && node.kind !== "listener" && at && byHub;
    this.press = { x, y, id, moves: movable ? this.carriedBy(node) : [], from: movable ? this.groundAt(x, y, at.y) : null, dragging: false };
    this.controls.enabled = !movable;
  };

  /** Everything that moves along when a node is moved. */
  private carriedBy(node: GraphNode): string[] {
    const own = [node.id];
    if (node.kind === "network") for (const [host, network] of this.layout.homes) if (network === node.id && this.now.has(host)) own.push(host);
    for (const { link } of this.strands) if (own.includes(link.source) && this.nodeById.get(link.target)?.kind === "listener") own.push(link.target);
    return own;
  }

  private readonly onPointer = (event: PointerEvent) => {
    const { x, y } = this.local(event);
    const press = this.press;
    if (press && event.buttons) {
      if (this.hovered) this.hover(null, x, y);
      if (!press.from || (!press.dragging && Math.hypot(x - press.x, y - press.y) < CLICK_PX)) return;
      if (!press.dragging) this.renderer.domElement.setPointerCapture(event.pointerId);
      press.dragging = true;
      const to = this.groundAt(x, y, press.from.y);
      if (!to) return;
      const by = to.clone().sub(press.from);
      for (const id of press.moves) this.now.get(id)?.add(by);
      press.from = to;
      this.place(1);
      return;
    }
    this.hover(this.pick(x, y), x, y);
  };

  private readonly onUp = (event: PointerEvent) => {
    const press = this.press;
    this.press = null;
    this.controls.enabled = true;
    if (!press) return;
    const { x, y } = this.local(event);
    if (press.dragging) {
      const id = press.moves[0];
      const at = this.now.get(id)!;
      const home = this.now.get(this.layout.homes.get(id) ?? "");
      this.events.onMove(id, Math.round((at.x - (home?.x ?? 0)) * 10) / 10, Math.round((at.z - (home?.z ?? 0)) * 10) / 10);
      return;
    }
    if (Math.hypot(x - press.x, y - press.y) >= CLICK_PX) return;
    const item = press.id ? (this.nodeById.get(press.id) ?? this.linkById.get(press.id)?.link) : undefined;
    this.events.onSelect(item?.ref ?? null);
  };
  private readonly onCancel = () => {
    this.press = null;
    this.controls.enabled = true;
  };
  private readonly onLeave = () => this.hover(null, 0, 0);
  private readonly onLost = () => this.events.onLost();

  private hover(id: string | null, x: number, y: number) {
    this.renderer.domElement.style.cursor = id ? "pointer" : "grab";
    if (id === this.hovered && !id) return;
    const changed = id !== this.hovered;
    this.hovered = id;
    this.events.onHover(id, x, y);
    if (changed) this.invalidate();
  }

  // -- drawing ---------------------------------------------------------------

  private invalidate() {
    if (this.gone || this.frame) return;
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      for (const motion of [...this.motions]) if (!motion(now)) this.motions.delete(motion);
      this.controls.update();
      this.draw();
      if (this.motions.size) this.invalidate();
    });
  }

  private draw() {
    this.camera.updateMatrixWorld();
    this.renderer.render(this.scene, this.camera);
    this.drawLabels();
  }

  private drawLabels() {
    const labels: Label[] = [];
    const bodies: Body[] = [];
    for (const node of this.graph.nodes) {
      const tone = this.toneOf(node);
      const marked = node.id === this.hovered || (tone !== "normal" && tone !== "dimmed");
      const at = this.now.get(node.id)!;
      const radius = this.radiusOf(node.id);
      const anchor = this.toScreen(new THREE.Vector3(at.x, at.y - 1, at.z + (radius || 6)));
      if (!anchor || anchor.x < -80 || anchor.y < -20 || anchor.x > this.resolution.x + 80 || anchor.y > this.resolution.y + 20) continue;
      const scale = this.pixels(anchor.depth);
      if (node.kind !== "network") {
        const shape = SHAPES[shapeOf(node)];
        const middle = this.toScreen(this.anchor(node.id));
        // A little smaller than it is: a name may touch a corner.
        const half = shape.size * scale * 0.7;
        // From afar they are dots, which a name may lie over.
        if (middle && half > 4) bodies.push({ id: node.id, x: middle.x - half, y: middle.y - half, width: 2 * half, height: 2 * half });
      }
      const important = node.kind === "network" || node.role === "operator" || node.role === "pivot";
      // Too far away to be told from its neighbours.
      if (!marked && scale * (radius || (important ? 14 : 8)) < 9) continue;
      const { name, detail } = labelOf(node);
      const shownDetail = marked || node.kind === "network" || scale > 1.15 ? detail : "";
      const pinned = this.pinned.has(node.id);
      const size = labelSize(name, shownDetail, pinned);
      labels.push({
        id: node.id, name, detail: shownDetail, kind: node.kind, dim: tone === "dimmed", pinned,
        ...size, x: anchor.x - size.width / 2, y: anchor.y + 5,
        priority: labelPriority(node, tone) - (node.id === this.hovered ? 5 : 0),
      });
    }
    for (const { steps, left, right, y, front } of this.layout.tiers) {
      const anchor = this.layout.tiers.length > 1 && this.toScreen(new THREE.Vector3((left + right) / 2, y - FLOOR_DROP, front));
      if (!anchor) continue;
      const name = steps === 0 ? "start" : steps === 1 ? "1 step away" : `${steps} steps away`;
      const size = labelSize(name, "");
      labels.push({ id: `tier:${steps}`, name, detail: "", kind: "tier", dim: false, ...size, x: anchor.x - size.width / 2, y: anchor.y + 4, priority: 30 });
    }
    this.labels.draw(labels, bodies);
  }
}

/** How far the floor of a step lies beneath what stands on it. */
const FLOOR_DROP = 3;
const TIER_TINT = color(INFERNO.blood, 0.5);
const PULSE_RING = new THREE.RingGeometry(0.95, 1, 72);
const ALARM_RING = new THREE.RingGeometry(0.9, 1, 72);
const ALARM_MATERIAL = new THREE.MeshBasicMaterial({ color: INFERNO.crimson, transparent: true, side: THREE.DoubleSide, depthWrite: false });
/** Made once and used by every scene. All sprites have one geometry, which is three.js's own. */
const SHARED = [...Object.values(SHAPES).map(({ solid }) => solid), DISC, HUB, FLOOR, PORT, ARROW, PULSE_RING, ALARM_RING, ALARM_MATERIAL, new THREE.Sprite().geometry];
