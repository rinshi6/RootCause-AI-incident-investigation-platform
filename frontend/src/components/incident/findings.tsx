"use client";

import { TriangleAlert } from "lucide-react";
import { ErrorText, Loading, Section, State } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import type { Evidence as EvidenceItem, Report, RootCause } from "@/lib/api";
import { cn } from "@/lib/utils";
import { clock, compact, dollars, words } from "@/lib/words";
import { useSimilar } from "./data";

/** Links a statement to the evidence behind it. */
function References({ name, ids }: { name: string; ids: string[] }) {
  if (ids.length === 0) return null;
  return (
    <p className="flex flex-wrap items-center gap-1.5 text-sm">
      <span className="text-muted-foreground">{name}</span>
      {ids.map((id) => (
        <a
          key={id}
          href={`#evidence-${id}`}
          className="rounded border px-1.5 font-mono text-xs leading-5 hover:bg-accent"
        >
          {id}
        </a>
      ))}
    </p>
  );
}

export function Summary({ report }: { report: Report }) {
  const { result, gaps } = report;
  const facts = {
    "Answered by": result.answered_by === "model" ? "Model, checked by code" : "Statistics",
    "First sign of trouble": result.onset_at ? `${clock(result.onset_at)} UTC` : "Not found",
    Cost: dollars(report.cost_usd),
    "Human review": <State of={report.review_status} />,
  };
  return (
    <Section title="Summary">
      <p className="max-w-prose">{report.summary}</p>
      {result.fallback_reason && (
        <p className="text-sm">
          The model did not deliver a usable answer ({words(result.fallback_reason).toLowerCase()}),
          so this result comes from the statistics.
        </p>
      )}
      {gaps.length > 0 && (
        <p className="flex items-center gap-2 text-sm">
          <TriangleAlert className="size-4 shrink-0 text-warning" aria-hidden />
          Incomplete. These steps failed: {gaps.map((gap) => words(gap.step)).join(", ")}.
        </p>
      )}
      <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
        {Object.entries(facts).map(([name, value]) => (
          <div key={name}>
            <dt className="text-muted-foreground">{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </Section>
  );
}

function Cause({ cause, byModel }: { cause: RootCause; byModel: boolean }) {
  return (
    <li className="grid gap-2 border-b pb-4 last:border-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">
          {cause.rank}. {cause.service}
        </h3>
        {cause.fault_type && <Badge variant="secondary">{words(cause.fault_type)}</Badge>}
        {cause.support && <Badge variant="outline">Model calls its support {cause.support}</Badge>}
        <span className="text-sm text-muted-foreground">
          Statistical score {compact(cause.score)}
        </span>
      </div>
      {/* Without a model, the reasoning only repeats the first line of the table. */}
      {byModel && cause.reasoning && <p className="max-w-prose text-sm">{cause.reasoning}</p>}
      {cause.anomalies.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full max-w-2xl text-left text-sm">
            <caption className="sr-only">Unusual metrics of {cause.service}</caption>
            <thead className="text-muted-foreground">
              <tr>
                <th className="pr-4 font-normal">Metric</th>
                <th className="pr-4 font-normal">Before</th>
                <th className="pr-4 font-normal">After</th>
                <th className="pr-4 font-normal">Score</th>
                <th className="font-normal">First unusual</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {cause.anomalies.map((item) => (
                <tr key={item.metric}>
                  <td className="pr-4">{words(item.metric)}</td>
                  <td className="pr-4">{compact(item.baseline)}</td>
                  <td className="pr-4">{compact(item.observed)}</td>
                  <td className="pr-4">{compact(item.score)}</td>
                  <td>{item.first_seen_at ? clock(item.first_seen_at) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <References name="Evidence for it" ids={cause.supporting_evidence} />
      <References name="Evidence against it" ids={cause.contradicting_evidence} />
    </li>
  );
}

export function RootCauses({ report }: { report: Report }) {
  const { result, symptoms } = report;
  const byModel = result.answered_by === "model";
  const note = byModel
    ? "Strongest first. The model's own words about its support are not a probability."
    : "Strongest first. The score is the distance from normal, not a probability.";
  return (
    <Section title="Suspected root causes" note={result.abstained ? undefined : note}>
      {result.abstained ? (
        <p className="text-sm">
          No service is named, because {words(result.abstain_reason ?? "unknown").toLowerCase()}.
        </p>
      ) : (
        <ol className="grid gap-4">
          {result.root_causes.map((cause) => (
            <Cause key={cause.service} cause={cause} byModel={byModel} />
          ))}
        </ol>
      )}
      {symptoms.length > 0 && (
        <p className="text-sm">
          <span className="text-muted-foreground">Probably only affected by it: </span>
          {symptoms.join(", ")}
        </p>
      )}
    </Section>
  );
}

export function Timeline({
  entries,
  moment,
  select,
}: {
  entries: Report["timeline"];
  moment?: string;
  select: (at?: string) => void;
}) {
  if (entries.length === 0) return null;
  return (
    <Section title="Timeline" note="Select an entry to mark its time in the charts. Times in UTC.">
      <ol className="grid max-h-96 gap-0.5 overflow-y-auto text-sm">
        {entries.map(({ at, event, evidence }) => (
          <li key={`${at} ${evidence} ${event}`}>
            <button
              type="button"
              aria-pressed={moment === at}
              onClick={() => select(moment === at ? undefined : at)}
              className={cn(
                "grid w-full grid-cols-[4.5rem_1fr] gap-3 rounded-md px-2 py-1.5 text-left hover:bg-accent",
                moment === at && "bg-accent",
              )}
            >
              <time dateTime={at} className="text-muted-foreground tabular-nums">
                {clock(at)}
              </time>
              <span>
                {event} {evidence && <span className="font-mono text-xs">[{evidence}]</span>}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </Section>
  );
}

export function Evidence({ items }: { items: EvidenceItem[] }) {
  if (items.length === 0) return null;
  return (
    <Section
      title="Evidence"
      note="Measured by code. Every reference above points to one of these."
    >
      <ul className="grid gap-1 text-sm">
        {items.map((item) => (
          <li
            key={item.id}
            id={`evidence-${item.id}`}
            className="grid scroll-mt-4 grid-cols-[3rem_1fr] gap-3 rounded-md px-2 py-1.5 target:bg-accent target:ring-2 target:ring-ring"
          >
            <span className="font-mono text-xs leading-5">{item.id}</span>
            <span>
              {item.summary}{" "}
              <span className="text-muted-foreground">
                {item.kind === "history" ? "(a hint, never proof)" : `(${words(item.source)})`}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function SimilarIncidents({ id }: { id: string }) {
  const { data, error, refetch } = useSimilar(id, true);
  return (
    <Section
      title="Similar past incidents"
      note="Hints about where to look. A similar incident can have a different cause."
    >
      {error && <ErrorText error={error} retry={refetch} />}
      {!data && !error && <Loading className="h-16" />}
      {data?.length === 0 && (
        <p className="text-sm text-muted-foreground">No past incident looks similar.</p>
      )}
      <ul className="grid gap-4 text-sm lg:grid-cols-3">
        {data?.map((past) => (
          <li key={past.id} className="grid content-start gap-2 rounded-lg border p-3">
            <h3 className="font-medium">
              {past.root_cause_service}: {words(past.fault_type).toLowerCase()}
            </h3>
            <p>{past.symptoms}</p>
            <p className="text-muted-foreground">{past.resolution}</p>
            <p className="text-xs text-muted-foreground">
              Generated from measurements, not written by a person
            </p>
          </li>
        ))}
      </ul>
    </Section>
  );
}
