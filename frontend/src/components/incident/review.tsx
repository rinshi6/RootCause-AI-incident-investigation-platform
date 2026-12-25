"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ErrorText, Section, State } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { type Feedback, post, type Recommendation, type Report } from "@/lib/api";

const VERDICTS = { correct: "Correct", partly_correct: "Partly correct", incorrect: "Incorrect" };

function useSend<Body>(id: string, path: string) {
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (body: Body) => post(`/api/v1/incidents/${id}/${path}`, body),
    // Also after an error: somebody else may have decided a moment earlier.
    onSettled: () => queries.invalidateQueries({ queryKey: ["incident", id, "report"] }),
  });
}

function Action({ id, item, canWork }: { id: string; item: Recommendation; canWork: boolean }) {
  const decide = useSend<{ approved: boolean }>(id, `recommendations/${item.id}/decision`);
  const details = {
    Why: item.reason,
    Action: item.action,
    Risk: item.risk,
    "How to check": item.verification,
    "How to undo": item.rollback,
    Prevention: item.prevention,
  };
  return (
    <li className="grid gap-3 rounded-lg border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium">{item.title}</h3>
        <State of={item.status} className="text-sm" />
      </div>
      <dl className="grid gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[8rem_1fr]">
        {Object.entries(details).map(([name, text]) => (
          <div key={name} className="contents">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="max-w-prose">{text}</dd>
          </div>
        ))}
      </dl>
      {canWork && item.status === "pending" && (
        <div className="flex gap-2">
          <Button
            size="sm"
            disabled={decide.isPending}
            aria-label={`Approve: ${item.title}`}
            onClick={() => decide.mutate({ approved: true })}
          >
            Approve
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={decide.isPending}
            aria-label={`Reject: ${item.title}`}
            onClick={() => decide.mutate({ approved: false })}
          >
            Reject
          </Button>
        </div>
      )}
      {decide.error && <ErrorText error={decide.error} />}
    </li>
  );
}

function Verdict({ id, services }: { id: string; services: string[] }) {
  const send = useSend<Feedback>(id, "feedback");
  const [verdict, setVerdict] = useState<Feedback["verdict"]>();
  return (
    <form
      className="grid max-w-xl gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!verdict) return;
        const form = new FormData(event.currentTarget);
        send.mutate({
          verdict,
          corrected_service: String(form.get("service") ?? "") || null,
          comment: String(form.get("comment")).trim() || null,
        });
      }}
    >
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="mb-1.5 font-medium">Is the first suspect the real cause?</legend>
        {Object.entries(VERDICTS).map(([value, text]) => (
          <label key={value} className="flex items-center gap-2">
            <input
              type="radio"
              name="verdict"
              value={value}
              required
              className="size-4 accent-primary"
              onChange={() => setVerdict(value as Feedback["verdict"])}
            />
            {text}
          </label>
        ))}
      </fieldset>
      {verdict && verdict !== "correct" && (
        <div className="grid justify-items-start gap-1.5">
          <Label htmlFor="service">Real cause, if you know it</Label>
          <NativeSelect id="service" name="service" defaultValue="">
            <NativeSelectOption value="">Unknown</NativeSelectOption>
            {services.map((service) => (
              <NativeSelectOption key={service} value={service}>
                {service}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
      )}
      <div className="grid gap-1.5">
        <Label htmlFor="comment">Comment (optional)</Label>
        <Textarea id="comment" name="comment" maxLength={2000} />
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={send.isPending}>
          Send
        </Button>
        <span role="status" className="text-sm">
          {send.isSuccess && "Thank you, your judgement is saved."}
        </span>
      </div>
      {send.error && <ErrorText error={send.error} />}
    </form>
  );
}

export function Review({
  id,
  report,
  services,
  canWork,
}: {
  id: string;
  report: Report;
  services: string[];
  canWork: boolean;
}) {
  return (
    <>
      <Section
        title="Recommended actions"
        note="An approval is only recorded. This platform never changes a system by itself."
      >
        {report.recommendations.length === 0 ? (
          <p className="text-sm text-muted-foreground">There are no recommendations.</p>
        ) : (
          <ul className="grid gap-4">
            {report.recommendations.map((item) => (
              <Action key={item.id} id={id} item={item} canWork={canWork} />
            ))}
          </ul>
        )}
      </Section>
      <Section title="Human review" aside={<State of={report.review_status} className="text-sm" />}>
        {report.corrected_service && (
          <p className="text-sm">Real cause: {report.corrected_service}</p>
        )}
        {report.reviewer_comment && (
          <p className="max-w-prose text-sm break-words">Comment: {report.reviewer_comment}</p>
        )}
        {canWork ? (
          <Verdict key={report.result.investigation_id} id={id} services={services} />
        ) : (
          <p className="text-sm text-muted-foreground">Engineers can judge this result.</p>
        )}
      </Section>
    </>
  );
}
