import { createContext, useContext } from "react";
import type { ActionForm } from "../api/types";

export type FormName =
  | ActionForm
  | "network"
  | "dependency"
  | "dependency-edit"
  | "host-merge"
  | "scope"
  | "scope-edit"
  | "integration";

/** What to fill a form in with, by the names of its fields. */
export type FormValues = Record<string, string | number | undefined>;

/** Which form the recording drawer should show. */
export interface RecordRequest {
  form: FormName;
  /** The record it edits. */
  id?: string;
  /** Goes before what is recorded, and can still be changed. */
  values?: FormValues;
}

export const RecorderContext = createContext<((request: RecordRequest) => void) | null>(null);

export function useRecorder() {
  const open = useContext(RecorderContext);
  if (!open) throw new Error("useRecorder must be used inside the workspace shell");
  return open;
}
