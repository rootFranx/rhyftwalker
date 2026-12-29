import type { CameraState } from "./scene";

/** Contract shared by the 3D and 2D canvases. */
export interface CanvasHandle {
  fit(): void;
  zoomBy(factor: number): void;
  /** Brings these into view, close up. */
  focus(elementIds: string[]): void;
  /** Moves the view only if part of these is out of it. */
  show(elementIds: string[]): void;
  /** Only in 3D. */
  lookFrom?(where: "front" | "above"): void;
  camera?(): CameraState | null;
  /** Without one, back to where a view first opens. */
  setCamera?(camera: CameraState | null): void;
}

export function webglAvailable(): boolean {
  try {
    const context = document.createElement("canvas").getContext("webgl2");
    // Only asked for to see if there is one. A browser allows about sixteen.
    context?.getExtension("WEBGL_lose_context")?.loseContext();
    return Boolean(context);
  } catch {
    return false;
  }
}

export const prefersReducedMotion = (): boolean =>
  window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

type ScreenPosition = (elementId: string) => { x: number; y: number } | null;

declare global {
  interface Window {
    /** Set by the end-to-end suite so it can click real canvas pixels. */
    __RHYFT_E2E__?: { screenPosition?: ScreenPosition; timeFrame?: () => number; settled?: boolean };
  }
}

/** Does nothing unless the end-to-end suite has opted in. */
export function exposeForE2E(screenPosition: ScreenPosition, timeFrame?: () => number): void {
  if (window.__RHYFT_E2E__) Object.assign(window.__RHYFT_E2E__, { screenPosition, timeFrame });
}

export function markSettledForE2E(settled: boolean): void {
  if (window.__RHYFT_E2E__) window.__RHYFT_E2E__.settled = settled;
}
