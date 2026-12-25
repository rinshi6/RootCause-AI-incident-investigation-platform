"use client";

import { Search } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { useAnalytics } from "./totals";

type Change = (name: string, value: string) => void;

const SEVERITIES = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
const STATES = {
  none: "Not investigated",
  queued: "Waiting",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
};

function Field({ name, children }: { name: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{name}</Label>
      {children(id)}
    </div>
  );
}

export function Filters({
  params,
  change,
  clear,
}: {
  params: URLSearchParams;
  change: Change;
  clear?: () => void;
}) {
  const services = Object.keys(useAnalytics().data?.suspects ?? {}).sort();

  const select = (label: string, name: string, options: Record<string, string>) => (
    <Field name={label}>
      {(id) => (
        <NativeSelect
          id={id}
          value={params.get(name) ?? ""}
          onChange={(event) => change(name, event.target.value)}
        >
          <NativeSelectOption value="">All</NativeSelectOption>
          {Object.entries(options).map(([value, text]) => (
            <NativeSelectOption key={value} value={value}>
              {text}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      )}
    </Field>
  );
  const day = (label: string, name: string) => (
    <Field name={label}>
      {(id) => (
        <Input
          id={id}
          type="date"
          className="w-36"
          value={params.get(name) ?? ""}
          onChange={(event) => change(name, event.target.value)}
        />
      )}
    </Field>
  );

  return (
    <search className="flex flex-wrap items-end gap-3">
      <form
        className="flex items-end gap-1.5"
        onSubmit={(event) => {
          event.preventDefault();
          change("q", String(new FormData(event.currentTarget).get("q")).trim());
        }}
      >
        <Field name="Title">
          {(id) => (
            <Input
              id={id}
              name="q"
              type="search"
              maxLength={200}
              className="w-44"
              defaultValue={params.get("q") ?? ""}
            />
          )}
        </Field>
        <Button type="submit" variant="outline" size="icon" aria-label="Search">
          <Search aria-hidden />
        </Button>
      </form>
      {select("Severity", "severity", SEVERITIES)}
      {select("Investigation", "investigation", STATES)}
      {select("Main suspect", "service", Object.fromEntries(services.map((s) => [s, s])))}
      {day("Started from", "from")}
      {day("Started until", "to")}
      {clear && (
        <Button variant="ghost" onClick={clear}>
          Clear filters
        </Button>
      )}
    </search>
  );
}
