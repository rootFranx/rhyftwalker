import type { Operation } from "../../api/types";
import { Field } from "../../components/form";
import { useWorkspace } from "../../state/workspace";
import { RecordForm, text } from "../record/RecordForm";

const lines = (form: FormData, name: string) =>
  String(form.get(name) ?? "").split(/[\s,]+/).filter(Boolean);

/** The fields as the API takes them. */
export const engagementOf = (form: FormData) => ({
  client: text(form, "client"),
  reference: text(form, "reference"),
  description: text(form, "description"),
  starts_on: text(form, "starts_on"),
  ends_on: text(form, "ends_on"),
  included_ranges: lines(form, "included_ranges"),
  excluded_ranges: lines(form, "excluded_ranges"),
  rules_of_engagement: text(form, "rules_of_engagement"),
  notes: text(form, "notes"),
});

export function EngagementFields({ of }: { of?: Operation }) {
  const long = (name: "description" | "rules_of_engagement" | "notes", label: string, rows: number, hint?: string) => (
    <Field label={label} hint={hint}>
      {(field) => <textarea {...field} name={name} rows={rows} className="field" maxLength={20000} defaultValue={of?.[name] ?? ""} />}
    </Field>
  );
  const ranges = (name: "included_ranges" | "excluded_ranges", label: string, hint: string, placeholder: string) => (
    <Field label={label} hint={hint}>
      {(field) => <textarea {...field} name={name} rows={3} className="field font-mono" placeholder={placeholder} defaultValue={of?.[name].join("\n")} />}
    </Field>
  );
  return (
    <>
      <Field label="Client">
        {(field) => <input {...field} name="client" className="field" maxLength={255} defaultValue={of?.client ?? ""} />}
      </Field>
      <Field label="Reference" hint="A contract, order or ticket number.">
        {(field) => <input {...field} name="reference" className="field" maxLength={255} defaultValue={of?.reference ?? ""} />}
      </Field>
      {long("description", "What it is about", 2)}
      <div className="grid grid-cols-2 gap-4">
        <Field label="Starts on">
          {(field) => <input {...field} name="starts_on" type="date" className="field font-mono" defaultValue={of?.starts_on ?? ""} />}
        </Field>
        <Field label="Ends on">
          {(field) => <input {...field} name="ends_on" type="date" className="field font-mono" defaultValue={of?.ends_on ?? ""} />}
        </Field>
      </div>
      <p className="muted text-xs leading-relaxed">Outside these dates no scan is started, and one that is running ends.</p>
      {ranges("included_ranges", "Included ranges", "One per line. Only these can be scanned. Empty means no limit was recorded.", "10.10.0.0/16")}
      {ranges("excluded_ranges", "Excluded ranges", "Never contacted by a scan, even inside an included range.", "10.10.20.1")}
      {long("rules_of_engagement", "Rules of engagement", 6)}
      {long("notes", "Notes", 4, "For yourself. Anyone who can open this operation can read them.")}
    </>
  );
}

export function EngagementForm({ onSaved }: { onSaved: () => void }) {
  const { operation } = useWorkspace();
  return (
    <RecordForm
      submitLabel="Save engagement"
      onSaved={onSaved}
      request={(form) => ({ method: "PATCH", path: `/operations/${operation.id}`, body: engagementOf(form) })}
    >
      <EngagementFields of={operation} />
    </RecordForm>
  );
}
