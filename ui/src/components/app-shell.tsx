import { BarChart3, FileText, FlaskConical, Inbox, LayoutDashboard, Table2 } from "lucide-react"
import { NavLink, Outlet } from "react-router"

import { ApiStatus } from "@/components/api-status"
import { FirmSwitcher } from "@/components/firm-switcher"
import { ModeToggle } from "@/components/mode-toggle"
import { Badge } from "@/components/ui/badge"
import { Separator } from "@/components/ui/separator"
import { cn } from "@/lib/utils"

// A firm's own nav: scoped to that firm's data only.
const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, ready: true },
  { to: "/fee-table", label: "Fee table", icon: Table2, ready: true },
  { to: "/proposals", label: "Proposals", icon: FileText, ready: true },
  { to: "/imports", label: "Imports", icon: Inbox, ready: true },
  { to: "/reports", label: "Reports", icon: BarChart3, ready: true },
  { to: "/evals", label: "Evaluations", icon: FlaskConical, ready: true },
]

export function AppShell() {
  return (
    <div className="min-h-svh">
      <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
          <span className="flex items-center gap-2 font-semibold tracking-tight">
            <span className="grid size-7 place-items-center rounded-md bg-primary text-xs font-bold text-primary-foreground">
              T2P
            </span>
            <span className="hidden sm:inline">Mini T2P</span>
          </span>
          <Separator orientation="vertical" className="mx-1 !h-5" />
          <FirmSwitcher />
          <div className="ml-auto flex items-center gap-2">
            <ApiStatus />
            <ModeToggle />
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4">
          {NAV.map(({ to, label, icon: Icon, ready }) =>
            ready ? (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                className={({ isActive }) =>
                  cn(
                    "relative flex items-center gap-2 px-3 py-2.5 text-sm text-muted-foreground transition-colors hover:text-foreground",
                    "after:absolute after:inset-x-3 after:-bottom-px after:h-0.5 after:rounded-full after:transition-colors",
                    isActive && "text-foreground after:bg-foreground",
                  )
                }
              >
                <Icon className="size-4" />
                {label}
              </NavLink>
            ) : (
              <span
                key={to}
                className="flex cursor-not-allowed items-center gap-2 px-3 py-2.5 text-sm text-muted-foreground/50"
                title="Arrives with a later stage of the API"
              >
                <Icon className="size-4" />
                {label}
                <Badge variant="outline" className="px-1.5 py-0 text-[10px] font-normal">
                  soon
                </Badge>
              </span>
            ),
          )}
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  )
}
