import { Link } from "react-router-dom";
import type { ExplainedRoute, Interpretation } from "../../api/types";
import { useWorkspacePath } from "../../state/workspace";
import { OutcomeMark, outcomeName, Reasons, Standing, Steps } from "../routes/parts";

interface Props {
  name?: string;
  meaning: Interpretation;
  route?: ExplainedRoute;
  /** The step being looked at, or null for the whole route. */
  step: number | null;
  onStep: (step: number | null) => void;
  /** Leads to the same question on the routes page. */
  compare: Record<string, string | null>;
}

/** What the route on the canvas rests on, and a way to walk along it. */
export function RoutePanel({ name, meaning, route, step, onStep, compare }: Props) {
  const path = useWorkspacePath();
  const count = route?.steps.length ?? 0;
  return (
    <aside aria-label="Route" className="panel space-y-4">
      <h2 className="heading">{name ? `${name} to ${meaning.label}` : meaning.label}</h2>
      {route ? (
        <>
          <p>
            <OutcomeMark outcome={route.outcome} label={outcomeName(route.outcome, !route.steps.some((item) => item.doubts.length > 0))} />
          </p>
          <p className="muted leading-relaxed">
            {route.outcome !== "unreachable" && `${route.carries}. `}Weakest evidence: <Standing of={route} />
          </p>
          {count > 1 && (
            <div role="group" aria-label="Walk along the route" className="flex items-center gap-1 border-y border-blood/60 py-2">
              <button type="button" className="btn px-2" disabled={step === null || step === 0} onClick={() => onStep(step! - 1)}>
                Back
              </button>
              <button type="button" className="btn px-2" disabled={step === count - 1} onClick={() => onStep(step === null ? 0 : step + 1)}>
                {step === null ? "Walk it" : "Next"}
              </button>
              <span role="status" className="muted flex-1 px-2">
                {step === null ? `${count} steps` : `Step ${step + 1} of ${count}`}
              </span>
              {step !== null && (
                <button type="button" className="btn btn-quiet" onClick={() => onStep(null)}>
                  Whole route
                </button>
              )}
            </div>
          )}
          <Steps route={route} current={step} onChoose={count > 1 ? onStep : undefined} />
        </>
      ) : (
        <Reasons reasons={meaning.reasons} />
      )}
      <Link className="link inline-block" to={path("routes", compare)}>
        Compare every route
      </Link>
    </aside>
  );
}
