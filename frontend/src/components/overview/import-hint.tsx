"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useUser } from "@/components/header";
import { ErrorText } from "@/components/states";
import { Button } from "@/components/ui/button";
import { api, post } from "@/lib/api";

type Dataset = { name: string; cases: number; imported: number };

/** An empty list is where a new installation starts. */
export function ImportHint() {
  const queries = useQueryClient();
  const admin = useUser()?.role === "admin";
  const datasets = useQuery({
    queryKey: ["datasets"],
    queryFn: () => api<Dataset[]>("/api/v1/datasets"),
    enabled: admin,
  });
  const load = useMutation({
    mutationFn: (dataset: string) => post("/api/v1/datasets/import", { dataset }),
    onSuccess: () => queries.invalidateQueries(),
  });
  return (
    <div className="grid justify-items-start gap-3 text-sm">
      <p className="text-muted-foreground">
        There are no incidents yet.{" "}
        {admin ? "Import a dataset to replay its incidents." : "An admin can import a dataset."}
      </p>
      {datasets.data?.map(({ name, cases }) => (
        <Button key={name} onClick={() => load.mutate(name)} disabled={load.isPending}>
          Import {name} ({cases} incidents)
        </Button>
      ))}
      {load.error && <ErrorText error={load.error} />}
    </div>
  );
}
