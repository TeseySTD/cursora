import { systemHealth } from "@cursora/api-client";
import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router";

import { Toaster } from "@/components/ui/sonner";

const NAV = [
  { to: "/", label: "Sites", end: true },
  { to: "/statistics", label: "Statistics", end: false },
];

function ApiStatus() {
  const { data, isError } = useQuery({
    queryKey: ["system", "health"],
    queryFn: async () => (await systemHealth({ throwOnError: true })).data,
  });
  const label = isError ? "unreachable" : (data?.status ?? "…");
  const tone = isError ? "bg-red-500" : data ? "bg-emerald-500" : "bg-sidebar-foreground/40";
  return (
    <p className="flex items-center gap-2 text-xs">
      <span aria-hidden className={`size-2 rounded-full ${tone}`} />
      API: {label}
    </p>
  );
}

export function AppLayout() {
  return (
    <div className="bg-background text-foreground flex min-h-svh">
      <aside className="bg-sidebar text-sidebar-foreground sticky top-0 flex h-svh w-60 shrink-0 flex-col gap-8 px-4 py-6">
        <div className="px-3">
          <p className="text-sidebar-primary text-xl font-bold tracking-tight">Cursora</p>
          <p className="text-xs">Security console</p>
        </div>
        <nav className="flex flex-col gap-1">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `rounded-md px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? "bg-sidebar-accent text-sidebar-accent-foreground font-semibold"
                    : "hover:bg-sidebar-accent/10 hover:text-sidebar-primary"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-3">
          <ApiStatus />
        </div>
      </aside>
      <main className="min-w-0 flex-1">
        <Outlet />
        <Toaster />
      </main>
    </div>
  );
}
