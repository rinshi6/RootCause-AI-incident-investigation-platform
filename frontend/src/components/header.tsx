"use client";

import { useQuery } from "@tanstack/react-query";
import { LogOut, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Button } from "@/components/ui/button";
import { api, type User } from "@/lib/api";
import { cn } from "@/lib/utils";

const PAGES = [
  { href: "/", name: "Incidents" },
  { href: "/evaluations", name: "Evaluation" },
];

export function useUser(): User | undefined {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => api<User>("/api/v1/auth/me"),
    staleTime: Number.POSITIVE_INFINITY,
  }).data;
}

/** Hides buttons that would only fail. It is the API that enforces the role. */
export function useCanWork(): boolean {
  const role = useUser()?.role;
  return role === "engineer" || role === "admin";
}

async function signOut() {
  await api("/api/session", { method: "DELETE" });
  window.location.assign("/sign-in");
}

export function Header() {
  const path = usePathname();
  const user = useUser();
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <header className="border-b bg-card">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
        <span className="font-semibold">RootCause AI</span>
        <nav aria-label="Pages" className="flex gap-1">
          {PAGES.map(({ href, name }) => {
            const current = href === "/" ? !path.startsWith("/evaluations") : path === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={path === href ? "page" : undefined}
                className={cn(
                  "rounded-md px-3 py-1.5 text-sm hover:bg-accent",
                  current ? "bg-accent font-medium" : "text-muted-foreground",
                )}
              >
                {name}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-2 text-sm">
          {user && (
            <span className="hidden text-muted-foreground sm:inline">
              {user.email} ({user.role})
            </span>
          )}
          <Button
            variant="ghost"
            size="icon"
            aria-label="Switch between light and dark"
            onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          >
            <Sun className="hidden dark:block" aria-hidden />
            <Moon className="dark:hidden" aria-hidden />
          </Button>
          <Button variant="ghost" size="icon" aria-label="Sign out" onClick={signOut}>
            <LogOut aria-hidden />
          </Button>
        </div>
      </div>
    </header>
  );
}
