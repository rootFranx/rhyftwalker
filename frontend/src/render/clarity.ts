export interface Point {
  x: number;
  y: number;
}
interface Segment {
  source: string;
  target: string;
}

function distanceToSegment(p: Point, a: Point, b: Point): number {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const length = dx * dx + dy * dy;
  const t = length === 0 ? 0 : Math.min(1, Math.max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / length));
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}

const side = (a: Point, b: Point, p: Point) => Math.sign((b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x));

/**
 * How hard a layout is to read, lower being better. A node lying on a link it
 * has nothing to do with reads as a connection that does not exist, so it
 * counts for far more than two links crossing.
 */
export function confusion(positions: Map<string, Point>, links: Segment[], clearance = 45): number {
  let score = 0;
  links.forEach((link, i) => {
    const [a, b] = [positions.get(link.source)!, positions.get(link.target)!];
    for (const [id, p] of positions) {
      if (id !== link.source && id !== link.target && distanceToSegment(p, a, b) < clearance) score += 10;
    }
    for (const other of links.slice(i + 1)) {
      if ([other.source, other.target].some((id) => id === link.source || id === link.target)) continue;
      const [c, d] = [positions.get(other.source)!, positions.get(other.target)!];
      if (side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0) score += 1;
    }
  });
  return score;
}
