import { useEffect, useId, useRef, type ReactNode } from "react";
import { ErrorNote } from "./common";

/** For actions that cannot be taken back. Says what happens; the button names the act. */
export function ConfirmDialog({
  title,
  action,
  ready,
  busy,
  error,
  onConfirm,
  onClose,
  children,
}: {
  title: string;
  action: string;
  ready: boolean;
  busy: boolean;
  error: Error | null;
  onConfirm: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby={id}
      className="w-full max-w-lg border border-blood bg-surface p-6 text-ivory backdrop:bg-void/70"
    >
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready && !busy) onConfirm();
        }}
      >
        <h2 id={id} className="break-words text-lg font-medium">
          {title}
        </h2>
        {children}
        {error && <ErrorNote error={error} />}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>
            Cancel
          </button>
          <button type="submit" className="btn btn-danger" disabled={!ready || busy}>
            {action}
          </button>
        </div>
      </form>
    </dialog>
  );
}
