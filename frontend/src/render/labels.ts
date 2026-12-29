/** A name that could be shown, in pixels from the top left of the canvas. */
export interface LabelBox {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  /** Lower goes first. */
  priority: number;
}

const CELL = 48;

/** The body of something drawn, which no name but its own may cover. */
export type Body = Omit<LabelBox, "priority">;

/**
 * Chooses which names to show so that none lies over another: the more important
 * first, and among equals the ones shown already, so that names do not flicker
 * while the view turns.
 */
export function chooseLabels(boxes: LabelBox[], shown: Set<string>, limit: number, bodies: Body[] = []): Set<string> {
  const chosen = new Set<string>();
  const cells = new Map<string, Body[]>();
  const cellsUnder = (box: Body) => {
    const under: Body[][] = [];
    for (let cx = Math.floor(box.x / CELL); cx * CELL <= box.x + box.width; cx++) {
      for (let cy = Math.floor(box.y / CELL); cy * CELL <= box.y + box.height; cy++) {
        const key = `${cx},${cy}`;
        const cell = cells.get(key) ?? [];
        cells.set(key, cell);
        under.push(cell);
      }
    }
    return under;
  };
  const meet = (a: Body, b: Body) => a.id !== b.id && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  for (const body of bodies) for (const cell of cellsUnder(body)) cell.push(body);
  const order = [...boxes].sort((a, b) => a.priority - b.priority || Number(shown.has(b.id)) - Number(shown.has(a.id)) || a.id.localeCompare(b.id));
  for (const box of order) {
    if (chosen.size >= limit) break;
    const under = cellsUnder(box);
    if (under.some((cell) => cell.some((other) => meet(box, other)))) continue;
    for (const cell of under) cell.push(box);
    chosen.add(box.id);
  }
  return chosen;
}

export interface Label extends LabelBox {
  name: string;
  detail: string;
  /** "host", "network", "listener" or "tier"; its class. */
  kind: string;
  dim: boolean;
  pinned?: boolean;
}

const NAME_CHAR = 6.9;
const DETAIL_CHAR = 6.7;

/** How much room a name takes, without asking the browser to lay it out. */
export const labelSize = (name: string, detail: string, pinned = false) => ({
  width: Math.max(name.length * NAME_CHAR + (pinned ? 12 : 0), detail.length * DETAIL_CHAR) + 8,
  height: detail ? 31 : 17,
});

/** Names over a canvas as real text, so they stay sharp and the same size at any distance. */
export class LabelLayer {
  private readonly overlay = document.createElement("div");
  private readonly elements = new Map<string, HTMLDivElement>();
  private shown = new Set<string>();

  constructor(
    container: HTMLElement,
    private readonly limit = 150,
  ) {
    this.overlay.className = "canvas-labels";
    this.overlay.setAttribute("aria-hidden", "true");
    container.append(this.overlay);
  }

  draw(labels: Label[], bodies: Body[]) {
    this.shown = chooseLabels(labels, this.shown, this.limit, bodies);
    for (const [id, element] of this.elements) {
      if (this.shown.has(id)) continue;
      element.remove();
      this.elements.delete(id);
    }
    for (const label of labels) {
      if (!this.shown.has(label.id)) continue;
      let element = this.elements.get(label.id);
      if (!element) {
        element = document.createElement("div");
        element.append(document.createElement("span"), document.createElement("small"));
        this.elements.set(label.id, element);
        this.overlay.append(element);
      }
      const [name, detail] = element.children;
      // Names come from people and tools, so they are only ever set as text.
      if (name.textContent !== label.name) name.textContent = label.name;
      if (detail.textContent !== label.detail) detail.textContent = label.detail;
      const className = `${label.kind}${label.dim ? " dim" : ""}${label.pinned ? " pinned" : ""}`;
      if (element.className !== className) element.className = className;
      element.style.transform = `translate(${Math.round(label.x + label.width / 2)}px, ${Math.round(label.y)}px) translateX(-50%)`;
    }
  }

  dispose() {
    this.overlay.remove();
  }
}
