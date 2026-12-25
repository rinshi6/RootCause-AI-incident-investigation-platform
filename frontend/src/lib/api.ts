import type { components } from "./api-types";

type Schemas = components["schemas"];
export type Incident = Schemas["IncidentDetail"];
export type IncidentPage = Schemas["IncidentPage"];
export type Investigation = Schemas["InvestigationOut"];
export type Variant = NonNullable<Schemas["InvestigateRequest"]["variant"]>;
export type Report = Schemas["ReportOut"];
export type RootCause = Schemas["RootCauseOut"];
export type Evidence = Schemas["EvidenceOut"];
export type Recommendation = Schemas["RecommendationOut"];
export type Similar = Schemas["SimilarIncidentOut"];
export type Feedback = Schemas["FeedbackIn"];
export type Metrics = Schemas["MetricsOut"];
export type Analytics = Schemas["AnalyticsOut"];
export type Evaluations = Schemas["EvaluationsOut"];
export type User = Schemas["CurrentUser"];

/** One event of the progress stream. The API description does not cover events. */
export type Progress = {
  investigation_id: string;
  status: Investigation["status"];
  cost_usd: string;
  error_code: string | null;
  steps: {
    step: string;
    attempt: number;
    status: "running" | "completed" | "failed" | "interrupted";
    started_at: string;
    finished_at: string | null;
    error_code: string | null;
    tool_calls: number;
  }[];
};

/** An error answer of the API (RFC 9457 problem details). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const answer = await fetch(path, init);
  if (answer.ok) return answer.status === 204 ? (undefined as T) : answer.json();
  const body = await answer.json().catch(() => ({}));
  throw new ApiError(
    answer.status,
    body.code ?? "unknown",
    body.detail ?? `The server answered with an error (${answer.status}).`,
  );
}

export function post<T>(path: string, body: unknown, headers?: Record<string, string>): Promise<T> {
  return api<T>(path, {
    method: "POST",
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...headers },
  });
}
