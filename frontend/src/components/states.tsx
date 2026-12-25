/** What every page needs: sections, states with an icon and a word, loading and errors. */

import {
  Ban,
  Check,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock,
  LoaderCircle,
  type LucideIcon,
  Minus,
  OctagonAlert,
  TriangleAlert,
} from "lucide-react";
import { type ReactNode, useId } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export function Section({
  title,
  note,
  aside,
  children,
}: {
  title: string;
  note?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="min-w-0">
      <Card>
        <CardContent className="grid grid-cols-[minmax(0,1fr)] gap-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 id={id} className="text-base font-semibold">
                {title}
              </h2>
              {note && <p className="text-sm text-muted-foreground">{note}</p>}
            </div>
            {aside}
          </div>
          {children}
        </CardContent>
      </Card>
    </section>
  );
}

const STATES: Record<string, { icon: LucideIcon; word: string; color: string }> = {
  none: { icon: CircleDashed, word: "Not investigated", color: "text-muted-foreground" },
  queued: { icon: Clock, word: "Waiting", color: "text-muted-foreground" },
  running: { icon: LoaderCircle, word: "Running", color: "text-chart-1 motion-safe:animate-spin" },
  completed: { icon: CircleCheck, word: "Completed", color: "text-good" },
  failed: { icon: CircleX, word: "Failed", color: "text-critical" },
  interrupted: { icon: Ban, word: "Interrupted", color: "text-warning" },
  critical: { icon: OctagonAlert, word: "Critical", color: "text-critical" },
  high: { icon: TriangleAlert, word: "High", color: "text-warning" },
  medium: { icon: Minus, word: "Medium", color: "text-muted-foreground" },
  low: { icon: Minus, word: "Low", color: "text-muted-foreground" },
  pending: { icon: Clock, word: "Waiting for a person", color: "text-muted-foreground" },
  approved: { icon: Check, word: "Approved", color: "text-good" },
  rejected: { icon: CircleX, word: "Rejected", color: "text-critical" },
  confirmed: { icon: CircleCheck, word: "Confirmed by a person", color: "text-good" },
  corrected: { icon: TriangleAlert, word: "Corrected by a person", color: "text-warning" },
};

/** The color only supports the word; it never carries the meaning alone. */
export function State({ of, className }: { of: string; className?: string }) {
  const { icon: Icon, word, color } = STATES[of] ?? { icon: Minus, word: of, color: "" };
  return (
    <span
      className={cn("inline-flex items-center gap-1.5 align-middle whitespace-nowrap", className)}
    >
      <Icon className={cn("size-4 shrink-0", color)} aria-hidden />
      {word}
    </span>
  );
}

export function ErrorText({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-sm">
      <CircleAlert className="size-4 shrink-0 text-critical" aria-hidden />
      <span>{error.message}</span>
      {retry && (
        <Button variant="outline" size="sm" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Loading({ className = "h-40" }: { className?: string }) {
  return (
    <div role="status">
      <span className="sr-only">Loading</span>
      <Skeleton className={className} />
    </div>
  );
}
