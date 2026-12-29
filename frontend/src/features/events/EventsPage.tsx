import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useEventCount, useEvents, type EventFilter } from "../../api/queries";
import type { OperationEvent } from "../../api/types";
import { Empty, ErrorNote, Fact, Facts, Loading, Time } from "../../components/common";
import { formatTime } from "../../components/time";
import { refKey } from "../../graph/model";
import { words } from "../../graph/names";
import { useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { describeEvent, namesInLog, type Names } from "./describe";
import { EVENT_TYPES, REJECTED, TOPICS } from "./topics";

function EventRow({ event, past }: { event: OperationEvent; past: Names }) {
  const workspace = useWorkspace();
  const path = useWorkspacePath();
  const [expanded, setExpanded] = useState(false);
  const { summary, subject, rejected } = describeEvent(event, workspace, past);
  const lagSeconds = (Date.parse(event.ingested_at) - Date.parse(event.occurred_at)) / 1000;
  return (
    <li className="relative border-l border-blood pb-1 pl-6">
      <span
        aria-hidden="true"
        className={`absolute -left-[5px] top-3.5 size-[9px] ${rejected ? "border-2 border-crimson bg-void" : event.source === "user" ? "bg-ivory" : "bg-ember"}`}
      />
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
        className="grid w-full gap-x-6 py-2 text-left hover:text-gold sm:grid-cols-[5rem_minmax(0,1fr)_auto]"
      >
        <span className="font-mono text-xs leading-5">{formatTime(event.occurred_at).slice(11)}</span>
        <span className="min-w-0 break-words">{summary}</span>
        <span className="muted text-xs leading-5">
          {lagSeconds > 60 && "logged later, "}
          {event.actor ?? event.source}
        </span>
      </button>
      {expanded && (
        <div className="mb-3 space-y-3 border-l-2 border-blood bg-surface p-4 sm:ml-[6.5rem]">
          <Facts>
            <Fact name="Event">
              <span className="font-mono text-xs">#{event.id} {event.event_type}</span>
            </Fact>
            <Fact name="By">{event.actor ?? (event.source === "user" ? "not recorded" : event.source)}</Fact>
            <Fact name="Occurred">
              <Time value={event.occurred_at} />
            </Fact>
            <Fact name="Logged">
              <Time value={event.ingested_at} />
            </Fact>
          </Facts>
          <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-ivory/80">
            {JSON.stringify(event.payload, null, 2)}
          </pre>
          <p className="flex flex-wrap gap-x-5 gap-y-1">
            {subject && (
              <Link className="link" to={path("topology", { sel: refKey(subject) })}>
                Show on topology
              </Link>
            )}
            {event.entity_id && event.entity_type !== "operation" && (
              <Link className="link" to={path("events", { record: event.entity_id })}>
                Everything about this {words(event.entity_type ?? "record")}
              </Link>
            )}
          </p>
        </div>
      )}
    </li>
  );
}

/** The start of a local day, or of the one after it, as the API wants it: with an offset. */
function dayStart(day: string | null, after = 0): string | undefined {
  const [year, month, date] = (day ?? "").split("-").map(Number);
  const start = new Date(year!, month! - 1, date! + after);
  return Number.isNaN(start.getTime()) ? undefined : start.toISOString();
}

const FILTERS = ["q", "type", "source", "since", "until", "record"];

export default function EventsPage() {
  const workspace = useWorkspace();
  const [params, update] = useViewParams();
  const type = params.get("type") ?? "";
  const source = params.get("source") ?? "";
  // The server searches the whole log, so nothing is filtered here.
  const filter: EventFilter = {
    q: params.get("q") ?? undefined,
    event_type: TOPICS[type]?.types ?? (type && type !== REJECTED ? [type] : undefined),
    not_applied: type === REJECTED ? "true" : undefined,
    source: source || undefined,
    since: dayStart(params.get("since")),
    until: dayStart(params.get("until"), 1),
    record_id: params.get("record") ?? undefined,
  };
  const filtered = FILTERS.some((name) => params.get(name));
  const events = useEvents(workspace.operation.id, filter);
  const count = useEventCount(workspace.operation.id, filter);
  const all = useMemo(() => events.data?.pages.flat() ?? [], [events.data]);
  const past = useMemo(() => namesInLog(all), [all]);
  const days = new Map<string, OperationEvent[]>();
  for (const event of all) {
    const day = formatTime(event.occurred_at).slice(0, 10);
    days.set(day, [...(days.get(day) ?? []), event]);
  }
  const total = count.data?.total;

  return (
    <div className="mx-auto max-w-4xl p-6 lg:p-10">
      <header className="mb-8 space-y-4">
        <div>
          <h2 className="text-xl font-medium">Events</h2>
          <p className="muted mt-1" role="status">
            {total === undefined
              ? "Counting…"
              : `${total.toLocaleString("en")} ${total === 1 ? "event" : "events"}${filtered ? (total === 1 ? " matches" : " match") : ""}${total > all.length ? `, latest ${all.length} shown` : ""}`}
          </p>
        </div>
        <form
          role="search"
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            update({ q: String(new FormData(e.currentTarget).get("q")).trim() });
          }}
        >
          <input key={params.get("q")} type="search" name="q" aria-label="Search all events" placeholder="Name, address, tool, person or word" className="field min-w-52 flex-1" maxLength={200} defaultValue={params.get("q") ?? ""} />
          <button type="submit" className="btn btn-primary">
            Search
          </button>
        </form>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <label className="flex items-center gap-2">
            <span className="muted">Show</span>
            <select className="field" value={type} onChange={(e) => update({ type: e.target.value })}>
              <option value="">everything</option>
              <option value={REJECTED}>state reports not applied</option>
              {Object.entries(TOPICS).map(([id, topic]) => (
                <option key={id} value={id}>
                  {topic.label}
                </option>
              ))}
              <optgroup label="One kind">
                {[...new Set([...EVENT_TYPES, ...(type && !TOPICS[type] && type !== REJECTED ? [type] : [])])].map((item) => (
                  <option key={item} value={item}>
                    {words(item)}
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
          <label className="flex items-center gap-2">
            <span className="muted">from</span>
            <select className="field" value={source} onChange={(e) => update({ source: e.target.value })}>
              <option value="">anyone</option>
              <option value="user">people</option>
              <option value="adapter">tools and scans</option>
              <option value="system">RHYFTWALKER</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            <span className="muted">since</span>
            <input type="date" className="field font-mono" value={params.get("since") ?? ""} onChange={(e) => update({ since: e.target.value })} />
          </label>
          <label className="flex items-center gap-2">
            <span className="muted">until</span>
            <input type="date" className="field font-mono" value={params.get("until") ?? ""} onChange={(e) => update({ until: e.target.value })} />
          </label>
          {filtered && (
            <button type="button" className="btn btn-quiet" onClick={() => update(Object.fromEntries(FILTERS.map((name) => [name, null])))}>
              Clear
            </button>
          )}
        </div>
        {params.get("record") && <p className="muted">Only what mentions one record.</p>}
      </header>
      {events.isPending && <Loading what="events" />}
      {events.error && <ErrorNote error={events.error} retry={() => events.refetch()} />}
      {events.data && all.length === 0 && <Empty title="No event in the whole log matches" />}
      {[...days].map(([day, items]) => (
        <section key={day} aria-label={day} className="mb-8">
          <h3 className="mb-3 font-mono text-xs text-ivory/65">{day}</h3>
          <ol>
            {items.map((event) => (
              <EventRow key={event.id} event={event} past={past} />
            ))}
          </ol>
        </section>
      ))}
      {events.hasNextPage && (
        <button type="button" className="btn" disabled={events.isFetchingNextPage} onClick={() => events.fetchNextPage()}>
          {events.isFetchingNextPage ? "Loading…" : "Load older events"}
        </button>
      )}
    </div>
  );
}
