import { getSession, setSession } from "./session";

// Not localhost: browsers try ::1 for it first, where another program could be
// listening in the API's place and would be sent the session.
export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:18080";

export class ApiError extends Error {
  constructor(
    message: string,
    /** null when the server could not be reached at all. */
    readonly status: number | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type ParamValue = string | number | string[] | undefined;

/** FastAPI returns `detail` as a string, or as a list of field errors for a 422. */
function describeError(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = item.loc?.at(-1);
        const message = (item.msg ?? "invalid value").replace(/^Value error, /, "");
        return field ? `${String(field).replaceAll("_", " ")}: ${message}` : message;
      })
      .join("; ");
  }
  return `The server answered with status ${status}.`;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  params?: Record<string, ParamValue>;
  signal?: AbortSignal;
  /** Neither uses the current session nor ends it when refused. */
  anonymous?: boolean;
  /** Goes on when the page is closed. For small changes only. */
  keepalive?: boolean;
}

async function send(path: string, options: RequestOptions): Promise<Response> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(options.params ?? {})) {
    if (value === undefined) continue;
    for (const item of Array.isArray(value) ? value : [value]) query.append(key, String(item));
  }
  const suffix = query.size > 0 ? `?${query}` : "";

  const session = options.anonymous ? null : getSession();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1${path}${suffix}`, {
      method: options.method ?? "GET",
      headers: {
        ...(options.body !== undefined && { "Content-Type": "application/json" }),
        ...(session && { Authorization: `Bearer ${session}` }),
      },
      credentials: "omit",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      keepalive: options.keepalive,
    });
  } catch (cause) {
    if (options.signal?.aborted) throw cause;
    throw new ApiError(`Could not reach the backend at ${API_BASE_URL}.`, null);
  }

  if (!response.ok) {
    // It ended here or in another tab; anything newer than what was sent stays.
    if (response.status === 401 && session && getSession() === session) setSession(null);
    throw new ApiError(describeError(await response.json().catch(() => null), response.status), response.status);
  }
  return response;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(path, options);
  return (await response.json().catch(() => null)) as T;
}

/** An answer that keeps coming, to be read as it does. */
export const openStream = (path: string, params: Record<string, ParamValue>, signal: AbortSignal) =>
  send(path, { params, signal });

/** Shows an answer in a tab of its own. Opened first: a browser only allows it straight after a click. */
export async function openPage(path: string): Promise<void> {
  const tab = window.open("", "_blank");
  if (!tab) throw new ApiError("The browser did not allow a new tab. Download it instead.", null);
  tab.opener = null;
  try {
    tab.location.href = URL.createObjectURL(await (await send(path, {})).blob());
  } catch (cause) {
    tab.close();
    throw cause;
  }
}

/** Saves an answer as a file. A plain link could not carry the session. */
export async function download(path: string, name: string): Promise<void> {
  const url = URL.createObjectURL(await (await send(path, {})).blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
