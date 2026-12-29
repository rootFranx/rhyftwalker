import { Vector3 } from "three";
import type { GraphLink } from "../graph/model";

/** How high a lone tunnel rises over the ground between its ends, as a part of its length. */
const RISE = 0.24;
/** From flat towards the viewer to a little beyond upright, which is what the opening view tells apart best. */
const [NEAREST, FURTHEST] = [1.5, -0.55];

/**
 * How far the middle of a link is from the straight line between its ends, as
 * parts of its length: upwards, and towards the viewer. Parallel links open like
 * a fan above that line.
 */
export function curveOf({ kind, parallel }: Pick<GraphLink, "kind" | "parallel">): { up: number; side: number } {
  const { index, count } = parallel;
  if (kind === "membership") return { up: 0, side: 0 };
  if (count === 1) return { up: kind === "tunnel" ? RISE : 0.1, side: 0 };
  const angle = NEAREST + (index / (count - 1)) * (FURTHEST - NEAREST);
  const reach = 0.3 + 0.05 * count;
  return { up: reach * Math.cos(angle), side: reach * Math.sin(angle) };
}

const UP = new Vector3(0, 1, 0);

/** The middle of the curve. Which end the link starts from makes no difference to it. */
export function middleOfCurve(from: Vector3, to: Vector3, link: Pick<GraphLink, "kind" | "parallel">): Vector3 {
  const { up, side } = curveOf(link);
  const line = to.clone().sub(from);
  const length = line.length();
  const across = new Vector3(-line.z, 0, line.x).normalize();
  if (across.z < 0 || (across.z === 0 && across.x < 0)) across.negate();
  return from.clone().add(to).multiplyScalar(0.5).addScaledVector(UP, up * length).addScaledVector(across, side * length);
}
