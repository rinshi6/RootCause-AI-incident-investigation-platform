"use client";

import { useQuery } from "@tanstack/react-query";
import { ErrorText, Loading, Section } from "@/components/states";
import { type Analytics, api } from "@/lib/api";
import { dollars, percent, seconds } from "@/lib/words";
import { DaysChart } from "./days-chart";

export function useAnalytics() {
  return useQuery({
    queryKey: ["analytics"],
    queryFn: () => api<Analytics>("/api/v1/analytics"),
  });
}

const sum = (counts: Record<string, number>) =>
  Object.values(counts).reduce((total, count) => total + count, 0);

function Tile({ name, value, note }: { name: string; value: string | number; note: string }) {
  return (
    <div className="rounded-xl bg-card p-4 ring-1 ring-foreground/10">
      <dt className="text-sm text-muted-foreground">{name}</dt>
      <dd className="text-2xl font-semibold">{value}</dd>
      <dd className="text-xs text-muted-foreground">{note}</dd>
    </div>
  );
}

function Tiles({ data }: { data: Analytics }) {
  const { incidents, investigations, verdicts } = data;
  const judged = sum(verdicts);
  const waiting = (investigations.queued ?? 0) + (investigations.running ?? 0);
  return (
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <Tile
        name="Incidents"
        value={sum(incidents)}
        note={`${incidents.open ?? 0} open, ${incidents.resolved ?? 0} resolved`}
      />
      <Tile
        name="Investigations"
        value={sum(investigations)}
        note={`${waiting} in progress, ${investigations.failed ?? 0} failed`}
      />
      <Tile
        name="Typical duration"
        value={seconds(data.median_seconds)}
        note={`95% took at most ${seconds(data.p95_seconds)}`}
      />
      <Tile
        name="Judged correct by people"
        value={judged ? percent((verdicts.correct ?? 0) / judged) : "–"}
        note={judged ? `${verdicts.correct ?? 0} of ${judged} judged results` : "No judgements yet"}
      />
      <Tile name="Spent on models" value={dollars(data.cost_usd)} note="All investigations" />
    </dl>
  );
}

function Suspects({ counts }: { counts: Record<string, number> }) {
  const rows = Object.entries(counts).sort(([, a], [, b]) => b - a);
  const most = rows[0]?.[1] ?? 1;
  if (rows.length === 0) {
    return <p className="text-sm text-muted-foreground">No service is suspected yet.</p>;
  }
  return (
    <ul className="grid max-h-56 gap-2 overflow-y-auto text-sm">
      {rows.map(([name, count]) => (
        <li key={name} className="grid grid-cols-[minmax(0,11rem)_1fr] items-center gap-3">
          <span className="truncate">{name}</span>
          <span className="flex items-center gap-2">
            <span
              className="h-3 rounded-r bg-chart-1"
              style={{ width: `${(count / most) * 85}%` }}
              aria-hidden
            />
            <span className="tabular-nums">{count}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Totals() {
  const { data, error, refetch } = useAnalytics();
  if (error) return <ErrorText error={error} retry={refetch} />;
  if (!data) return <Loading className="h-72" />;
  return (
    <>
      <Tiles data={data} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Investigations per day" note="The last 14 days, UTC">
          <DaysChart days={data.days} />
        </Section>
        <Section title="Most suspected services" note="Incidents that point to each service first">
          <Suspects counts={data.suspects} />
        </Section>
      </div>
    </>
  );
}
