import { useEffect } from "react";
import { request } from "../../api/client";

/** What a person does. Not pointermove: browsers also send it when the page moves under a still pointer. */
const INPUT = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
export const REPORT_EVERY_MS = 60_000;

/**
 * Tells the server someone is using this browser. Nothing else delays the
 * session's end: the page refreshes itself, so requests alone prove nothing.
 */
export function useActivityReports(signedIn: boolean) {
  useEffect(() => {
    if (!signedIn) return;
    let last = -Infinity;
    const report = () => {
      const now = Date.now();
      if (now - last < REPORT_EVERY_MS) return;
      last = now;
      // Tried again on the next input if it does not arrive.
      request("/session/activity", { method: "POST" }).catch(() => (last = -Infinity));
    };
    const options = { capture: true, passive: true };
    INPUT.forEach((type) => window.addEventListener(type, report, options));
    return () => INPUT.forEach((type) => window.removeEventListener(type, report, options));
  }, [signedIn]);
}
