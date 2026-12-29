import { Link } from "react-router-dom";
import type { Action } from "../api/types";
import { useRecorder } from "../state/recorder";
import { useWorkspace, useWorkspacePath } from "../state/workspace";

/** The address bar keeps a host by its bare id. */
const place = (value: string | number) => String(value).replace(/^host:/, "");

/** What the backend suggests, as buttons that lead right there with everything known filled in. */
export function Actions({ actions, onUse }: { actions: Action[]; onUse?: () => void }) {
  const { operation } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  // An archived operation can be looked into, but not changed.
  const possible = actions.filter((action) => !action.form || operation.status === "active");
  if (possible.length === 0) return null;
  return (
    <span className="mt-2 flex flex-wrap gap-2">
      {possible.map(({ label, form, page, values }) => {
        const key = `${label} ${JSON.stringify(values)}`;
        if (page) {
          const params = Object.fromEntries(
            Object.entries(values).map(([name, value]) => [name, name === "from" || name === "to" ? place(value) : String(value)]),
          );
          return (
            <Link key={key} className="btn" to={path(page, params)} onClick={onUse}>
              {label}
            </Link>
          );
        }
        const { id, ...rest } = values;
        return (
          <button
            key={key}
            type="button"
            className="btn"
            onClick={() => {
              onUse?.();
              open({ form: form!, id: id === undefined ? undefined : String(id), values: rest });
            }}
          >
            {label}
          </button>
        );
      })}
    </span>
  );
}
