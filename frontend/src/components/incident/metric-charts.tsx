"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ErrorText, Loading, Section } from "@/components/states";
import { api, type Metrics } from "@/lib/api";
import { cn } from "@/lib/utils";
import { clock, compact } from "@/lib/words";

/** The dataset does not document the units, so they are not claimed here. */
const CHARTS = [
  { metric: "latency", title: "Latency" },
  { metric: "workload", title: "Requests" },
  { metric: "cpu", title: "CPU" },
  { metric: "mem", title: "Memory" },
];
const COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)"];
const POINTS = 240;
const TICK = { fill: "var(--muted-foreground)", fontSize: 12 };

/** A service keeps its place, and so its color, while others come and go. */
type Slots = (string | undefined)[];
type Row = { time: number } & Record<string, number | null>;
type Shown = { service: string; color: string };

function toggle(slots: Slots, service: string): Slots {
  const at = slots.indexOf(service);
  const place = at >= 0 ? at : slots.indexOf(undefined);
  return slots.map((old, index) => (index === place ? (at >= 0 ? undefined : service) : old));
}

function rows(data: Metrics, metric: string): Row[] {
  const series = data.series.filter((item) => item.metric === metric);
  return data.times.map((time, index) => ({
    time: Date.parse(time),
    ...Object.fromEntries(series.map((item) => [item.service, item.values[index] ?? null])),
  }));
}

type HintProps = {
  active?: boolean;
  label?: string | number;
  payload?: readonly { dataKey?: unknown; value?: unknown; color?: string }[];
};

function Hint({ active, label, payload }: HintProps) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-sm shadow-sm">
      <p className="text-muted-foreground tabular-nums">{clock(Number(label))}</p>
      {payload.map(({ dataKey, value, color }) => (
        <p key={String(dataKey)} className="flex items-center gap-2">
          <span className="h-0.5 w-3" style={{ background: color }} aria-hidden />
          <span className="font-medium tabular-nums">{compact(Number(value))}</span>
          <span className="text-muted-foreground">{String(dataKey)}</span>
        </p>
      ))}
    </div>
  );
}

function Chart({
  title,
  data,
  shown,
  onset,
  moment,
}: {
  title: string;
  data: Row[];
  shown: Shown[];
  onset?: string;
  moment?: string;
}) {
  const start = onset && Date.parse(onset);
  const selected = moment && Date.parse(moment);
  const measured = shown.filter(({ service }) => data.some((row) => row[service] != null));
  return (
    <figure className="min-w-0">
      <figcaption className="text-sm font-medium">{title}</figcaption>
      {measured.length === 0 ? (
        <p className="grid h-48 place-items-center text-sm text-muted-foreground">Not measured</p>
      ) : (
        <>
          <div className="h-48" aria-hidden>
            <ResponsiveContainer>
              <LineChart
                data={data}
                syncId="metrics"
                accessibilityLayer={false}
                margin={{ top: 18, right: 8, bottom: 0, left: 0 }}
              >
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis
                  dataKey="time"
                  type="number"
                  domain={["dataMin", "dataMax"]}
                  tickFormatter={clock}
                  tickLine={false}
                  axisLine={{ stroke: "var(--border)" }}
                  tick={TICK}
                  minTickGap={40}
                />
                <YAxis
                  width={48}
                  tickFormatter={compact}
                  tickLine={false}
                  axisLine={false}
                  tick={TICK}
                />
                <Tooltip content={Hint} isAnimationActive={false} />
                {start && (
                  <ReferenceLine
                    x={start}
                    stroke="var(--muted-foreground)"
                    strokeWidth={1.5}
                    strokeDasharray="4 4"
                    label={{
                      value: start === selected ? "Start, selected" : "Start",
                      position: "top",
                      ...TICK,
                    }}
                  />
                )}
                {selected && selected !== start && (
                  <ReferenceLine
                    x={selected}
                    stroke="var(--foreground)"
                    strokeWidth={1.5}
                    strokeDasharray="4 4"
                    label={{ value: "Selected", position: "top", ...TICK }}
                  />
                )}
                {measured.map(({ service, color }) => (
                  <Line
                    key={service}
                    dataKey={service}
                    stroke={color}
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <details className="text-sm">
            <summary className="w-fit cursor-pointer text-muted-foreground">
              Show {title} as a table
            </summary>
            {/* Focusable, so that the keyboard can scroll it. */}
            <section
              className="mt-2 max-h-60 overflow-auto"
              aria-label={`${title} values`}
              // biome-ignore lint/a11y/noNoninteractiveTabindex: see above
              tabIndex={0}
            >
              <table className="w-full text-left tabular-nums">
                <thead>
                  <tr>
                    <th className="pr-4 font-medium">Time</th>
                    {measured.map(({ service }) => (
                      <th key={service} className="pr-4 font-medium">
                        {service}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.map((row) => (
                    <tr key={row.time}>
                      <td className="pr-4">{clock(row.time)}</td>
                      {measured.map(({ service }) => (
                        <td key={service} className="pr-4">
                          {row[service] == null ? "–" : compact(row[service])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </details>
        </>
      )}
    </figure>
  );
}

export default function MetricCharts({
  id,
  services,
  suspects,
  until,
  onset,
  moment,
}: {
  id: string;
  services: string[];
  suspects: string[];
  until?: string;
  onset?: string;
  moment?: string;
}) {
  const [slots, setSlots] = useState<Slots>(() => {
    const first = suspects.length > 0 ? suspects.slice(0, 3) : services.slice(0, 1);
    return COLORS.map((_, index) => first[index]);
  });
  const shown = slots.flatMap((service, index) =>
    service ? [{ service, color: COLORS[index] as string }] : [],
  );
  const query = new URLSearchParams({ points: String(POINTS) });
  for (const { service } of shown) query.append("service", service);
  if (until) query.set("until", until);
  const metrics = useQuery({
    queryKey: ["metrics", id, query.toString()],
    queryFn: () => api<Metrics>(`/api/v1/incidents/${id}/metrics?${query}`),
    enabled: shown.length > 0,
    placeholderData: keepPreviousData,
    staleTime: Number.POSITIVE_INFINITY, // recorded telemetry does not change
  });

  return (
    <Section
      title="Metrics"
      note="Choose up to four services. Times in UTC; the dataset does not document the units."
    >
      <fieldset className="flex flex-wrap gap-1.5">
        <legend className="sr-only">Services in the charts</legend>
        {services.map((service) => {
          const color = shown.find((item) => item.service === service)?.color;
          return (
            <button
              key={service}
              type="button"
              aria-pressed={color !== undefined}
              disabled={!color && shown.length === COLORS.length}
              onClick={() => setSlots(toggle(slots, service))}
              className={cn(
                "inline-flex items-center gap-2 rounded-md border px-2 py-1 text-sm hover:bg-accent disabled:opacity-50",
                color ? "bg-accent" : "text-muted-foreground",
              )}
            >
              <span
                className="h-0.5 w-3"
                style={{ background: color ?? "var(--border)" }}
                aria-hidden
              />
              {service}
            </button>
          );
        })}
      </fieldset>
      {metrics.error && <ErrorText error={metrics.error} retry={metrics.refetch} />}
      {metrics.isLoading && <Loading className="h-96" />}
      {shown.length === 0 && <p className="text-sm">No service is chosen.</p>}
      {metrics.data && shown.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-2" aria-busy={metrics.isPlaceholderData}>
          {CHARTS.map(({ metric, title }) => (
            <Chart
              key={metric}
              title={title}
              data={rows(metrics.data, metric)}
              shown={shown}
              onset={onset}
              moment={moment}
            />
          ))}
        </div>
      )}
    </Section>
  );
}
