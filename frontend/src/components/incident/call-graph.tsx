"use client";

import {
  Background,
  Controls,
  type Edge,
  Handle,
  MarkerType,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { OctagonAlert, TriangleAlert } from "lucide-react";
import { useMemo } from "react";
import "@xyflow/react/dist/style.css";
import { Section } from "@/components/states";
import { cn } from "@/lib/utils";

type Call = [string, string] | string[];
type ServiceNode = Node<{ rank: number; symptom: boolean }, "service">;

const COLUMN = 264;
const ROW = 76;

/** Column of each service: one further right than its rightmost caller. */
function columns(services: string[], calls: Call[]): Map<string, number> {
  const column = new Map(services.map((service) => [service, 0]));
  // A path without a circle has fewer steps than there are services, so this ends with circles too.
  for (let step = 1; step < services.length; step++) {
    let moved = false;
    for (const [caller = "", called = ""] of calls) {
      const next = (column.get(caller) ?? 0) + 1;
      if (next > (column.get(called) ?? 0) && next < services.length) {
        column.set(called, next);
        moved = true;
      }
    }
    if (!moved) break;
  }
  return column;
}

function Service({ id, data }: NodeProps<ServiceNode>) {
  const suspected = data.rank > 0;
  return (
    <div
      className={cn(
        "w-52 rounded-lg border bg-card px-3 py-2 text-sm text-card-foreground",
        suspected && "border-critical",
        data.rank === 1 && "border-2",
        data.symptom && "border-warning",
      )}
    >
      <Handle type="target" position={Position.Left} className="invisible" />
      <p className="truncate font-medium">{id}</p>
      {suspected && (
        <p className="flex items-center gap-1 text-xs">
          <OctagonAlert className="size-3.5 text-critical" aria-hidden />
          Suspect {data.rank}
        </p>
      )}
      {data.symptom && (
        <p className="flex items-center gap-1 text-xs">
          <TriangleAlert className="size-3.5 text-warning" aria-hidden />
          Affected
        </p>
      )}
      <Handle type="source" position={Position.Right} className="invisible" />
    </div>
  );
}

const NODE_TYPES = { service: Service };

export default function CallGraph({
  services,
  calls,
  suspects,
  symptoms,
}: {
  services: string[];
  calls: Call[];
  suspects: string[];
  symptoms: string[];
}) {
  const { nodes, edges } = useMemo(() => {
    const connected = services.filter((service) => calls.some((call) => call.includes(service)));
    const column = columns(connected, calls);
    const filled = new Map<number, number>();
    const nodes = connected.map((id): ServiceNode => {
      const x = column.get(id) ?? 0;
      const y = filled.get(x) ?? 0;
      filled.set(x, y + 1);
      const data = { rank: suspects.indexOf(id) + 1, symptom: symptoms.includes(id) };
      return { id, type: "service", position: { x: x * COLUMN, y: y * ROW }, data };
    });
    for (const node of nodes) {
      // Short columns are centered.
      node.position.y -= ((filled.get(node.position.x / COLUMN) ?? 1) * ROW) / 2;
    }
    const edges = calls.map(
      ([source = "", target = ""]): Edge => ({
        id: `${source} ${target}`,
        source,
        target,
        markerEnd: { type: MarkerType.ArrowClosed },
      }),
    );
    return { nodes, edges };
  }, [services, calls, suspects, symptoms]);

  if (calls.length === 0) return null;
  return (
    <Section title="Service calls" note="An arrow points from the caller to the service it calls.">
      <figure className="h-96" aria-label="Services and their calls, also shown as a list below">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          fitView
          minZoom={0.2}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          zoomOnScroll={false}
          preventScrolling={false}
        >
          <Background />
          <Controls showInteractive={false} />
        </ReactFlow>
      </figure>
      <details className="text-sm">
        <summary className="w-fit cursor-pointer text-muted-foreground">Show as a list</summary>
        <ul className="mt-2 grid gap-1">
          {services.map((service) => {
            const called = calls.filter(([caller]) => caller === service).map(([, name]) => name);
            return called.length > 0 ? (
              <li key={service}>
                {service} calls {called.join(", ")}
              </li>
            ) : null;
          })}
        </ul>
      </details>
    </Section>
  );
}
