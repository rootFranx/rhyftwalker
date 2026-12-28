import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useCreateOperation, useOperations } from "../../api/queries";
import { ErrorNote, Loading, Time } from "../../components/common";
import { Field } from "../../components/form";

export function OperationsPage() {
  const operations = useOperations();
  const create = useCreateOperation();
  const navigate = useNavigate();
  const [name, setName] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(name, { onSuccess: (operation) => navigate(`/operations/${operation.id}/overview`) });
  };

  return (
    <main className="mx-auto grid min-h-dvh max-w-5xl content-start gap-x-16 gap-y-12 px-6 py-16 md:grid-cols-[1fr_20rem] md:py-28">
      <header className="md:col-span-2">
        <h1 className="text-4xl font-medium tracking-tight">RHYFTWALKER</h1>
        <p className="muted mt-3 max-w-prose text-base leading-relaxed">
          What your pivots reach, what they depend on, and what breaks when one goes down.
        </p>
      </header>
      <section aria-labelledby="operations-heading">
        <h2 id="operations-heading" className="heading border-b border-blood pb-3">
          Operations
        </h2>
        {operations.isPending && <Loading what="operations" />}
        {operations.error && (
          <div className="py-4">
            <ErrorNote error={operations.error} retry={() => operations.refetch()} />
          </div>
        )}
        {operations.data?.length === 0 && (
          <p className="muted py-4">None yet. Create one to start recording infrastructure.</p>
        )}
        <ul>
          {[...(operations.data ?? [])].reverse().map((operation) => (
            <li key={operation.id} className="border-b border-blood/50">
              <Link
                to={`/operations/${operation.id}/overview`}
                className="group flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-4"
              >
                <span className="text-lg group-hover:text-gold">{operation.name}</span>
                <span className="muted flex gap-4 text-xs">
                  {operation.status === "archived" && "archived"}
                  <Time value={operation.created_at} />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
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
          {create.error && <ErrorNote error={create.error} />}
          <button type="submit" className="btn btn-primary" disabled={create.isPending}>
            Create operation
          </button>
        </form>
      </section>
    </main>
  );
}
