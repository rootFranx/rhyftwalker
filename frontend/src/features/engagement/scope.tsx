import { useScopeCheck, useScopeReport } from "../../api/queries";
import type { EngagementWindow, ScopeStanding } from "../../api/types";
import { useWorkspace } from "../../state/workspace";

const STANDING: Record<ScopeStanding, string> = {
  excluded: "excluded from the engagement",
  outside: "outside the engagement",
  partly_outside: "partly outside the engagement",
  partly_excluded: "partly excluded from the engagement",
  included: "inside the engagement",
  unstated: "no ranges recorded for the engagement",
};
const STOPS: ScopeStanding[] = ["excluded", "outside", "partly_outside"];

export const WINDOW: Record<EngagementWindow, string> = {
  unset: "no dates recorded",
  before: "not started yet",
  open: "running",
  after: "over",
};

/** How a record stands to the engagement. Undefined while it is simply inside. */
export function useStanding(kind: "hosts" | "networks" | "scan_ranges", id: string): ScopeStanding | undefined {
  const { operation } = useWorkspace();
  return useScopeReport(operation.id).data?.[kind].find((item) => item.id === id)?.standing;
}

export function StandingMark({ standing }: { standing: ScopeStanding | undefined }) {
  if (!standing || standing === "included" || standing === "unstated") return null;
  return (
    <span className={`inline-block border px-2 py-0.5 text-xs ${STOPS.includes(standing) ? "border-crimson" : "border-gold"}`}>
      {STANDING[standing].charAt(0).toUpperCase() + STANDING[standing].slice(1)}
    </span>
  );
}

/** What the server will say to a scan of this range, before it is asked for one. */
export function ScanAllowed({ cidr, exclusions = [] }: { cidr: string; exclusions?: string[] }) {
  const { operation } = useWorkspace();
  const check = useScopeCheck(operation.id, cidr, exclusions);
  if (!cidr || check.isPending) return null;
  if (check.error) {
    return (
      <p role="status" className="border-l-2 border-crimson py-1 pl-3">
        {check.error.message}
      </p>
    );
  }
  const { allowed, detail, standing, addresses } = check.data;
  return (
    <p role="status" className={`border-l-2 py-1 pl-3 leading-relaxed ${allowed ? "border-ember" : "border-crimson"}`}>
      {allowed
        ? `${addresses.toLocaleString("en")} ${addresses === 1 ? "address" : "addresses"} would be contacted${standing === "partly_excluded" ? ". The rest is excluded from the engagement" : ""}.`
        : `This would be refused. ${detail}`}
    </p>
  );
}
