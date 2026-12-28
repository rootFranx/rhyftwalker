import { useMemo } from "react";
import { useEvents } from "../../api/queries";
import { ErrorNote, Loading, Time } from "../../components/common";
import { describeEvent, namesInLog } from "../events/describe";

const NOTHING = { hostById: new Map(), networkById: new Map(), tunnelById: new Map() };

export function DeletedHistory({ operationId }: { operationId: string }) {
  const events = useEvents(operationId);
  const past = useMemo(() => namesInLog(events.data?.pages.flat() ?? []), [events.data]);
  if (events.isPending) return <Loading what="history" />;
  if (events.error) return <ErrorNote error={events.error} />;
  return (
    <div className="mt-2 space-y-3 border-l border-blood pl-4">
      <ol className="space-y-2">
        {events.data.pages.flat().map((event) => (
          <li key={event.id} className="grid gap-x-4 sm:grid-cols-[max-content_1fr]">
            <Time value={event.occurred_at} />
            <span className="min-w-0 break-words">{describeEvent(event, NOTHING, past).summary}</span>
          </li>
        ))}
      </ol>
      {events.hasNextPage && (
        <button type="button" className="btn" disabled={events.isFetchingNextPage} onClick={() => void events.fetchNextPage()}>
          Load older events
        </button>
      )}
    </div>
  );
}
