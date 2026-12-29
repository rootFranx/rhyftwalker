import { Menu } from "../../components/Menu";
import type { CanvasHandle } from "../../render/canvas";

interface Props {
  canvas: CanvasHandle | null;
  use3D: boolean;
  /** Networks with hosts on them, and how many of those are folded. */
  networks: number;
  folded: number;
  pinned: number;
  onFoldAll: (fold: boolean) => void;
  onRelease: () => void;
}

/** How the picture is arranged and looked at. None of it changes a record. */
export function ArrangeMenu({ canvas, use3D, networks, folded, pinned, onFoldAll, onRelease }: Props) {
  return (
    <Menu label="Arrange" panel="left-0 w-60 space-y-4 p-4">
        {use3D && (
          <fieldset className="space-y-1.5">
            <legend className="muted mb-1.5 text-xs">Look from</legend>
            <div className="grid grid-cols-2 gap-1.5">
              <button type="button" className="btn" onClick={() => canvas?.lookFrom?.("front")}>The front</button>
              <button type="button" className="btn" onClick={() => canvas?.lookFrom?.("above")}>Above</button>
            </div>
          </fieldset>
        )}
        <fieldset className="space-y-1.5">
          <legend className="muted mb-1.5 text-xs">Networks, {folded} of {networks} folded</legend>
          <div className="grid grid-cols-2 gap-1.5">
            <button type="button" className="btn" disabled={folded === networks} onClick={() => onFoldAll(true)}>Fold all</button>
            <button type="button" className="btn" disabled={folded === 0} onClick={() => onFoldAll(false)}>Unfold all</button>
          </div>
        </fieldset>
        <fieldset className="space-y-1.5">
          <legend className="muted mb-1.5 text-xs">Placed by hand</legend>
          <p className="muted text-xs leading-relaxed">
            {pinned === 0 ? "Drag a host, or a network by its centre, to put it where you want it. It stays there." : `${pinned} ${pinned === 1 ? "object stays" : "objects stay"} where you put ${pinned === 1 ? "it" : "them"}.`}
          </p>
          {pinned > 0 && <button type="button" className="btn w-full" onClick={onRelease}>Arrange everything again</button>}
        </fieldset>
    </Menu>
  );
}
