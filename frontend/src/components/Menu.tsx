import { useEffect, useRef, type ReactNode } from "react";

interface Props {
  label: ReactNode;
  /** Classes of the button. */
  button?: string;
  /** Classes of what opens beneath it. */
  panel: string;
  children: ReactNode | ((close: () => void) => ReactNode);
}

/** Something that opens beneath a button, and closes on Escape or on a click or focus anywhere else. */
export function Menu({ label, button = "", panel, children }: Props) {
  const menu = useRef<HTMLDetailsElement>(null);
  const close = () => menu.current?.removeAttribute("open");
  useEffect(() => {
    // The canvases keep their clicks to themselves, so this listens before they do.
    const outside = (event: PointerEvent) => !menu.current?.contains(event.target as Node) && close();
    document.addEventListener("pointerdown", outside, true);
    return () => document.removeEventListener("pointerdown", outside, true);
  }, []);
  return (
    <details
      ref={menu}
      className="relative z-20 bg-void"
      onBlur={(e) => e.relatedTarget && !e.currentTarget.contains(e.relatedTarget) && close()}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        close();
        menu.current?.querySelector("summary")?.focus();
      }}
    >
      <summary className={`btn cursor-pointer list-none [&::-webkit-details-marker]:hidden ${button}`}>{label}</summary>
      <div className={`menu-panel absolute top-full z-10 mt-1 border border-blood bg-surface ${panel}`}>
        {typeof children === "function" ? children(close) : children}
      </div>
    </details>
  );
}
