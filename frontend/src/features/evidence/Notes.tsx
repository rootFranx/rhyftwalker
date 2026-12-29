import { useId, useState, type FormEvent } from "react";
import { useNotes, useWrite } from "../../api/queries";
import type { Note, RecordType } from "../../api/types";
import { ErrorNote, Time } from "../../components/common";
import { useWorkspace } from "../../state/workspace";

const LIMIT = 10_000;

function Editor({ label, text = "", action, busy, onSave, onCancel }: {
  label: string;
  text?: string;
  action: string;
  busy: boolean;
  onSave: (body: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [body, setBody] = useState(text);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (body.trim()) onSave(body);
  };
  return (
    <form onSubmit={submit} className="space-y-2">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <textarea id={id} className="field leading-relaxed" rows={4} maxLength={LIMIT} value={body} onChange={(e) => setBody(e.target.value)} autoFocus />
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy || !body.trim()}>
          {action}
        </button>
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Item({ note, readOnly }: { note: Note; readOnly: boolean }) {
  const { operation } = useWorkspace();
  const write = useWrite(operation.id);
  const [mode, setMode] = useState<"read" | "edit" | "remove">("read");
  const path = `/notes/${note.id}`;
  const done = { onSuccess: () => setMode("read") };
  if (mode === "edit") {
    return (
      <li>
        <Editor label="Edit note" text={note.body} action="Save note" busy={write.isPending} onCancel={() => setMode("read")} onSave={(body) => write.mutate({ method: "PATCH", path, body: { body } }, done)} />
        {write.error && <ErrorNote error={write.error} />}
      </li>
    );
  }
  return (
    <li className="space-y-1 border-l-2 border-ivory/60 pl-3">
      <p className="whitespace-pre-wrap break-words leading-relaxed">{note.body}</p>
      <div className="flex flex-wrap items-center gap-x-2 text-xs">
        <span className="muted">
          {note.author ?? "unknown"}, <Time value={note.edited_at ?? note.created_at} age />
          {note.edited_at && ", edited"}
        </span>
        {!readOnly && mode === "read" && (
          <>
            <button type="button" className="btn btn-quiet py-0.5 text-xs" onClick={() => setMode("edit")}>
              Edit note
            </button>
            <button type="button" className="btn btn-quiet py-0.5 text-xs" onClick={() => setMode("remove")}>
              Remove note
            </button>
          </>
        )}
      </div>
      {mode === "remove" && (
        <div className="flex flex-wrap items-center gap-2">
          <span>Remove it for good?</span>
          <button type="button" className="btn btn-danger" disabled={write.isPending} onClick={() => write.mutate({ method: "DELETE", path })}>
            Remove
          </button>
          <button type="button" className="btn" onClick={() => setMode("read")}>
            Keep
          </button>
        </div>
      )}
      {write.error && <ErrorNote error={write.error} />}
    </li>
  );
}

/** What operators wrote about a record. It is never mixed with what a source reports. */
export function Notes({ type, id }: { type: RecordType; id: string }) {
  const { operation } = useWorkspace();
  const notes = useNotes(operation.id);
  const write = useWrite(operation.id);
  const [adding, setAdding] = useState(false);
  const readOnly = operation.status === "archived";
  const own = notes.data?.filter((note) => note.entity_id === id) ?? [];
  return (
    <div className="space-y-3">
      {notes.error && <ErrorNote error={notes.error} />}
      {notes.data && own.length === 0 && !adding && <p className="muted">None.</p>}
      {own.length > 0 && (
        <ul className="space-y-4">
          {own.map((note) => (
            <Item key={note.id} note={note} readOnly={readOnly} />
          ))}
        </ul>
      )}
      {adding && (
        <Editor
          label="New note"
          action="Save note"
          busy={write.isPending}
          onCancel={() => setAdding(false)}
          onSave={(body) =>
            write.mutate({ method: "POST", path: "/notes", body: { entity_type: type, entity_id: id, body } }, { onSuccess: () => setAdding(false) })
          }
        />
      )}
      {write.error && <ErrorNote error={write.error} />}
      {!adding && !readOnly && (
        <button type="button" className="btn" onClick={() => setAdding(true)}>
          Add note
        </button>
      )}
    </div>
  );
}

/** The notes on something a route or an impact rests on, to be read where it matters. */
export function NotesOn({ id }: { id: string }) {
  const { operation } = useWorkspace();
  const own = useNotes(operation.id).data?.filter((note) => note.entity_id === id) ?? [];
  return own.map((note) => (
    <p key={note.id} className="mt-1 whitespace-pre-wrap break-words border-l-2 border-ivory/60 pl-2 leading-relaxed">
      {note.body} <span className="muted">(note by {note.author ?? "unknown"})</span>
    </p>
  ));
}
