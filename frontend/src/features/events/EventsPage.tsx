import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useEvents } from "../../api/queries";
import type { OperationEvent } from "../../api/types";
import { Empty, ErrorNote, Fact, Facts, Loading, Time } from "../../components/common";
import { formatTime } from "../../components/time";
import { refKey } from "../../graph/model";
import { words } from "../../graph/names";
import { useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { describeEvent, namesInLog, type Names } from "./describe";

const REJECTED = "rejected";
/** Kinds an operator asks for by what they are about, not by type name. */
const TOPICS: Record<string, { label: string; matches: (type: string) => boolean }> = {
  changes: {
    label: "changes made by hand",
    matches: (type) => /^(host|network|interface|tunnel|dependency)_(added|declared|updated|removed)$|^operation_|^record_(accepted|rejected|removed)$|^records_merged$/.test(type),
  },
  discovery: { label: "discovery and scans", matches: (type) => /^(discovery|scope)_/.test(type) },
  observations: { label: "what sources reported", matches: (type) => /^(record|records|observation|conflict)_/.test(type) },
  states: { label: "tunnel states", matches: (type) => type === "tunnel_state_reported" },
  tools: { label: "tunnel tools", matches: (type) => type.startsWith("integration_") },
};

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
          {subject && (
            <Link className="link mt-3 inline-block" to={path("topology", { sel: refKey(subject) })}>
              Show on topology
            </Link>
          )}
        </div>
      )}
    </li>
  );
}

export default function EventsPage() {
  const workspace = useWorkspace();
  const events = useEvents(workspace.operation.id);
  const [params, update] = useViewParams();
  const type = params.get("type");
  const all = useMemo(() => events.data?.pages.flat() ?? [], [events.data]);
  const past = useMemo(() => namesInLog(all), [all]);
  const types = [...new Set(all.map((event) => event.event_type))].sort();
  const shown = all.filter((event) =>
    type === REJECTED
      ? describeEvent(event, workspace).rejected
      : !type || (TOPICS[type]?.matches(event.event_type) ?? event.event_type === type),
  );
  const days = new Map<string, OperationEvent[]>();
  for (const event of shown) {
    const day = formatTime(event.occurred_at).slice(0, 10);
    days.set(day, [...(days.get(day) ?? []), event]);
  }

  return (
    <div className="mx-auto max-w-4xl p-6 lg:p-10">
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-medium">Events</h2>
          <p className="muted mt-1">
            {type ? `${shown.length} of ${all.length}` : all.length} loaded{events.hasNextPage ? ", older ones available" : ""}
          </p>
        </div>
        <label className="flex items-center gap-2">
          <span className="muted">Show</span>
          <select className="field" value={type ?? ""} onChange={(e) => update({ type: e.target.value })}>
            <option value="">everything</option>
            <option value={REJECTED}>state reports not applied</option>
            {Object.entries(TOPICS).map(([id, topic]) => (
              <option key={id} value={id}>
                {topic.label}
              </option>
            ))}
            <optgroup label="One kind">
              {types.map((item) => (
                <option key={item} value={item}>
                  {words(item)}
                </option>
              ))}
            </optgroup>
          </select>
        </label>
      </header>
      {events.isPending && <Loading what="events" />}
      {events.error && <ErrorNote error={events.error} retry={() => events.refetch()} />}
      {events.data && shown.length === 0 && <Empty title="No loaded event matches this filter" />}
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
