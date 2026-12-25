import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { IncidentView } from "@/components/incident/view";

export const metadata: Metadata = { title: "Investigation" };

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export default async function IncidentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!UUID.test(id)) notFound();
  return <IncidentView id={id} />;
}
