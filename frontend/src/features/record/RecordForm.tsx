import { useState, type FormEvent, type ReactNode } from "react";
import { useWrite, type WriteRequest } from "../../api/queries";
import { ErrorNote } from "../../components/common";
import { useWorkspace } from "../../state/workspace";

export const text = (form: FormData, name: string): string | null =>
  String(form.get(name) ?? "").trim() || null;

export function RecordForm({
  submitLabel,
  request,
  onSaved,
  children,
}: {
  submitLabel: string;
  request: (form: FormData) => WriteRequest;
  onSaved: (result: unknown) => void;
  children: ReactNode;
}) {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const [invalid, setInvalid] = useState<Error | null>(null);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setInvalid(null);
    try {
      write.mutate(request(new FormData(event.currentTarget)), { onSuccess: onSaved });
    } catch (error) {
      setInvalid(error as Error);
    }
  };

  const error = invalid ?? write.error;
  return (
    <form onSubmit={submit} className="space-y-5">
      {children}
      {error && <ErrorNote error={error} />}
      <button type="submit" className="btn btn-primary" disabled={write.isPending}>
        {write.isPending ? "Saving…" : submitLabel}
      </button>
    </form>
  );
}
