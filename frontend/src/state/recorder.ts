import { createContext, useContext } from "react";

/** Which form the recording drawer should show. */
export type RecordRequest =
  | { form: "host" }
  | { form: "host-edit"; id: string }
  | { form: "network" }
  | { form: "network-edit"; id: string }
  | { form: "interface"; hostId?: string; networkId?: string }
  | { form: "interface-edit"; id: string }
  | { form: "tunnel"; sourceId?: string }
  | { form: "tunnel-edit"; id: string }
  | { form: "tunnel-state"; id: string }
  | { form: "dependency"; dependentId?: string };

export const RecorderContext = createContext<((request: RecordRequest) => void) | null>(null);

export function useRecorder() {
  const open = useContext(RecorderContext);
  if (!open) throw new Error("useRecorder must be used inside the workspace shell");
  return open;
}
