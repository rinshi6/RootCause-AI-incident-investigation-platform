import "server-only";

/** Where the API runs. Only this server talks to it; the browser never does. */
export const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

/** Holds the access token. Scripts in the browser cannot read it. */
export const SESSION_COOKIE = "rootcause_session";

export function problem(status: number, code: string, detail: string): Response {
  return Response.json(
    { status, code, detail },
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

/**
 * A cookie is sent with every request, also with one that another website caused.
 * Browsers always say where a write comes from, so a write from elsewhere is refused.
 */
export function fromThisSite(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (origin === null || !URL.canParse(origin)) return false;
  return new URL(origin).host === request.headers.get("host");
}

/** Calls the API. An API that cannot be reached becomes an answer, not an exception. */
export async function callApi(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(new URL(path, API_URL), { ...init, cache: "no-store", redirect: "manual" });
  } catch {
    return problem(502, "api_unreachable", "The API does not answer. Is it running?");
  }
}
