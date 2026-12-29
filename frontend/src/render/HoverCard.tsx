import type { ReactNode } from "react";

/** What the pointer rests on, in a few words, beside the pointer and inside the canvas. */
export function HoverCard({ x, y, width, height, children }: { x: number; y: number; width: number; height: number; children: ReactNode }) {
  const [left, above] = [x > width / 2, y > height / 2];
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute z-10 w-max max-w-72 border border-blood bg-surface px-3 py-2 text-xs leading-relaxed"
      style={{
        left: left ? undefined : x + 18,
        right: left ? width - x + 18 : undefined,
        top: above ? undefined : y + 14,
        bottom: above ? height - y + 14 : undefined,
      }}
    >
      {children}
    </div>
  );
}
