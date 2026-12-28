import { FILTERS, toggleHidden } from "../../graph/filter";

interface Props {
  hidden: Set<string>;
  left: number;
  total: number;
  onChange: (value: string | null) => void;
}

export function FilterMenu({ hidden, left, total, onChange }: Props) {
  return (
    <details className="group relative bg-void">
      <summary className={`btn cursor-pointer list-none [&::-webkit-details-marker]:hidden ${hidden.size ? "border-gold text-gold" : ""}`}>
        Filter{hidden.size > 0 && <span className="font-mono text-xs">{left} of {total}</span>}
      </summary>
      <div className="absolute left-0 top-full z-10 mt-1 max-h-[65vh] w-56 space-y-4 overflow-y-auto border border-blood bg-surface p-4">
        {FILTERS.map(({ title, options }) => (
          <fieldset key={title} className="space-y-1.5">
            <legend className="muted mb-1.5 text-xs">{title}</legend>
            {options.map(([token, name]) => (
              <label key={token} className="flex items-center gap-2.5">
                <input type="checkbox" className="size-4 accent-ember" checked={!hidden.has(token)} onChange={() => onChange(toggleHidden(hidden, token))} />
                {name}
              </label>
            ))}
          </fieldset>
        ))}
        <button type="button" className="btn w-full" disabled={hidden.size === 0} onClick={() => onChange(null)}>
          Show everything
        </button>
      </div>
    </details>
  );
}
