import { useId, type ReactNode } from "react";
import { hostName, networkName, shortId } from "../graph/names";
import { useWorkspace } from "../state/workspace";

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: (props: { id: string; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      {children({ id, "aria-describedby": hint ? `${id}-hint` : undefined })}
      {hint && (
        <p id={`${id}-hint`} className="muted text-xs leading-relaxed">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Appends the short id only where two hosts share a name. */
export function useHostOptions(): { value: string; label: string }[] {
  const { hosts } = useWorkspace();
  const counts = new Map<string, number>();
  for (const host of hosts) counts.set(hostName(host), (counts.get(hostName(host)) ?? 0) + 1);
  return hosts
    .map((host) => {
      const name = hostName(host);
      return { value: host.id, label: counts.get(name)! > 1 ? `${name} [${shortId(host.id)}]` : name };
    })
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** Two networks can share a label and a range, so those also get the short id. */
function useNetworkOptions(): { value: string; label: string }[] {
  const { networks } = useWorkspace();
  const names = networks.map(networkName);
  return networks
    .map((network, index) => ({
      value: `network:${network.id}`,
      label: names.filter((name) => name === names[index]).length > 1 ? `${names[index]} [${shortId(network.id)}]` : names[index],
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

function Options({ options, exclude }: { options: { value: string; label: string }[]; exclude?: string | null }) {
  return options
    .filter((option) => option.value !== exclude)
    .map((option) => (
      <option key={option.value} value={option.value}>
        {option.label}
      </option>
    ));
}

/** Compact labelled picker for toolbars. With `networks`, a place can be a network too. */
export function HostPicker({
  label,
  value,
  onChange,
  placeholder,
  exclude,
  networks = false,
}: {
  label: string;
  value: string | null;
  onChange: (id: string | null) => void;
  placeholder: string;
  exclude?: string | null;
  networks?: boolean;
}) {
  const id = useId();
  const hostOptions = useHostOptions();
  const networkOptions = useNetworkOptions();
  const known = [...hostOptions, ...(networks ? networkOptions : [])];
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label htmlFor={id} className="whitespace-nowrap muted">
        {label}
      </label>
      <select id={id} className="field max-w-56" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">{placeholder}</option>
        {/* What was typed instead of picked. */}
        {value && !known.some((option) => option.value === value) && <option value={value}>{value}</option>}
        {networks ? (
          <>
            <optgroup label="Hosts">
              <Options options={hostOptions} exclude={exclude} />
            </optgroup>
            <optgroup label="Networks">
              <Options options={networkOptions} exclude={exclude} />
            </optgroup>
          </>
        ) : (
          <Options options={hostOptions} exclude={exclude} />
        )}
      </select>
    </div>
  );
}
