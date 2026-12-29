import { useState } from "react";
import { useRemovalPreview, useWrite } from "../../api/queries";
import type { Provenance, RecordType } from "../../api/types";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ErrorNote, Loading } from "../../components/common";
import { words } from "../../graph/names";
import { useSelection, useWorkspace } from "../../state/workspace";

function RemoveDialog({ type, id, onClose }: { type: RecordType; id: string; onClose: () => void }) {
  const { operation } = useWorkspace();
  const [selection, select] = useSelection();
  const preview = useRemovalPreview(operation.id, type, id);
  const write = useWrite(operation.id);
  const plan = preview.data;
  const blocked = (plan?.blockers.length ?? 0) > 0;
  const remove = () =>
    write.mutate(
      { method: "DELETE", path: `/records/${type}/${id}` },
      { onSuccess: () => (selection?.id === id ? select(null) : onClose()) },
    );
  return (
    <ConfirmDialog
      title={plan ? `Remove ${plan.name}?` : `Remove this ${words(type)}?`}
      action={`Remove ${words(type)}`}
      ready={plan !== undefined && !blocked}
      busy={write.isPending}
      error={write.error}
      onConfirm={remove}
      onClose={onClose}
    >
      {preview.isPending && <Loading what="what depends on it" />}
      {preview.error && <ErrorNote error={preview.error} />}
      {blocked && (
        <div className="space-y-2 border-l-2 border-gold py-1 pl-3">
          <p className="font-medium">It cannot be removed yet</p>
          <ul className="space-y-1">
            {plan!.blockers.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
      {plan && !blocked && (
        <>
          {plan.also_removes.length > 0 && (
            <div>
              <p>These are part of it and go too:</p>
              <ul className="mt-2 max-h-40 overflow-y-auto font-mono text-xs leading-relaxed">
                {plan.also_removes.map((item) => (
                  <li key={item.id}>
                    {words(item.type)} {item.name}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {plan.notes > 0 && (
            <p>
              {plan.notes === 1 ? "One note is" : `${plan.notes} notes are`} lost with it. The log does not keep what notes say.
            </p>
          )}
          <p className="muted">This cannot be undone. Events keeps a copy of the values it held.</p>
        </>
      )}
    </ConfirmDialog>
  );
}

/** Only for records entered by hand. What a source reported is rejected instead. */
export function RemoveButton({ type, id, record, quiet = false, label }: { type: RecordType; id: string; record: Provenance; quiet?: boolean; label?: string }) {
  const { operation } = useWorkspace();
  const [asking, setAsking] = useState(false);
  if (record.last_observed_at !== null || operation.status === "archived") return null;
  return (
    <>
      <button type="button" className={quiet ? "btn btn-quiet" : "btn"} aria-label={label} onClick={() => setAsking(true)}>
        Remove
      </button>
      {asking && <RemoveDialog type={type} id={id} onClose={() => setAsking(false)} />}
    </>
  );
}
