/** Words and numbers for people. A code without an entry here is shown almost as it is. */

const WORDS: Record<string, string> = {
  // Ways to investigate
  statistical: "Statistics",
  llm_no_rag: "Model",
  llm_vector_rag: "Model + vector search",
  llm_hybrid_rag: "Model + hybrid search",
  llm_agentic_rag: "Model that decides when to search",
  // Steps
  metrics: "Analyse the metrics",
  dependencies: "Check who calls whom",
  collect: "Collect the evidence",
  history: "Search past incidents",
  root_cause: "Reason about the cause",
  tools: "Look up more data",
  verify: "Check the answer",
  statistics: "Rank with statistics",
  advice: "Suggest actions",
  standard_advice: "Pick standard actions",
  // Metrics and faults
  cpu: "CPU",
  mem: "Memory",
  workload: "Requests",
  // Reasons why no root cause was named
  no_anomaly_found: "nothing unusual was found",
  not_enough_data: "the recording is too short",
  analysis_failed: "the analysis failed",
  // Data
  "re1-ob": "Online Boutique",
  "re1-ss": "Sock Shop",
  // Methods
  static_threshold: "Static threshold",
  z_score: "Z-score",
  rolling_z_score: "Rolling Z-score",
  iqr: "IQR",
  baro: "BARO",
  random: "Random order",
  keyword: "Keywords",
  vector: "Vectors",
  hybrid: "Hybrid",
  keyword_reranked: "Keywords, reranked",
  vector_reranked: "Vectors, reranked",
  hybrid_reranked: "Hybrid, reranked",
};

export function words(code: string): string {
  if (Object.hasOwn(WORDS, code)) return WORDS[code] as string;
  const text = code.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// Times are in UTC, as in logs, so that everybody who looks at an incident sees the same clock.
const UTC = { timeZone: "UTC" } as const;
const DATE = new Intl.DateTimeFormat("en-GB", { ...UTC, dateStyle: "medium" });
const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  ...UTC,
  dateStyle: "medium",
  timeStyle: "short",
});
const CLOCK = new Intl.DateTimeFormat("en-GB", { ...UTC, timeStyle: "medium" });

export const date = (value: string) => DATE.format(new Date(value));
export const dateTime = (value: string) => `${DATE_TIME.format(new Date(value))} UTC`;
export const clock = (value: string | number) => CLOCK.format(new Date(value));

const COMPACT = new Intl.NumberFormat("en", { notation: "compact", maximumSignificantDigits: 3 });
export const compact = (value: number) => COMPACT.format(value);
export const percent = (share: number) => `${Math.round(share * 100)}%`;

/** Money arrives as text, so that no digit is lost on the way. */
export function dollars(amount: string): string {
  const value = Number(amount);
  if (value === 0) return "$0";
  return value < 0.0001 ? "< $0.0001" : `$${value.toFixed(value < 1 ? 4 : 2)}`;
}

export function seconds(value: number | null): string {
  if (value === null) return "–";
  if (value < 1) return `${Math.max(1, Math.round(value * 1000))} ms`;
  return value < 120 ? `${value.toFixed(1)} s` : `${Math.round(value / 60)} min`;
}
