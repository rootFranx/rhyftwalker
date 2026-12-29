import { useEffect, useRef } from "react";
import { useAlerts, useAttention, useWrite } from "../../api/queries";
import type { Alert, AttentionItem, Severity } from "../../api/types";
import { Actions } from "../../components/actions";
import { ErrorNote, Loading, Time } from "../../components/common";
import { useWorkspace } from "../../state/workspace";

/** Shape plus word, like every other mark. */
export function SeverityMark({ severity }: { severity: Severity }) {
  const color = { critical: "#D62F32", warning: "#F5C76B", notice: "#F5EEE5" }[severity];
  return (
    <svg viewBox="0 0 12 12" className="mt-1 size-3 shrink-0" role="img" aria-label={severity}>
      {severity === "critical" && <path d="M6 .5 11.5 11H.5z" fill={color} />}
      {severity === "warning" && <path d="M6 1 11 6l-5 5-5-5z" fill="none" stroke={color} strokeWidth="1.75" />}
      {severity === "notice" && <circle cx="6" cy="6" r="4" fill="none" stroke={color} strokeWidth="1.5" />}
    </svg>
  );
}

function useAcknowledge() {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const acknowledge = (alerts: Alert[]) =>
    write.mutate({
      method: "POST",
      path: "/alerts/acknowledge",
      // Which occurrence was seen, so one raised again in the meantime is not covered.
      body: { operation_id: operation.id, alerts: alerts.map((a) => ({ id: a.id, occurrence: a.occurrences })) },
    });
  return { ...write, acknowledge, possible: operation.status === "active" };
}

const isNew = (item: AttentionItem) => item.alert !== null && item.alert.acknowledged_at === null;

/** One thing to deal with: what, why, since when, and what to do about it. */
export function AttentionRow({ item, onLeave }: { item: AttentionItem; onLeave?: () => void }) {
  const { acknowledge, possible, isPending, error } = useAcknowledge();
  const { alert } = item;
  return (
    <li className="grid grid-cols-[0.75rem_minmax(0,1fr)] gap-x-3 border-b border-blood/50 py-4">
      <SeverityMark severity={item.severity} />
      <div className="min-w-0 space-y-1">
        <p className="break-words font-medium">{item.title}</p>
        {item.context.map((line) => (
          <p key={line} className="muted break-words leading-relaxed">
            {line}
          </p>
        ))}
        {item.since && (
          <p className="muted text-xs">
            Since <Time value={item.since} age />
            {alert && alert.occurrences > 1 && `, for the ${alert.occurrences}${ordinal(alert.occurrences)} time`}
            {alert?.acknowledged_at && `, acknowledged by ${alert.acknowledged_by ?? "someone"}`}
          </p>
        )}
        <Actions actions={item.actions} onUse={onLeave} />
        {alert && !alert.acknowledged_at && possible && (
          <button type="button" className="btn btn-quiet -ml-1.5" aria-label={`Acknowledge: ${item.title}`} disabled={isPending} onClick={() => acknowledge([alert])}>
            Acknowledge
          </button>
        )}
        {error && <ErrorNote error={error} />}
      </div>
    </li>
  );
}

const ordinal = (n: number) => (n % 100 > 10 && n % 100 < 14 ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th"));

/** What nobody has seen yet, on every page. Out-of-date records are no reason to interrupt. */
export function AlertStrip({ onOpen }: { onOpen: () => void }) {
  const { operation } = useWorkspace();
  const { acknowledge, possible, isPending } = useAcknowledge();
  const items = (useAttention(operation.id).data ?? []).filter((item) => isNew(item) && item.severity !== "notice");
  const [first] = items;
  if (!first) return null;
  return (
    <div role="alert" className="flex flex-wrap items-start gap-x-4 gap-y-1 border-b border-blood bg-surface px-5 py-2">
      <SeverityMark severity={first.severity} />
      <p className="min-w-0 flex-1 basis-60 break-words">{first.title}</p>
      <div className="flex gap-3">
        <button type="button" className="link" onClick={onOpen}>
          {items.length > 1 ? `Show all ${items.length}` : "Show"}
        </button>
        {possible && (
          <button type="button" className="link" disabled={isPending} onClick={() => acknowledge(items.map((item) => item.alert!))}>
            {items.length > 1 ? "Acknowledge all" : "Acknowledge"}
          </button>
        )}
      </div>
    </div>
  );
}

export function AlertsButton({ onOpen }: { onOpen: () => void }) {
  const { operation } = useWorkspace();
  const active = (useAttention(operation.id).data ?? []).filter((item) => item.alert);
  const unseen = active.filter(isNew).length;
  return (
    <button type="button" className={`btn ${unseen ? "border-crimson" : ""}`} onClick={onOpen}>
      Alerts
      <span className={`font-mono text-xs ${unseen ? "text-gold" : "text-ivory/65"}`}>
        {active.length}
        <span className="sr-only"> active, {unseen} not acknowledged</span>
      </span>
    </button>
  );
}

export function AlertsDrawer({ onClose }: { onClose: () => void }) {
  const { operation } = useWorkspace();
  const dialog = useRef<HTMLDialogElement>(null);
  const attention = useAttention(operation.id);
  const alerts = useAlerts(operation.id);
  const { acknowledge, possible, isPending } = useAcknowledge();
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const close = () => dialog.current?.close();
  const active = attention.data?.filter((item) => item.alert) ?? [];
  const unseen = active.filter(isNew).map((item) => item.alert!);
  const ended = alerts.data?.filter((alert) => alert.status !== "active") ?? [];
  const error = attention.error ?? alerts.error;
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby="alerts-title"
      className="m-0 ml-auto h-dvh max-h-none w-full max-w-lg overflow-y-auto border-l border-blood bg-surface p-0
        text-ivory backdrop:bg-void/70"
    >
      <div className="space-y-6 p-6">
        <header className="flex items-center justify-between gap-4">
          <h2 id="alerts-title" className="text-lg font-medium">
            Alerts
          </h2>
          <button type="button" className="btn btn-quiet" onClick={close}>
            Close
          </button>
        </header>
        {error && <ErrorNote error={error} />}
        {!attention.data && !error && <Loading what="alerts" />}
        {attention.data && active.length === 0 && <p className="muted">Nothing is wrong that the records could show.</p>}
        {unseen.length > 1 && possible && (
          <button type="button" className="btn" disabled={isPending} onClick={() => acknowledge(unseen)}>
            Acknowledge all {unseen.length}
          </button>
        )}
        {active.length > 0 && (
          <ul aria-label="Active alerts">
            {active.map((item) => (
              <AttentionRow key={item.key} item={item} onLeave={close} />
            ))}
          </ul>
        )}
        {ended.length > 0 && (
          <section aria-labelledby="ended-heading">
            <h3 id="ended-heading" className="heading border-b border-blood pb-2">
              Over
            </h3>
            <ul>
              {ended.map((alert) => (
                <li key={alert.id} className="space-y-0.5 border-b border-blood/50 py-3">
                  <p className="break-words">{alert.summary}</p>
                  <p className="muted text-xs">
                    {alert.status === "recovered" ? "Recovered" : "Closed: no longer recorded or watched"}{" "}
                    {alert.ended_at && <Time value={alert.ended_at} age />}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </dialog>
  );
}
