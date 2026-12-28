import { useEffect, useRef } from "react";
import type { RecordRequest } from "../../state/recorder";
import { useWorkspace } from "../../state/workspace";
import { HostMergeForm, IntegrationForm, NetworkMergeForm, ScopeEditForm, ScopeForm } from "./sourceForms";
import {
  DependencyForm,
  HostForm,
  InterfaceForm,
  NetworkForm,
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
  dependency: "Record a dependency",
  "dependency-edit": "Correct dependency",
  "host-merge": "Merge two hosts",
  "network-merge": "Merge two networks",
  scope: "Authorise a range",
  "scope-edit": "Edit range",
  integration: "Connect a tool",
  "integration-edit": "Edit connection",
};

function Form({ request, onSaved }: { request: RecordRequest; onSaved: () => void }) {
  switch (request.form) {
    case "host":
      return <HostForm onSaved={onSaved} />;
    case "host-edit":
      return <HostForm id={request.id} onSaved={onSaved} />;
    case "network":
      return <NetworkForm onSaved={onSaved} />;
    case "network-edit":
      return <NetworkForm id={request.id} onSaved={onSaved} />;
    case "interface":
      return <InterfaceForm hostId={request.hostId} networkId={request.networkId} onSaved={onSaved} />;
    case "interface-edit":
      return <InterfaceForm id={request.id} onSaved={onSaved} />;
    case "tunnel":
      return <TunnelForm sourceId={request.sourceId} onSaved={onSaved} />;
    case "tunnel-edit":
      return <TunnelForm id={request.id} onSaved={onSaved} />;
    case "tunnel-state":
      return <TunnelStateForm id={request.id} onSaved={onSaved} />;
    case "dependency":
      return <DependencyForm dependentId={request.dependentId} onSaved={onSaved} />;
    case "dependency-edit":
      return <DependencyForm id={request.id} onSaved={onSaved} />;
    case "host-merge":
      return <HostMergeForm id={request.id} onSaved={onSaved} />;
    case "network-merge":
      return <NetworkMergeForm id={request.id} onSaved={onSaved} />;
    case "scope":
      return <ScopeForm networkId={request.networkId} onSaved={onSaved} />;
    case "scope-edit":
      return <ScopeEditForm id={request.id} onSaved={onSaved} />;
    case "integration":
      return <IntegrationForm onSaved={onSaved} />;
    case "integration-edit":
      return <IntegrationForm id={request.id} onSaved={onSaved} />;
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
