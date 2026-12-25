"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  ApiError,
  api,
  type Incident,
  type Investigation,
  type Progress,
  type Report,
  type Similar,
} from "@/lib/api";

const RECONNECT_MS = 3_000;

export const isActive = (status?: string) => status === "queued" || status === "running";

/** "Not investigated yet" is an ordinary answer here, not an error. */
async function orNull<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/** Everything about one incident. All keys start alike, so one call can refresh them all. */
export function useIncident(id: string) {
  const path = `/api/v1/incidents/${id}`;
  const queryKey = ["incident", id];
  return {
    incident: useQuery({ queryKey, queryFn: () => api<Incident>(path) }),
    newest: useQuery({
      queryKey: [...queryKey, "status"],
      queryFn: () => orNull<Investigation>(`${path}/status`),
    }),
    // The report shows the newest completed investigation, also while another one runs.
    report: useQuery({
      queryKey: [...queryKey, "report"],
      queryFn: () => orNull<Report>(`${path}/report`),
    }),
  };
}

export function useSimilar(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["incident", id, "similar"],
    queryFn: () => api<Similar[]>(`/api/v1/incidents/${id}/similar`),
    enabled,
  });
}

/**
 * Follows an investigation. Every event holds the complete progress, so a page that was
 * reloaded, or lost its connection, shows everything again after the first event.
 */
export function useProgress(incidentId: string, newest: Investigation | null | undefined) {
  const queries = useQueryClient();
  const [progress, setProgress] = useState<Progress>();
  const [connection, setConnection] = useState(0);
  const id = newest?.id;
  const active = isActive(newest?.status);

  // biome-ignore lint/correctness/useExhaustiveDependencies: a new connection number reconnects
  useEffect(() => {
    if (!id) return;
    const source = new EventSource(`/api/v1/investigations/${id}/events`);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = () => queries.invalidateQueries({ queryKey: ["incident", incidentId] });

    source.addEventListener("progress", (event) => {
      const latest: Progress = JSON.parse(event.data);
      setProgress(latest);
      if (isActive(latest.status)) return;
      source.close();
      if (active) refresh();
    });
    source.onerror = () => {
      // The browser reconnects after a lost connection, but gives up after an error answer.
      if (source.readyState !== EventSource.CLOSED) return;
      refresh(); // an ended session shows here
      timer = setTimeout(() => setConnection((count) => count + 1), RECONNECT_MS);
    };
    return () => {
      source.close();
      clearTimeout(timer);
    };
  }, [id, active, incidentId, queries, connection]);

  return progress?.investigation_id === id ? progress : undefined;
}
