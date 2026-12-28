/** Contract shared by the 3D and 2D canvases. */
export interface CanvasHandle {
  fit(): void;
  zoomBy(factor: number): void;
  focus(elementId: string): void;
}

export function webglAvailable(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2"));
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
    __RHYFT_E2E__?: { screenPosition?: ScreenPosition; settled?: boolean };
  }
}

/** Does nothing unless the end-to-end suite has opted in. */
export function exposeForE2E(screenPosition: ScreenPosition): void {
  if (window.__RHYFT_E2E__) window.__RHYFT_E2E__.screenPosition = screenPosition;
}

export function markSettledForE2E(settled: boolean): void {
  if (window.__RHYFT_E2E__) window.__RHYFT_E2E__.settled = settled;
}
