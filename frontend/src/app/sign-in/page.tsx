import type { Metadata } from "next";
import { SignInForm } from "@/components/sign-in-form";

export const metadata: Metadata = { title: "Sign in" };

export default function SignInPage() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold">RootCause AI</h1>
        <p className="text-sm text-muted-foreground">Sign in to investigate incidents.</p>
      </div>
      <SignInForm />
    </main>
  );
}
