import type { Metadata } from "next";
import { IncidentList } from "@/components/overview/incident-list";
import { Totals } from "@/components/overview/totals";

export const metadata: Metadata = { title: "Incidents" };

export default function OverviewPage() {
  return (
    <>
      <h1 className="text-xl font-semibold">Incidents</h1>
      <Totals />
      <IncidentList />
    </>
  );
}
