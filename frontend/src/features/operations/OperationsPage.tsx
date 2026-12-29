import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { request } from "../../api/client";
import { useAlertCounts, useCreateOperation, useDeletedOperations, useOperations, useUpdateOperation } from "../../api/queries";
import { setSession } from "../../api/session";
import type { AlertCount, DeletedOperation, Operation } from "../../api/types";
import { ErrorNote, Loading, Time } from "../../components/common";
import { Field } from "../../components/form";
import { EngagementFields, engagementOf } from "../engagement/EngagementForm";
import { DeleteOperation, counted } from "./DeleteOperation";
import { DeletedHistory } from "./DeletedHistory";

function OperationRow({ operation, alerts }: { operation: Operation; alerts?: AlertCount }) {
  const update = useUpdateOperation(operation.id);
  const [renaming, setRenaming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const archived = operation.status === "archived";

  const rename = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("name"));
    update.mutate({ name }, { onSuccess: () => setRenaming(false) });
  };
  return (
    <li className="border-b border-blood/50 py-4">
      {renaming ? (
        <form onSubmit={rename} className="flex flex-wrap items-center gap-2">
          <input name="name" aria-label="New name" className="field flex-1" defaultValue={operation.name} required maxLength={255} autoFocus />
          <button type="submit" className="btn btn-primary" disabled={update.isPending}>
            Rename
          </button>
          <button type="button" className="btn" onClick={() => setRenaming(false)}>
            Cancel
          </button>
        </form>
      ) : (
        <Link to={`/operations/${operation.id}/overview`} className="group flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <span className="min-w-0 break-words text-lg group-hover:text-gold">
            {operation.name}
            {operation.client && <span className="muted ml-3 text-sm">{operation.client}</span>}
          </span>
          <span className="muted flex gap-4 text-xs">
            {alerts && (
              <span className="text-gold">
                {alerts.active} {alerts.active === 1 ? "alert" : "alerts"}
              </span>
            )}
            <Time value={operation.created_at} />
          </span>
        </Link>
      )}
      {!renaming && (
        <div className="-ml-1.5 mt-1 flex flex-wrap gap-x-2">
          {archived ? (
            <>
              <button type="button" className="btn btn-quiet" aria-label={`Restore ${operation.name}`} disabled={update.isPending} onClick={() => update.mutate({ status: "active" })}>
                Restore
              </button>
              <button type="button" className="btn btn-quiet" aria-label={`Delete ${operation.name}`} onClick={() => setDeleting(true)}>
                Delete…
              </button>
            </>
          ) : (
            <>
              <button type="button" className="btn btn-quiet" aria-label={`Rename ${operation.name}`} onClick={() => setRenaming(true)}>
                Rename
              </button>
              <button type="button" className="btn btn-quiet" aria-label={`Archive ${operation.name}`} disabled={update.isPending} onClick={() => update.mutate({ status: "archived" })}>
                Archive
              </button>
            </>
          )}
        </div>
      )}
      {update.error && <ErrorNote error={update.error} />}
      {deleting && <DeleteOperation operation={operation} onClose={() => setDeleting(false)} />}
    </li>
  );
}

function DeletedRow({ item }: { item: DeletedOperation }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="border-b border-blood/50 py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <span className="min-w-0 break-words">{item.name ?? <span className="muted">Name and history erased</span>}</span>
        <Time value={item.deleted_at} />
      </div>
      <p className="muted mt-1 text-xs">{counted(item.removed)} removed</p>
      {item.history_kept && (
        <button type="button" className="btn btn-quiet -ml-1.5 mt-1" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide history" : "Show history"}
        </button>
      )}
      {open && <DeletedHistory operationId={item.operation_id} />}
    </li>
  );
}

function List({ id, title, hint, children }: { id: string; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="heading border-b border-blood pb-3">
        {title}
      </h2>
      {hint && <p className="muted pt-3">{hint}</p>}
      {children}
    </section>
  );
}

export function OperationsPage() {
  const operations = useOperations();
  const deleted = useDeletedOperations();
  const create = useCreateOperation();
  const alerts = useAlertCounts();
  const navigate = useNavigate();
  const [name, setName] = useState("");

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    create.mutate({ name, ...engagementOf(new FormData(event.currentTarget)) }, { onSuccess: (operation) => void navigate(`/operations/${operation.id}/overview`) });
  };
  // Forgotten here even if the server cannot be told.
  const signOut = () => void request("/session", { method: "DELETE" }).catch(() => undefined).finally(() => setSession(null));

  const newest = [...(operations.data ?? [])].reverse();
  const active = newest.filter((operation) => operation.status === "active");
  const archived = newest.filter((operation) => operation.status === "archived");
  return (
    <main className="mx-auto grid min-h-dvh max-w-5xl content-start gap-x-16 gap-y-12 px-6 py-16 md:grid-cols-[1fr_20rem] md:py-28">
      <header className="flex flex-wrap items-start justify-between gap-6 md:col-span-2">
        <div>
          <h1 className="text-4xl font-medium tracking-tight">RHYFTWALKER</h1>
          <p className="muted mt-3 max-w-prose text-base leading-relaxed">
            What your pivots reach, what they depend on, and what breaks when one goes down.
          </p>
        </div>
        <button type="button" className="btn" onClick={signOut}>
          Sign out
        </button>
      </header>
      <div className="space-y-12">
        <List id="operations-heading" title="Operations">
          {operations.isPending && <Loading what="operations" />}
          {operations.error && (
            <div className="py-4">
              <ErrorNote error={operations.error} retry={() => operations.refetch()} />
            </div>
          )}
          {operations.data && active.length === 0 && (
            <p className="muted py-4">
              {archived.length ? "None active." : "None yet. Create one to start recording infrastructure."}
            </p>
          )}
          <ul>
            {active.map((operation) => (
              <OperationRow key={operation.id} operation={operation} alerts={alerts.data?.find((item) => item.operation_id === operation.id)} />
            ))}
          </ul>
        </List>
        {archived.length > 0 && (
          <List id="archived-heading" title="Archived" hint="Kept whole and read-only. Their tools are not checked.">
            <ul>
              {archived.map((operation) => (
                <OperationRow key={operation.id} operation={operation} />
              ))}
            </ul>
          </List>
        )}
        {(deleted.data?.length ?? 0) > 0 && (
          <List id="deleted-heading" title="Deleted" hint="Their records are gone. This is what the event log still says.">
            <ul>
              {deleted.data!.map((item) => (
                <DeletedRow key={item.operation_id} item={item} />
              ))}
            </ul>
          </List>
        )}
      </div>
      <section aria-labelledby="create-heading">
        <h2 id="create-heading" className="heading border-b border-blood pb-3">
          New operation
        </h2>
        <form onSubmit={submit} className="space-y-4 pt-4">
          <Field label="Name">
            {(field) => (
              <input {...field} className="field" value={name} onChange={(e) => setName(e.target.value)} required maxLength={255} />
            )}
          </Field>
          <details className="group">
            <summary className="cursor-pointer hover:text-gold">Engagement details</summary>
            <div className="mt-4 space-y-5">
              <EngagementFields />
            </div>
          </details>
          {create.error && <ErrorNote error={create.error} />}
          <button type="submit" className="btn btn-primary" disabled={create.isPending}>
            Create operation
          </button>
        </form>
      </section>
    </main>
  );
}
