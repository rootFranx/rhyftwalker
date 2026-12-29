import { useEffect, useRef } from "react";
import type { RecordRequest } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";
import { EngagementForm } from "../engagement/EngagementForm";
import { HostMergeForm, IntegrationForm, NetworkMergeForm, ScopeEditForm, ScopeForm } from "./sourceForms";
import {
  DependencyForm,
  HostForm,
  InterfaceForm,
  NetworkForm,
  RouteForm,
  TunnelForm,
  TunnelStateForm,
} from "./forms";

const TITLES: Record<RecordRequest["form"], string> = {
  host: "Record a host",
  "host-edit": "Edit host",
  network: "Record a network",
  "network-edit": "Edit network",
  interface: "Record an interface",
  "interface-edit": "Edit interface",
  tunnel: "Record a tunnel",
  "tunnel-edit": "Edit tunnel",
  "tunnel-state": "Report tunnel state",
  route: "Record a route",
  "route-edit": "Edit route",
  engagement: "Edit engagement",
  dependency: "Record a dependency",
  "dependency-edit": "Correct dependency",
  "host-merge": "Merge two hosts",
  "network-merge": "Merge two networks",
  scope: "Authorise a range",
  "scope-edit": "Edit range",
  integration: "Connect a tool",
  "integration-edit": "Edit connection",
};

function Form({ request: { form, id, values }, onSaved }: { request: RecordRequest; onSaved: () => void }) {
  const common = { values, onSaved };
  // Every form that edits something is opened with the record it edits.
  const record = id ?? "";
  switch (form) {
    case "host":
    case "host-edit":
      return <HostForm id={id} {...common} />;
    case "network":
    case "network-edit":
      return <NetworkForm id={id} {...common} />;
    case "interface":
    case "interface-edit":
      return <InterfaceForm id={id} {...common} />;
    case "tunnel":
    case "tunnel-edit":
      return <TunnelForm id={id} {...common} />;
    case "tunnel-state":
      return <TunnelStateForm id={record} {...common} />;
    case "route":
    case "route-edit":
      return <RouteForm id={id} {...common} />;
    case "engagement":
      return <EngagementForm onSaved={onSaved} />;
    case "dependency":
    case "dependency-edit":
      return <DependencyForm id={id} {...common} />;
    case "host-merge":
      return <HostMergeForm id={record} onSaved={onSaved} />;
    case "network-merge":
      return <NetworkMergeForm id={record} {...common} />;
    case "scope":
      return <ScopeForm {...common} />;
    case "scope-edit":
      return <ScopeEditForm id={record} onSaved={onSaved} />;
    case "integration":
    case "integration-edit":
      return <IntegrationForm id={id} onSaved={onSaved} />;
  }
}

export function RecordDrawer({ request, onClose }: { request: RecordRequest; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { operation } = useWorkspace();
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby="record-title"
      className="m-0 ml-auto h-dvh max-h-none w-full max-w-md overflow-y-auto border-l border-blood bg-surface p-0
        text-ivory backdrop:bg-void/70"
    >
      <div className="p-6">
        <header className="mb-6 flex items-center justify-between gap-4">
          <h2 id="record-title" className="text-lg font-medium">
            {TITLES[request.form]}
          </h2>
          <button type="button" className="btn btn-quiet" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </header>
        {operation.status === "archived" ? (
          <p>This operation is archived, so nothing in it can be changed. Restore it from the list of operations first.</p>
        ) : (
          <Form request={request} onSaved={() => dialog.current?.close()} />
        )}
      </div>
    </dialog>
  );
}
