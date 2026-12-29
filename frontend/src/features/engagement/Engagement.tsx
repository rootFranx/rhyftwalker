import type { ReactNode } from "react";
import { useScopeReport } from "../../api/queries";
import { useRecorder } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";
import { WINDOW } from "./scope";

function Ranges({ ranges, none }: { ranges: string[]; none: string }) {
  if (ranges.length === 0) return <span className="muted">{none}</span>;
  return (
    <ul className="space-y-0.5 font-mono">
      {ranges.map((range) => (
        <li key={range}>{range}</li>
      ))}
    </ul>
  );
}

/** What the work is, for whom, when, and what it may touch. */
export function Engagement() {
  const { operation } = useWorkspace();
  const open = useRecorder();
  const report = useScopeReport(operation.id).data;
  const { client, reference, starts_on, ends_on, description, rules_of_engagement, notes } = operation;
  const outside = report?.hosts.filter((item) => item.standing === "outside").length ?? 0;
  const excluded = report?.hosts.filter((item) => item.standing === "excluded").length ?? 0;
  const fact = (name: string, value: ReactNode) => (
    <div>
      <dt className="muted">{name}</dt>
      <dd className="mt-1 break-words">{value}</dd>
    </div>
  );
  const long = (name: string, value: string | null) =>
    value && (
      <details className="border-t border-blood/50 pt-3">
        <summary className="cursor-pointer hover:text-gold">{name}</summary>
        <p className="mt-2 max-w-prose whitespace-pre-wrap break-words leading-relaxed">{value}</p>
      </details>
    );
  return (
    <section aria-labelledby="engagement-heading" className="space-y-4 lg:col-span-2">
      <div className="flex items-center justify-between gap-4">
        <h2 id="engagement-heading" className="heading">
          Engagement
        </h2>
        {operation.status === "active" && (
          <button type="button" className="btn" onClick={() => open({ form: "engagement" })}>
            Edit engagement
          </button>
        )}
      </div>
      {description && <p className="max-w-prose leading-relaxed">{description}</p>}
      <dl className="grid gap-x-12 gap-y-5 sm:grid-cols-4">
        {fact("Client", client ? `${client}${reference ? `, ${reference}` : ""}` : (reference ?? <span className="muted">not recorded</span>))}
        {fact(
          "Dates",
          starts_on || ends_on ? (
            <>
              <span className="font-mono">
                {starts_on ?? "open"} – {ends_on ?? "open"}
              </span>
              {report && <span className="muted block">{WINDOW[report.window]}</span>}
            </>
          ) : (
            <span className="muted">not recorded</span>
          ),
        )}
        {fact("Included", <Ranges ranges={operation.included_ranges} none="no limit recorded" />)}
        {fact("Excluded", <Ranges ranges={operation.excluded_ranges} none="nothing" />)}
      </dl>
      {outside + excluded > 0 && (
        <p className="muted">
          Recorded hosts not covered: {[outside && `${outside} outside`, excluded && `${excluded} excluded`].filter(Boolean).join(", ")}.
        </p>
      )}
      {long("Rules of engagement", rules_of_engagement)}
      {long("Notes", notes)}
    </section>
  );
}
