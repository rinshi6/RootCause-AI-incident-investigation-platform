"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Analytics } from "@/lib/api";
import { date, dollars } from "@/lib/words";

type Day = Analytics["days"][number];
const DAY_MS = 24 * 60 * 60 * 1000;
const SHOWN = 14;

/** The API leaves out days without work. In a chart they must be visible as zero. */
function fill(days: Day[]): Day[] {
  const known = new Map(days.map((day) => [day.day, day]));
  const today = Date.now();
  return Array.from({ length: SHOWN }, (_, index) => {
    const day = new Date(today - (SHOWN - 1 - index) * DAY_MS).toISOString().slice(0, 10);
    return known.get(day) ?? { day, investigations: 0, cost_usd: "0" };
  });
}

function Hint({ active, payload }: { active?: boolean; payload?: readonly { payload?: Day }[] }) {
  const day = payload?.[0]?.payload;
  if (!active || !day) return null;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-sm shadow-sm">
      <p className="font-medium">{date(day.day)}</p>
      <p>
        {day.investigations} investigations, {dollars(day.cost_usd)}
      </p>
    </div>
  );
}

export function DaysChart({ days }: { days: Day[] }) {
  const filled = fill(days);
  const total = filled.reduce((sum, day) => sum + day.investigations, 0);
  return (
    <figure>
      <figcaption className="sr-only">
        {total} investigations in the last {SHOWN} days. The table below has the numbers.
      </figcaption>
      <div className="h-44" aria-hidden>
        <ResponsiveContainer>
          <BarChart data={filled} accessibilityLayer={false} margin={{ left: 0, right: 0, top: 4 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis
              dataKey="day"
              tickFormatter={(day: string) => day.slice(5)}
              tickLine={false}
              axisLine={{ stroke: "var(--border)" }}
              tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
              minTickGap={16}
            />
            <YAxis
              allowDecimals={false}
              width={32}
              tickLine={false}
              axisLine={false}
              tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
            />
            <Tooltip content={Hint} cursor={{ fill: "var(--muted)" }} isAnimationActive={false} />
            <Bar
              dataKey="investigations"
              fill="var(--chart-1)"
              radius={[4, 4, 0, 0]}
              maxBarSize={24}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <details className="mt-2 text-sm">
        <summary className="w-fit cursor-pointer text-muted-foreground">Show as a table</summary>
        <table className="mt-2 w-full text-left">
          <thead>
            <tr className="border-b">
              <th className="py-1 font-medium">Day</th>
              <th className="font-medium">Investigations</th>
              <th className="font-medium">Cost</th>
            </tr>
          </thead>
          <tbody>
            {days.map((day) => (
              <tr key={day.day} className="border-b">
                <td className="py-1">{date(day.day)}</td>
                <td>{day.investigations}</td>
                <td>{dollars(day.cost_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
