import { cookies } from "next/headers";
import type { NextRequest } from "next/server";
import { callApi, fromThisSite, problem, SESSION_COOKIE } from "@/lib/backend";

type Context = { params: Promise<{ path: string[] }> };

/** Headers that the browser may send to the API, and the API back to the browser. */
const REQUEST_HEADERS = ["accept", "content-type", "idempotency-key", "last-event-id"];
const RESPONSE_HEADERS = ["content-type", "retry-after", "x-request-id"];

function pick(source: Headers, names: string[]): Headers {
  const picked = new Headers();
  for (const name of names) {
    const value = source.get(name);
    if (value !== null) picked.set(name, value);
  }
  return picked;
}

/** Sends a request on to the API, with the access token from the cookie. */
async function forward(request: NextRequest, { params }: Context): Promise<Response> {
  const { path } = await params;
  // ".." would leave /api/v1, and "auth/token" would hand a token to the browser.
  if (path.some((part) => part === "." || part === "..") || path.join("/") === "auth/token") {
    return problem(404, "not_found", "There is nothing here.");
  }
  const reading = request.method === "GET";
  if (!reading && !fromThisSite(request)) {
    return problem(403, "forbidden", "This request came from another website.");
  }
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return problem(401, "unauthenticated", "Please sign in.");

  const headers = pick(request.headers, REQUEST_HEADERS);
  headers.set("authorization", `Bearer ${token}`);
  const target = `/api/v1/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`;
  const answer = await callApi(target, {
    method: request.method,
    headers,
    body: reading ? undefined : await request.arrayBuffer(),
    signal: request.signal, // a closed tab also ends the event stream from the API
  });

  const passed = pick(answer.headers, RESPONSE_HEADERS);
  // "no-transform" stops compression, which would hold back progress events.
  passed.set("cache-control", "no-store, no-transform");
  return new Response(answer.body, { status: answer.status, headers: passed });
}

export { forward as GET, forward as POST };
