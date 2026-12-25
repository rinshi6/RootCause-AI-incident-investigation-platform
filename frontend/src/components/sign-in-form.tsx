"use client";

import { useMutation } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { ErrorText } from "./states";

export function SignInForm() {
  const signIn = useMutation({
    mutationFn: (form: FormData) => api<void>("/api/session", { method: "POST", body: form }),
    // A full page load, so that nothing of an earlier user stays in memory.
    onSuccess: () => window.location.assign("/"),
  });
  return (
    <form
      className="grid gap-4"
      // Before the scripts are loaded, a GET form would put the password into the address.
      method="post"
      onSubmit={(event) => {
        event.preventDefault();
        signIn.mutate(new FormData(event.currentTarget));
      }}
    >
      <div className="grid gap-1.5">
        <Label htmlFor="email">Email</Label>
        <Input id="email" name="email" type="email" autoComplete="username" required />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="password">Password</Label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
      </div>
      {signIn.error && <ErrorText error={signIn.error} />}
      <Button type="submit" size="lg" disabled={signIn.isPending || signIn.isSuccess}>
        Sign in
      </Button>
    </form>
  );
}
