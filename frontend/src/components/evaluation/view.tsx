"use client";

import { useQuery } from "@tanstack/react-query";
import { ErrorText, Loading, Section } from "@/components/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, type Evaluations } from "@/lib/api";
import { dateTime, dollars, percent, seconds, words } from "@/lib/words";

type Interval = [number, number] | number[];

/** The dot is the result. The line shows where the true value probably lies. */
function Range({ value, interval: [low = 0, high = 1] }: { value: number; interval: Interval }) {
  return (
    <span className="relative block h-4 w-40" aria-hidden>
      <span className="absolute inset-x-0 top-1/2 h-px bg-border" />
      <span
        className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-chart-1"
        style={{ left: percent(low), width: `${(high - low) * 100}%` }}
      />
      <span
        className="absolute top-1/2 size-2.5 -translate-1/2 rounded-full bg-chart-1 ring-2 ring-card"
        style={{ left: percent(value) }}
      />
    </span>
  );
}

type Column<Row> = { name: string; cell: (row: Row) => string };

function Scores<Row extends { name: string }>({
  label,
  rows,
  main,
  columns,
}: {
  label: string;
  rows: Row[];
  main: { name: string; of: (row: Row) => { value: number; interval: Interval }; text: Show };
  columns: Column<Row>[];
}) {
  const sorted = [...rows].sort((a, b) => main.of(b).value - main.of(a).value);
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>Method</TableHead>
          <TableHead>{main.name}</TableHead>
          <TableHead>
            <span className="flex w-40 justify-between font-normal text-muted-foreground">
              <span>{main.text(0)}</span>
              <span>95% interval</span>
              <span>{main.text(1)}</span>
            </span>
          </TableHead>
          {columns.map(({ name }) => (
            <TableHead key={name}>{name}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody className="tabular-nums">
        {sorted.map((row) => {
          const { value, interval } = main.of(row);
          const [low = 0, high = 1] = interval;
          // Resampling equal results gives no spread. That is a lack of cases, not certainty.
          const unknown = low === high;
          return (
            <TableRow key={row.name}>
              <TableCell className="font-medium">{words(row.name)}</TableCell>
              <TableCell>{main.text(value)}</TableCell>
              <TableCell>
                <Range value={value} interval={unknown ? [value, value] : interval} />
                <span className="text-xs text-muted-foreground">
                  {unknown ? "Too few cases for one" : `${main.text(low)} to ${main.text(high)}`}
                </span>
              </TableCell>
              {columns.map(({ name, cell }) => (
                <TableCell key={name}>{cell(row)}</TableCell>
              ))}
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

type Show = (value: number) => string;
const decimals: Show = (value) => value.toFixed(2);
const accuracy = {
  name: "Right service first",
  text: percent,
  of: (row: { ac1: number; ac1_interval: Interval }) => ({
    value: row.ac1,
    interval: row.ac1_interval,
  }),
};
const inTopThree = { name: "In the top 3", cell: (row: { ac3: number }) => percent(row.ac3) };
const reciprocalRank = { name: "MRR", cell: (row: { mrr: number }) => decimals(row.mrr) };

const SPLIT_NOTES: Record<string, string> = {
  development: "used to design the methods",
  validation: "kept to check the design",
  test: "scored once, after all methods were final",
};

/** Test cases have one comparison that was planned before any result was known. */
const chance = {
  name: "p-value",
  cell: (row: { p_value?: number | null }) =>
    row.p_value == null ? "–" : row.p_value < 0.001 ? "< 0.001" : row.p_value.toFixed(3),
};
const chanceNote = (split: string, other: string) =>
  split === "test"
    ? ` A p-value below 0.05 means that the difference from ${other} is probably not chance.`
    : "";

export function EvaluationView() {
  const { data, error, refetch } = useQuery({
    queryKey: ["evaluations"],
    queryFn: () => api<Evaluations>("/api/v1/evaluations/results"),
  });
  if (error) return <ErrorText error={error} retry={refetch} />;
  return (
    <>
      <div>
        <h1 className="text-xl font-semibold">Evaluation</h1>
        <p className="max-w-prose text-sm text-muted-foreground">
          Stored results on incidents with a known cause. Wide intervals mean that the cases are too
          few to call one method better than another.
        </p>
      </div>
      {!data && <Loading className="h-96" />}
      {data?.models.map((run) => (
        <Section
          key={`${run.ran_at} ${run.dataset} ${run.split}`}
          title={`Model investigations: ${run.cases} ${run.split} ${run.cases === 1 ? "case" : "cases"} of ${words(run.dataset)}`}
          note={`${run.model}, ${dateTime(run.ran_at)}. These cases were ${SPLIT_NOTES[run.split]}.${chanceNote(run.split, words("statistical"))}`}
        >
          <Scores
            label={`Model results, ${words(run.dataset)}, ${run.split}, ${dateTime(run.ran_at)}`}
            rows={run.variants}
            main={accuracy}
            columns={[
              inTopThree,
              reciprocalRank,
              ...(run.split === "test" ? [chance] : []),
              { name: "Cost of the run", cell: (row) => dollars(row.cost_usd) },
              { name: "Typical time", cell: (row) => seconds(row.median_seconds) },
            ]}
          />
        </Section>
      ))}
      {data?.statistics.map((run) => (
        <Section
          key={`${run.dataset} ${run.split}`}
          title={`Statistical methods: ${run.cases} ${run.split} ${run.cases === 1 ? "case" : "cases"} of ${words(run.dataset)}`}
          note={`These cases were ${SPLIT_NOTES[run.split]}.${chanceNote(run.split, words("sustained_shift"))}`}
        >
          <Scores
            label={`Statistical results, ${words(run.dataset)}, ${run.split}`}
            rows={run.methods}
            main={accuracy}
            columns={[inTopThree, reciprocalRank, ...(run.split === "test" ? [chance] : [])]}
          />
        </Section>
      ))}
      {data?.retrieval.map((run) => (
        <Section
          key={`${run.ran_at} ${run.split}`}
          title={`Search for past incidents: ${run.queries} ${run.split} questions`}
          note={`Quality of the best ${run.k} results, ${dateTime(run.ran_at)}. "Relevant" is our own definition.`}
        >
          <Scores
            label={`Search results, ${run.split}`}
            rows={run.methods}
            main={{
              name: `NDCG@${run.k}`,
              text: decimals,
              of: (row) => ({ value: row.ndcg, interval: row.ndcg_interval }),
            }}
            columns={[
              { name: "Precision", cell: (row) => percent(row.precision) },
              { name: "Recall", cell: (row) => percent(row.recall) },
              reciprocalRank,
            ]}
          />
        </Section>
      ))}
    </>
  );
}
