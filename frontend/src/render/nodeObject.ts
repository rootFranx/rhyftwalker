import * as THREE from "three";
import SpriteText from "three-spritetext";
import type { Tone } from "../graph/emphasis";
import type { GraphNode } from "../graph/model";
import { INFERNO, TONE_COLOR } from "./palette";

const withAlpha = (hex: string, alpha: number) =>
  `${hex}${Math.round(alpha * 255).toString(16).padStart(2, "0")}`;

/** Geometry is shared between nodes of a kind; only materials and labels are per node. */
const cache = new Map<string, THREE.BufferGeometry>();
function shared<T extends THREE.BufferGeometry>(key: string, build: () => T): T {
  if (!cache.has(key)) cache.set(key, build());
  return cache.get(key) as T;
}

/** A flat ring drawn as dashes. Eight for a stale network, one unbroken line otherwise. */
function ring(radius: number, tube: number, broken: boolean): THREE.BufferGeometry[] {
  if (!broken) return [shared(`ring${radius}/${tube}`, () => new THREE.TorusGeometry(radius, tube, 6, 72))];
  return Array.from({ length: 8 }, (_, index) =>
    shared(`arc${radius}/${tube}/${index}`, () =>
      new THREE.TorusGeometry(radius, tube, 6, 8, (Math.PI / 4) * 0.55).rotateZ((index * Math.PI) / 4),
    ),
  );
}

function solidFor(node: GraphNode): THREE.BufferGeometry {
  if (node.kind === "listener") return shared("listener", () => new THREE.TetrahedronGeometry(3));
  switch (node.role) {
    case "operator":
      return shared("operator", () => new THREE.OctahedronGeometry(7.5));
    case "pivot":
      return shared("pivot", () => new THREE.CylinderGeometry(6, 6, 5.5, 6));
    case "target":
      return shared("target", () => new THREE.BoxGeometry(8, 8, 8));
    default:
      return shared("unknown", () => new THREE.IcosahedronGeometry(5));
  }
}

let glowTexture: THREE.Texture | undefined;
function glow(color: string, size: number, opacity: number): THREE.Sprite {
  if (!glowTexture) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 128;
    const context = canvas.getContext("2d")!;
    const gradient = context.createRadialGradient(64, 64, 0, 64, 64, 64);
    gradient.addColorStop(0, "rgba(255,255,255,1)");
    gradient.addColorStop(0.35, "rgba(255,255,255,0.28)");
    gradient.addColorStop(1, "rgba(255,255,255,0)");
    context.fillStyle = gradient;
    context.fillRect(0, 0, 128, 128);
    glowTexture = new THREE.CanvasTexture(canvas);
  }
  const sprite = new THREE.Sprite(
    new THREE.SpriteMaterial({ map: glowTexture, color, opacity, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }),
  );
  sprite.scale.setScalar(size);
  // Light only. It must not catch clicks meant for what is behind it.
  sprite.raycast = () => {};
  return sprite;
}

export function label(text: string, color: string, height = 6): SpriteText {
  const sprite = new SpriteText(text, height, color);
  sprite.fontFace = "IBM Plex Mono";
  sprite.fontSize = 48;
  sprite.material.depthWrite = false;
  // Distance dims shapes, never the words.
  sprite.material.fog = false;
  return sprite;
}

function outline(geometry: THREE.BufferGeometry, color: string, broken: boolean, opacity: number) {
  const edges = new THREE.EdgesGeometry(geometry);
  const options = { color, transparent: true, opacity };
  const lines = new THREE.LineSegments(
    edges,
    broken ? new THREE.LineDashedMaterial({ ...options, dashSize: 1.3, gapSize: 1.1 }) : new THREE.LineBasicMaterial(options),
  );
  lines.computeLineDistances();
  return lines;
}

/** Everything that decides how a node looks. Equal signatures need no redrawing. */
export const nodeSignature = (node: GraphNode, tone: Tone, labelled: boolean) =>
  [tone, labelled, node.label, node.role, node.inScope, node.discovered, node.stale].join("|");

/**
 * Accepted records are solid; discovered ones are an empty outline until an
 * operator accepts them; stale ones have a broken outline. Shape gives the role.
 */
export function paintNode(group: THREE.Group, node: GraphNode, tone: Tone, labelled: boolean): void {
  clear(group);
  const dimmed = tone === "dimmed";
  const strength = dimmed ? 0.25 : 1;
  if (node.kind === "network") {
    const color = TONE_COLOR[tone] ?? INFERNO.blood;
    const material = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: strength });
    for (const geometry of ring(11, node.discovered ? 0.35 : 0.75, node.stale)) group.add(new THREE.Mesh(geometry, material));
    if (node.inScope) for (const geometry of ring(13.5, 0.35, node.stale)) group.add(new THREE.Mesh(geometry, material));
    // Fills the ring, so clicking inside a network selects it and not a link behind it.
    group.add(
      new THREE.Mesh(
        shared("segment", () => new THREE.SphereGeometry(10, 24, 16)),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: (node.discovered ? 0.07 : 0.2) * strength, depthWrite: false }),
      ),
    );
    if (!dimmed && !node.discovered) group.add(glow(color, 58, 0.3));
    group.add(outline(shared("lattice", () => new THREE.IcosahedronGeometry(10, 1)), color, false, 0.28 * strength));
  } else {
    const color = TONE_COLOR[tone] ?? INFERNO.ivory;
    const geometry = solidFor(node);
    group.add(
      new THREE.Mesh(
        geometry,
        new THREE.MeshLambertMaterial({
          // Darker than its edges, so the form reads instead of flattening out.
          color: node.discovered ? INFERNO.void : new THREE.Color(color).multiplyScalar(tone === "normal" ? 0.3 : 0.45),
          emissive: node.discovered ? INFERNO.void : color,
          emissiveIntensity: tone === "normal" ? 0.05 : 0.25,
          transparent: true,
          opacity: (node.discovered ? 0.55 : node.stale ? 0.3 : 0.92) * strength,
        }),
      ),
    );
    group.add(outline(geometry, color, node.stale, strength));
    if (node.role === "operator" && tone === "normal") group.add(glow(INFERNO.ember, 60, 0.4));
  }
  const size = node.kind === "network" ? 15 : 11.5;
  if (tone === "selected" || tone === "critical") {
    // A cage as well as a colour, so the mark survives colour blindness.
    group.add(outline(shared(`cage${size}`, () => new THREE.IcosahedronGeometry(size)), TONE_COLOR[tone]!, false, 0.7));
    group.add(glow(TONE_COLOR[tone]!, size * 5, 0.35));
  }
  if (labelled || tone === "selected" || tone === "critical" || tone === "highlighted") {
    const text = label(node.label, dimmed ? withAlpha(INFERNO.ivory, 0.35) : INFERNO.ivory);
    text.position.set(0, -(size + 6), 0);
    group.add(text);
  }
}

function clear(group: THREE.Group) {
  for (const child of [...group.children]) {
    group.remove(child);
    const { material } = child as THREE.Mesh | THREE.Sprite;
    for (const item of Array.isArray(material) ? material : [material]) {
      // The glow texture is shared; a label's belongs to it alone.
      if (child instanceof SpriteText) child.material.map?.dispose();
      item.dispose();
    }
  }
}
