import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Change } from "../graph/changes";
import { toneOf, type Emphasis, type Leg } from "../graph/emphasis";
import type { Layout } from "../graph/layout";
import { refKey, type EntityRef, type InfrastructureGraph } from "../graph/model";
import { exposeForE2E, markSettledForE2E, prefersReducedMotion, type CanvasHandle } from "./canvas";
import { HoverCard } from "./HoverCard";
import { INFERNO, STATE_COLOR } from "./palette";
import { TopologyScene, type CameraState } from "./scene";
import { useSize } from "./useSize";

interface Props {
  graph: InfrastructureGraph;
  layout: Layout;
  /** What the operator has put in place by hand. */
  pinned: Set<string>;
  selection: EntityRef | null;
  emphasis: Emphasis | null;
  /** Links of the route being shown, in the order it takes them. */
  route: Leg[];
  /** What the latest reading of the record changed. */
  changes: Change[];
  /** What has an alert that nobody has acknowledged. */
  alarms: Set<string>;
  /** Where the view was left. Read once, when the canvas opens. */
  camera: CameraState | null;
  onCamera: (camera: CameraState | null) => void;
  /** The scene is there and can be told what to show. */
  onOpen: () => void;
  onMove: (id: string, x: number, z: number) => void;
  onSelect: (ref: EntityRef | null) => void;
  /** Called when the GPU context disappears; the page then switches to 2D. */
  onUnavailable: () => void;
  /** What to say about something the pointer rests on. */
  describe: (id: string) => ReactNode;
}

/** A first import can add hundreds of records; ringing them all would say nothing. */
const PULSE_LIMIT = 24;

const TopologyCanvas3D = forwardRef<CanvasHandle, Props>(function TopologyCanvas3D(props, ref) {
  const { graph, layout, pinned, selection, emphasis, route, changes, alarms } = props;
  const [container, size] = useSize<HTMLDivElement>();
  const [scene, setScene] = useState<TopologyScene | null>(null);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const opened = useRef(false);

  // A layout effect, because it has to be cleaned up while the canvas is still in the page:
  // OrbitControls finds the listener it put on the document through it.
  useLayoutEffect(() => {
    const made = new TopologyScene(
      container.current!,
      {
        onSelect: (picked) => latest.current.onSelect(picked),
        onMove: (id, x, z) => latest.current.onMove(id, x, z),
        onCamera: (camera) => opened.current && latest.current.onCamera(camera),
        onHover: (id, x, y) => setHover(id ? { id, x, y } : null),
        onLost: () => latest.current.onUnavailable(),
      },
      prefersReducedMotion(),
    );
    setScene(made);
    exposeForE2E((id) => made.screenPosition(id), () => made.timeFrame());
    return () => {
      made.dispose();
      opened.current = false;
    };
  }, [container]);

  useImperativeHandle(
    ref,
    () => ({
      fit: () => scene?.fit(),
      zoomBy: (factor) => scene?.zoomBy(factor),
      focus: (ids) => scene?.fit(ids),
      show: (ids) => scene?.show(ids),
      lookFrom: (where) => scene?.lookFrom(where),
      camera: () => scene?.cameraState() ?? null,
      setCamera: (camera) => (camera ? scene?.setCamera(camera) : scene?.lookFrom("front")),
    }),
    [scene],
  );

  useEffect(() => scene?.setData(graph, layout, pinned), [scene, graph, layout, pinned]);
  const tone = useMemo(() => (item: Parameters<typeof toneOf>[0]) => toneOf(item, selection, emphasis), [selection, emphasis]);
  useEffect(() => scene?.setLook(tone, alarms), [scene, tone, alarms]);

  useEffect(() => {
    if (!scene || size.width === 0) return;
    scene.resize(size.width, size.height);
    if (opened.current) return;
    scene.open(latest.current.camera);
    opened.current = true;
    latest.current.onOpen();
    markSettledForE2E(true);
  }, [scene, size]);

  const selectedKey = selection && refKey(selection);
  useEffect(() => {
    if (selectedKey) scene?.pulse(selectedKey, INFERNO.gold);
  }, [scene, selectedKey]);
  useEffect(() => {
    if (changes.length > PULSE_LIMIT) return;
    for (const change of changes) scene?.pulse(change.id, change.state ? STATE_COLOR[change.state] : INFERNO.ivory);
  }, [scene, changes]);
  const routeKey = JSON.stringify(route);
  useEffect(() => scene?.trace(JSON.parse(routeKey) as Leg[]), [scene, routeKey]);

  const card = hover && props.describe(hover.id);
  return (
    <div ref={container} className="absolute inset-0 overflow-hidden" role="img" aria-label="Topology in 3D. Use the search field to reach any object by keyboard." data-testid="topology-3d">
      {card && <HoverCard x={hover.x} y={hover.y} width={size.width} height={size.height}>{card}</HoverCard>}
    </div>
  );
});

export default TopologyCanvas3D;
