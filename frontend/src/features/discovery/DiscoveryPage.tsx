import { useViewParams } from "../../state/workspace";
import { InterfacesPanel } from "./InterfacesPanel";
import { ReviewPanel } from "./ReviewPanel";
import { ScanPanel } from "./ScanPanel";
import { ToolsPanel } from "./ToolsPanel";

const TABS = [
  ["review", "Review", ReviewPanel],
  ["scan", "Network scans", ScanPanel],
  ["interfaces", "Machine interfaces", InterfacesPanel],
  ["tools", "Tunnel tools", ToolsPanel],
] as const;

export default function DiscoveryPage() {
  const [params, update] = useViewParams();
  const [current, , Panel] = TABS.find(([id]) => id === params.get("tab")) ?? TABS[0];
  return (
    <div>
      <div className="border-b border-blood/60 bg-surface px-6 pt-5 lg:px-10">
        <h2 className="text-xl font-medium">Discovery</h2>
        <div role="group" aria-label="Discovery sections" className="mt-3 flex gap-6 overflow-x-auto">
          {TABS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={id === current}
              className={`whitespace-nowrap border-b-2 pb-2.5 hover:text-gold ${id === current ? "border-gold" : "border-transparent text-ivory/65"}`}
              onClick={() => update({ tab: id })}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="max-w-5xl p-6 lg:p-10">
        <Panel />
      </div>
    </div>
  );
}
