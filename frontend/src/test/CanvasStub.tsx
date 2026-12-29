import { forwardRef, useImperativeHandle } from "react";
import type { EntityRef } from "../graph/model";
import type { CanvasHandle } from "../render/canvas";
import type { CanvasEdge, CanvasNode } from "../render/GraphCanvas2D";

interface Props {
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  onSelect: (ref: EntityRef | null) => void;
}

export default forwardRef<CanvasHandle, Props>(function CanvasStub({ nodes, edges, onSelect }, ref) {
  useImperativeHandle(ref, () => ({ fit() {}, zoomBy() {}, focus() {}, show() {} }));
  return (
    <div>
      {[...nodes, ...edges].map((item) => (
        <button key={item.id} type="button" data-testid={item.id} data-tone={item.tone} onClick={() => onSelect(item.ref)} />
      ))}
    </div>
  );
});
