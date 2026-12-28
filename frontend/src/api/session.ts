import { useSyncExternalStore } from "react";

/**
 * The session is kept where only this page can read it and is sent only when
 * this page chooses to. A cookie would go to every port on localhost, including
 * one forwarded to a target.
 */
const KEY = "rhyftwalker.session";
const listeners = new Set<() => void>();

export const getSession = (): string | null => localStorage.getItem(KEY);

export function setSession(token: string | null) {
  if (token) localStorage.setItem(KEY, token);
  else localStorage.removeItem(KEY);
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  // Signing in or out in one tab applies to the others.
  window.addEventListener("storage", notify);
  return () => {
    listeners.delete(notify);
    window.removeEventListener("storage", notify);
  };
}

export const useSession = () => useSyncExternalStore(subscribe, getSession);
