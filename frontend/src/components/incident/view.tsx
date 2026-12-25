"use client";

import { Download } from "lucide-react";
import dynamic from "next/dynamic";
import { useState } from "react";
import { useCanWork } from "@/components/header";
import { ErrorText, Loading, State } from "@/components/states";
import { Button } from "@/components/ui/button";
import type { Report } from "@/lib/api";
import { dateTime } from "@/lib/words";
import { isActive, useIncident, useProgress } from "./data";
import { Evidence, RootCauses, SimilarIncidents, Summary, Timeline } from "./findings";
import { Investigate } from "./investigate";
import { ProgressSteps } from "./progress";
import { Review } from "./review";

// These two bring large libraries. The rest of the page does not wait for them.
const MetricCharts = dynamic(() => import("./metric-charts"), { loading: () => <Loading /> });
const CallGraph = dynamic(() => import("./call-graph"), {
  ssr: false,
  loading: () => <Loading className="h-96" />,
});

function download(report: Report) {
  const text = JSON.stringify(report, null, 2);
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `incident-${report.incident_id}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

export function IncidentView({ id }: { id: string }) {
  const { incident, newest, report } = useIncident(id);
  const progress = useProgress(id, newest.data);
  const canWork = useCanWork();
  const [moment, setMoment] = useState<string>();

  const failed = [incident, newest, report].find((query) => query.error);
  if (failed?.error && !incident.data) {
    return <ErrorText error={failed.error} retry={failed.refetch} />;
  }
  if (!incident.data || newest.isPending || report.isPending) return <Loading className="h-96" />;

  const { title, severity, started_at, services, calls } = incident.data;
  const found = report.data;
  const status = progress?.status ?? newest.data?.status;
  const suspects = found?.result.root_causes.map((cause) => cause.service) ?? [];
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold break-words">{title}</h1>
          <p className="flex flex-wrap gap-x-4 text-sm text-muted-foreground">
            <span>Started {dateTime(started_at)}</span>
            {severity && <State of={severity} />}
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          {found && (
            <Button variant="outline" onClick={() => download(found)}>
              <Download aria-hidden />
              Download report
            </Button>
          )}
          {canWork && <Investigate id={id} busy={isActive(status)} />}
        </div>
      </div>
      {failed?.error && <ErrorText error={failed.error} retry={failed.refetch} />}

      {newest.data ? (
        <ProgressSteps investigation={newest.data} progress={progress} />
      ) : (
        <p className="text-sm text-muted-foreground">
          This incident has not been investigated yet.
        </p>
      )}
      {found && (
        <>
          <Summary report={found} />
          <RootCauses report={found} />
        </>
      )}
      <MetricCharts
        key={suspects.join()}
        id={id}
        services={services}
        suspects={suspects}
        until={newest.data?.observed_until}
        onset={found?.result.onset_at ?? undefined}
        moment={moment}
      />
      <CallGraph
        services={services}
        calls={calls}
        suspects={suspects}
        symptoms={found?.symptoms ?? []}
      />
      {found && (
        <>
          <Timeline entries={found.timeline} moment={moment} select={setMoment} />
          <Evidence items={found.evidence} />
          <SimilarIncidents id={id} />
          <Review id={id} report={found} services={services} canWork={canWork} />
        </>
      )}
    </>
  );
}
