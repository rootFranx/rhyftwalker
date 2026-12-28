import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { request } from "../../api/client";
import { setSession, useSession } from "../../api/session";
import { ErrorNote, Loading } from "../../components/common";
import { Field } from "../../components/form";
import { useActivityReports } from "./activity";

const COMMAND = "docker compose -f infrastructure/docker/docker-compose.yml exec backend rhyftwalker link";
const IN_LINK = /[#&]sign-in=([^&]*)/;

const codeIn = (text: string) => IN_LINK.exec(text)?.[1] ?? text.trim();
const linkIsOpen = () => IN_LINK.test(window.location.hash);

/** A session that is already there stays unless the code brings a new one. */
async function signIn(code: string) {
  if (!/^[\w-]{1,200}$/.test(code)) throw new Error("This is not a complete sign-in link. Copy it again, or create a new one.");
  const { token } = await request<{ token: string }>("/session", { method: "POST", body: { code }, anonymous: true });
  setSession(token);
}

function SignIn({ failure }: { failure: Error | null }) {
  const [error, setError] = useState(failure);
  const [busy, setBusy] = useState(false);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const code = codeIn(String(new FormData(event.currentTarget).get("code")));
    setBusy(true);
    setError(null);
    signIn(code).catch((reason: Error) => {
      setError(reason);
      setBusy(false);
    });
  };
  return (
    <main className="mx-auto max-w-2xl space-y-10 px-6 py-16 md:py-28">
      <header>
        <h1 className="text-4xl font-medium tracking-tight">RHYFTWALKER</h1>
        <p className="muted mt-3 max-w-prose text-base leading-relaxed">
          Sign in from the machine it runs on. There is no password: a command prints a link that works once.
        </p>
      </header>
      <section aria-labelledby="command-heading" className="space-y-3">
        <h2 id="command-heading" className="heading">
          Run this in the project folder, then open the link
        </h2>
        <code className="block overflow-x-auto whitespace-pre border border-blood bg-surface px-4 py-3 font-mono text-xs">{COMMAND}</code>
      </section>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Or paste the link here">
          {(field) => (
            <input {...field} name="code" className="field font-mono" autoComplete="off" spellCheck={false} required maxLength={300} />
          )}
        </Field>
        {error && <ErrorNote error={error} />}
        <button type="submit" className="btn btn-primary" disabled={busy}>
          Sign in
        </button>
      </form>
    </main>
  );
}

/** Shows nothing of the application until there is a session. */
export function AccessGate({ children }: { children: ReactNode }) {
  const session = useSession();
  const client = useQueryClient();
  const [opening, setOpening] = useState(linkIsOpen);
  const [failure, setFailure] = useState<Error | null>(null);
  useActivityReports(session !== null);

  useEffect(() => {
    const openLink = () => {
      if (!linkIsOpen()) return;
      const code = codeIn(window.location.hash);
      // Out of the address bar and history before anything else happens.
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
      setOpening(true);
      setFailure(null);
      signIn(code)
        .catch(setFailure)
        .finally(() => setOpening(false));
    };
    openLink();
    // A link pasted into a tab that is already open does not reload the page.
    window.addEventListener("hashchange", openLink);
    return () => window.removeEventListener("hashchange", openLink);
  }, []);

  useEffect(() => {
    // What was read in one session is not left in memory for the next.
    if (!session) client.clear();
  }, [session, client]);

  if (session) return children;
  if (opening) {
    return (
      <main className="p-8">
        <Loading what="session" />
      </main>
    );
  }
  return <SignIn key={failure?.message} failure={failure} />;
}
