import { useState } from "react";
import { useDeleteOperation, useOperationContents } from "../../api/queries";
import type { Operation } from "../../api/types";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ErrorNote, Loading } from "../../components/common";
import { Field } from "../../components/form";

const NAMES: [key: string, one: string, many: string][] = [
  ["hosts", "host", "hosts"],
  ["networks", "network", "networks"],
  ["interfaces", "interface", "interfaces"],
  ["tunnels", "tunnel", "tunnels"],
  ["dependencies", "dependency", "dependencies"],
];

/** The records a person would name. The rest is bookkeeping about them. */
export function counted(contents: Record<string, number>): string {
  const parts = NAMES.filter(([key]) => contents[key]).map(([key, one, many]) => `${contents[key]} ${contents[key] === 1 ? one : many}`);
  if (parts.length === 0) return "No records";
  return parts.length === 1 ? parts[0]! : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

export function DeleteOperation({ operation, onClose }: { operation: Operation; onClose: () => void }) {
  const contents = useOperationContents(operation.id);
  const remove = useDeleteOperation(operation.id);
  const [typed, setTyped] = useState("");
  const [erase, setErase] = useState(false);
  return (
    <ConfirmDialog
      title={`Delete ${operation.name} for good?`}
      action={erase ? "Delete operation and history" : "Delete operation"}
      ready={typed === operation.name && contents.data !== undefined}
      busy={remove.isPending}
      error={remove.error}
      onConfirm={() => remove.mutate({ confirm_name: typed, erase_history: erase })}
      onClose={onClose}
    >
      {contents.isPending && <Loading what="contents" />}
      {contents.error && <ErrorNote error={contents.error} />}
      {contents.data && (
        <p>
          {counted(contents.data)} will be removed, with everything your sources reported about them. This cannot be undone.
          To keep it, leave it archived.
        </p>
      )}
      <label className="flex items-start gap-3">
        <input type="checkbox" className="mt-1 accent-ember" checked={erase} onChange={(e) => setErase(e.target.checked)} />
        <span>
          Erase its event history too
          <span className="muted block">
            {contents.data ? `${contents.data.events} events. ` : ""}Only the date and the counts stay. Backups made earlier still hold a copy.
          </span>
        </span>
      </label>
      <Field label={`Type ${operation.name} to confirm`}>
        {(field) => <input {...field} className="field" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />}
      </Field>
    </ConfirmDialog>
  );
}
