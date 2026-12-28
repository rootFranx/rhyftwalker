export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://localhost:18080";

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

type ParamValue = string | number | string[] | undefined;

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

export async function request<T>(
  path: string,
  options: { method?: "GET" | "POST" | "PATCH" | "DELETE"; body?: unknown; params?: Record<string, ParamValue>; signal?: AbortSignal } = {},
): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(options.params ?? {})) {
    if (value === undefined) continue;
    for (const item of Array.isArray(value) ? value : [value]) query.append(key, String(item));
  }
  const suffix = query.size > 0 ? `?${query}` : "";

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1${path}${suffix}`, {
      method: options.method ?? "GET",
      headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (cause) {
    if (options.signal?.aborted) throw cause;
    throw new ApiError(`Could not reach the backend at ${API_BASE_URL}.`, null);
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(describeError(body, response.status), response.status);
  return body as T;
}
