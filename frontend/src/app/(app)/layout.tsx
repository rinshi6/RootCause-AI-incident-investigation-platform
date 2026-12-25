import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Header } from "@/components/header";
import { SESSION_COOKIE } from "@/lib/backend";

/** Pages for people who signed in. The API checks the token again on every request. */
export default async function AppLayout({ children }: { children: ReactNode }) {
  if (!(await cookies()).has(SESSION_COOKIE)) redirect("/sign-in");
  return (
    <>
      <a
        href="#main"
        className="sr-only z-20 rounded-md bg-background p-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to the content
      </a>
      <Header />
      <main
        id="main"
        tabIndex={-1}
        className="mx-auto grid max-w-7xl grid-cols-[minmax(0,1fr)] gap-6 p-4 outline-none sm:p-6"
      >
        {children}
      </main>
    </>
  );
}
