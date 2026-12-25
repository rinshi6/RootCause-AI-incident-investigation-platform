"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ErrorText } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { type Investigation, post, type Variant } from "@/lib/api";
import { words } from "@/lib/words";

/** The most that one investigation may spend. The API stops before it is reached. */
const LIMIT_USD = "0.05";
const VARIANTS: Variant[] = [
  "statistical",
  "llm_no_rag",
  "llm_vector_rag",
  "llm_hybrid_rag",
  "llm_agentic_rag",
];

export function Investigate({ id, busy }: { id: string; busy: boolean }) {
  const queries = useQueryClient();
  const [variant, setVariant] = useState<Variant>("statistical");
  // The key stays the same until the request succeeds. So a click after a lost answer cannot
  // start, and pay for, a second investigation.
  const key = useRef<string>(undefined);
  const start = useMutation({
    mutationFn: () => {
      key.current ??= crypto.randomUUID();
      return post<Investigation>(
        `/api/v1/incidents/${id}/investigate`,
        { variant, max_cost_usd: LIMIT_USD },
        { "Idempotency-Key": key.current },
      );
    },
    onSuccess: (investigation) => {
      key.current = undefined;
      queries.setQueryData(["incident", id, "status"], investigation);
    },
  });
  const paid = variant !== "statistical";
  return (
    <form
      className="grid gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate();
      }}
    >
      <Label htmlFor="variant">Investigate with</Label>
      <div className="flex gap-2">
        <NativeSelect
          id="variant"
          value={variant}
          aria-describedby="variant-cost"
          onChange={(event) => {
            key.current = undefined; // a different request
            setVariant(event.target.value as Variant);
          }}
        >
          {VARIANTS.map((name) => (
            <NativeSelectOption key={name} value={name}>
              {words(name)}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <Button type="submit" disabled={busy || start.isPending}>
          {busy ? "Running" : "Start"}
        </Button>
      </div>
      <p id="variant-cost" className="text-xs text-muted-foreground">
        {paid ? `Uses paid OpenAI calls, at most $${LIMIT_USD}` : "Free, without a model"}
      </p>
      {start.error && <ErrorText error={start.error} />}
    </form>
  );
}
