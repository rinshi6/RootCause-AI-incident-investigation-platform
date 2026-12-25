import { Section, State } from "@/components/states";
import type { Investigation, Progress } from "@/lib/api";
import { dollars, seconds, words } from "@/lib/words";

type Step = Progress["steps"][number];

function duration({ started_at, finished_at }: Step): string {
  if (!finished_at) return "";
  return seconds((Date.parse(finished_at) - Date.parse(started_at)) / 1000);
}

export function ProgressSteps({
  investigation,
  progress,
}: {
  investigation: Investigation;
  progress?: Progress;
}) {
  const status = progress?.status ?? investigation.status;
  const error = progress?.error_code ?? investigation.error_code;
  const steps = progress?.steps ?? [];
  return (
    <Section
      title="Progress"
      note={`${words(investigation.variant)}, ${dollars(progress?.cost_usd ?? investigation.cost_usd)} spent`}
      aside={
        // Screen readers announce a change of the status, but not every single step.
        <span role="status" data-testid="investigation-status" className="text-sm font-medium">
          <State of={status} />
        </span>
      }
    >
      {error && <p className="text-sm">Reason: {words(error)}</p>}
      {steps.length > 0 && (
        <ol className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
          {steps.map((step) => (
            <li
              key={`${step.step} ${step.started_at}`}
              className="flex items-baseline justify-between gap-3 border-b pb-2"
            >
              <span>
                {words(step.step)}
                {step.attempt > 1 && (
                  <span className="text-muted-foreground"> (try {step.attempt})</span>
                )}
                {step.error_code && (
                  <span className="block text-muted-foreground">{words(step.error_code)}</span>
                )}
              </span>
              <span className="flex gap-2 text-muted-foreground tabular-nums">
                {duration(step)}
                <State of={step.status} className="text-foreground" />
              </span>
            </li>
          ))}
        </ol>
      )}
    </Section>
  );
}
