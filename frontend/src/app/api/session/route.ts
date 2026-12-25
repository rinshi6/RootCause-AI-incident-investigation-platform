import { cookies } from "next/headers";
import { callApi, fromThisSite, problem, SESSION_COOKIE } from "@/lib/backend";

const NOT_FROM_HERE = "This request came from another website.";

/** Sign in. The token goes into a cookie and is never part of the answer. */
export async function POST(request: Request) {
  if (!fromThisSite(request)) return problem(403, "forbidden", NOT_FROM_HERE);
  const form = await request.formData().catch(() => null);
  const email = form?.get("email");
  const password = form?.get("password");
  if (typeof email !== "string" || typeof password !== "string") {
    return problem(422, "invalid_request", "An email address and a password are needed.");
  }
  const answer = await callApi("/api/v1/auth/token", {
    method: "POST",
    body: new URLSearchParams({ username: email, password }),
  });
  if (!answer.ok) {
    const { code, detail } = await answer.json().catch(() => ({}));
    return problem(answer.status, code ?? "unknown", detail ?? "Signing in failed.");
  }

  const token: { access_token: string; expires_in: number } = await answer.json();
  (await cookies()).set(SESSION_COOKIE, token.access_token, {
    httpOnly: true,
    sameSite: "lax",
    // The address in the browser decides, because HTTPS may end before this server.
    secure: request.headers.get("origin")?.startsWith("https:"),
    path: "/",
    maxAge: token.expires_in,
  });
  return new Response(null, { status: 204 });
}

/** Sign out. */
export async function DELETE(request: Request) {
  if (!fromThisSite(request)) return problem(403, "forbidden", NOT_FROM_HERE);
  (await cookies()).delete(SESSION_COOKIE);
  return new Response(null, { status: 204 });
}
