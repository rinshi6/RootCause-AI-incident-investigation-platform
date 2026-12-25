"use client";

import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ErrorText, Loading, Section, State } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, type IncidentPage } from "@/lib/api";
import { dateTime, words } from "@/lib/words";
import { Filters } from "./filters";
import { ImportHint } from "./import-hint";

const PAGE_SIZE = 20;
const NAMES = ["q", "severity", "investigation", "service", "from", "to"];
const DAY_MS = 24 * 60 * 60 * 1000;

/** Turns the filters in the page address into a query for the API. */
export function listQuery(filters: URLSearchParams, cursor: string): string {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
  for (const name of ["q", "severity", "investigation", "service"]) {
    const value = filters.get(name);
    if (value) query.set(name, value);
  }
  const from = Date.parse(filters.get("from") ?? "");
  const to = Date.parse(filters.get("to") ?? "");
  if (from) query.set("started_from", new Date(from).toISOString());
  // "To 5 May" includes that whole day.
  if (to) query.set("started_before", new Date(to + DAY_MS).toISOString());
  if (cursor) query.set("cursor", cursor);
  return query.toString();
}

export function IncidentList() {
  const router = useRouter();
  const params = useSearchParams();
  const filtered = NAMES.some((name) => params.get(name));
  // The address holds the filters, so a reload or a shared link shows the same list.
  const change = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    router.replace(next.size ? `/?${next}` : "/", { scroll: false });
  };

  const list = useInfiniteQuery({
    queryKey: ["incidents", params.toString()],
    queryFn: ({ pageParam }) =>
      api<IncidentPage>(`/api/v1/incidents?${listQuery(params, pageParam)}`),
    initialPageParam: "",
    getNextPageParam: (page) => page.next_cursor,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => {
      const states = state.data?.pages.flatMap((page) =>
        page.items.map((item) => item.investigation?.status),
      );
      return states?.some((status) => status === "queued" || status === "running") ? 3_000 : false;
    },
  });
  const items = list.data?.pages.flatMap((page) => page.items);

  return (
    <Section title="All incidents" note="Newest first">
      <Filters
        key={filtered ? "set" : "empty"}
        params={params}
        change={change}
        clear={filtered ? () => router.replace("/", { scroll: false }) : undefined}
      />
      {list.error && <ErrorText error={list.error} retry={list.refetch} />}
      {list.isPending && <Loading className="h-96" />}
      {items?.length === 0 &&
        (filtered ? (
          <p className="text-sm text-muted-foreground">No incident matches these filters.</p>
        ) : (
          <ImportHint />
        ))}
      {items && items.length > 0 && (
        <>
          <Table aria-label="Incidents" aria-busy={list.isPlaceholderData}>
            <TableHeader>
              <TableRow>
                <TableHead>Incident</TableHead>
                <TableHead>Started</TableHead>
                <TableHead>Severity</TableHead>
                <TableHead>Investigation</TableHead>
                <TableHead>Main suspect</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((item) => (
                <TableRow key={item.id}>
                  <TableCell className="max-w-80 truncate">
                    <Link
                      href={`/incidents/${item.id}`}
                      className="font-medium underline-offset-4 hover:underline"
                    >
                      {item.title}
                    </Link>
                  </TableCell>
                  <TableCell>{dateTime(item.started_at)}</TableCell>
                  <TableCell>{item.severity ? <State of={item.severity} /> : "Not set"}</TableCell>
                  <TableCell>
                    <State of={item.investigation?.status ?? "none"} />
                    {item.investigation && (
                      <span className="ml-1.5 align-middle text-muted-foreground">
                        {words(item.investigation.variant)}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    {item.suspect ?? (item.investigation?.status === "completed" ? "None" : "–")}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {list.hasNextPage && (
            <Button
              variant="outline"
              className="justify-self-center"
              onClick={() => list.fetchNextPage()}
              disabled={list.isFetchingNextPage}
            >
              Show more
            </Button>
          )}
        </>
      )}
    </Section>
  );
}
