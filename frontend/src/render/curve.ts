import type { GraphLink } from "../graph/model";

/**
 * Fans parallel links evenly around the axis between their endpoints. A link
 * drawn the other way sees the axis reversed, so its angle is mirrored to keep
 * every link in the bundle on its own arc.
 */
export function curveOf(link: Pick<GraphLink, "parallel">): { curvature: number; rotation: number } {
  const { index, count, reversed } = link.parallel;
  if (count === 1) return { curvature: 0, rotation: 0 };
  // The quarter-step offset keeps any two arcs from lining up in the opening view.
  const angle = (2 * Math.PI * (index + 0.25)) / count;
  return { curvature: 0.35, rotation: reversed ? Math.PI - angle : angle };
}
