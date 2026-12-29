import { Link } from "react-router-dom";
import type { Basis, ExplainedRoute, Freshness, Outcome, RouteReason, RouteStep } from "../../api/types";
import { Actions } from "../../components/actions";
import { StateGlyph, Time } from "../../components/common";
import { tunnelKind } from "../../graph/names";
import { STATE_COLOR } from "../../render/palette";
import { useWorkspace, useWorkspacePath } from "../../state/workspace";
import { NotesOn } from "../evidence/Notes";

export const OUTCOME: Record<Outcome, string> = {
  reachable: "route recorded",
  uncertain: "uncertain",
  partial: "part of it",
  port_only: "single port",
  unreachable: "no route",
};

/** One port says how much can be reached, not whether it holds, so doubt needs a word of its own. */
export const outcomeName = (outcome: Outcome, certain: boolean) =>
  outcome === "port_only" && !certain ? `${OUTCOME.port_only}, uncertain` : OUTCOME[outcome];

/** Shape plus word, like every other mark. None of them means that anything was tested. */
export function OutcomeMark({ outcome, label = OUTCOME[outcome] }: { outcome: Outcome; label?: string }) {
  const color = { reachable: "#F07835", uncertain: "#F5C76B", partial: "#F07835", port_only: "#F5EEE5", unreachable: "#D62F32" }[outcome];
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <svg viewBox="0 0 12 12" className="size-3 shrink-0" aria-hidden="true" fill="none" stroke={color} strokeWidth="1.5">
        {outcome === "reachable" && <path d="M1 6h7M5.5 2.5 9.5 6l-4 3.5" strokeWidth="2" />}
        {outcome === "uncertain" && <path d="M3.25 4a2.75 2.75 0 1 1 4 2.4C6.4 6.9 6 7.3 6 8.2M6 9.8v1.5" />}
        {outcome === "partial" && <path d="M1.75 1.75h8.5v8.5h-8.5zM6 1.75h4.25v8.5H6z" fill={color} fillRule="evenodd" />}
        {outcome === "port_only" && <><circle cx="6" cy="6" r="4.5" /><circle cx="6" cy="6" r="1.5" fill={color} /></>}
        {outcome === "unreachable" && <path d="M2 2l8 8M10 2l-8 8" strokeWidth="2" />}
      </svg>
      {label}
    </span>
  );
}

const BASIS: Record<Basis, string> = {
  verified: "confirmed by its tool",
  reported: "reported by a tool",
  configured: "entered by hand",
  inferred: "inferred",
  unknown: "not known",
};
const AGE: Record<Freshness, string> = { current: "", ageing: "getting old", undated: "", stale: "out of date" };

export function Standing({ of }: { of: { basis: Basis; freshness: Freshness; as_of: string | null } }) {
  return (
    <span>
      {[BASIS[of.basis], AGE[of.freshness]].filter(Boolean).join(", ")}
      {of.as_of && (
        <>
          {" "}
          <Time value={of.as_of} age />
        </>
      )}
    </span>
  );
}

export function Reasons({ reasons }: { reasons: RouteReason[] }) {
  return (
    <ul className="space-y-3">
      {reasons.map((reason) => (
        <li key={reason.message} className="border-l-2 border-crimson pl-3 leading-relaxed">
          {reason.message}
          {reason.remedy && <span className="muted block">{reason.remedy}</span>}
          <Actions actions={reason.actions} />
        </li>
      ))}
    </ul>
  );
}

/** What a step uses, in a few words: a tunnel by its kind, or the address on a network. */
function Mechanism({ step }: { step: RouteStep }) {
  const { tunnelById } = useWorkspace();
  const tunnel = step.tunnel_id ? tunnelById.get(step.tunnel_id) : undefined;
  if (tunnel && step.tunnel_state) {
    return (
      <>
        <span className="mt-1.5 flex items-center justify-center gap-1.5">
          <StateGlyph state={step.tunnel_state} /> {step.tunnel_state}
        </span>
        <span className="muted font-mono">{tunnelKind(tunnel)}</span>
      </>
    );
  }
  const word = { attached: "attached", gateway: "by gateway", beyond: "assumed", delivery: "on that network", member: "on that network", tunnel: "tunnel" };
  return <span className="mt-1.5 block">{word[step.kind]}</span>;
}

function lineOf(step: RouteStep) {
  if (step.blocked) return { borderColor: "#D62F32", borderStyle: "dotted" };
  const uncertain = step.doubts.length > 0;
  const color = step.tunnel_state ? STATE_COLOR[step.tunnel_state] : "#760D18";
  return { borderColor: color, borderStyle: uncertain ? "dashed" : "solid" };
}

/** A route as a line of stops. Networks are rounded, so a crossing from one to another shows. */
export function RouteLine({ route }: { route: ExplainedRoute }) {
  if (route.steps.length === 0) return <p>Both ends are the same.</p>;
  const stop = (place: RouteStep["to"]) => (
    <span className={`border bg-void px-3 py-1.5 ${place.type === "network" ? "rounded-full border-blood" : place.id ? "border-ivory/60" : "border-dashed border-ivory/60"}`}>
      {place.name}
    </span>
  );
  return (
    <ol className="flex flex-wrap items-start gap-y-4" aria-label="Stops">
      <li className="flex">{stop(route.steps[0].origin)}</li>
      {route.steps.map((step, index) => (
        <li key={index} className="flex items-start">
          <span className="w-36 text-center text-xs">
            <span className="mt-4 block border-t-2" style={lineOf(step)} />
            <Mechanism step={step} />
          </span>
          {stop(step.to)}
        </li>
      ))}
    </ol>
  );
}

const Notes = ({ title, items }: { title: string; items: string[] }) =>
  items.map((item) => (
    <p key={item} className="leading-relaxed">
      <span className="muted">{title}</span> {item}
    </p>
  ));

/** Every step with what it rests on, so nobody has to take the conclusion on trust. */
export function Steps({ route, current = null, onChoose }: { route: ExplainedRoute; current?: number | null; onChoose?: (step: number) => void }) {
  const path = useWorkspacePath();
  return (
    <ol className="space-y-5" aria-label="Steps">
      {route.steps.map((step, index) => (
        <li key={index} aria-current={index === current ? "step" : undefined} className={`grid grid-cols-[1.5rem_minmax(0,1fr)] transition-opacity ${current !== null && index !== current ? "opacity-60" : ""}`}>
          <span className={`font-mono text-xs leading-6 ${index === current ? "text-gold" : "muted"}`}>{index + 1}</span>
          <div className="space-y-1">
            {onChoose ? (
              <button type="button" className="break-words text-left leading-relaxed hover:text-gold" onClick={() => onChoose(index)}>
                {step.summary}
              </button>
            ) : (
              <p className="break-words leading-relaxed">{step.summary}</p>
            )}
            {step.blocked && <Reasons reasons={[step.blocked]} />}
            <Notes title="Doubt:" items={step.doubts} />
            <Actions actions={step.actions} />
            <Notes title="Limit:" items={step.restrictions} />
            <Notes title="Assumption:" items={step.assumptions} />
            <ul className="space-y-0.5 text-xs">
              {step.evidence.map((item) => (
                <li key={`${item.type}:${item.id}`} className="break-words">
                  <Link className="link" to={path("topology", { sel: `${item.type}:${item.id}` })}>
                    {item.label}
                  </Link>{" "}
                  <span className="muted">
                    <Standing of={item} />, source: {item.source}
                  </span>
                  <NotesOn id={item.id} />
                </li>
              ))}
              {step.evidence.length === 0 && <li className="muted">No record supports this step.</li>}
            </ul>
          </div>
        </li>
      ))}
    </ol>
  );
}
