import { AlertTriangle, BarChart3, CheckCircle2, FileText, RefreshCw, Wallet } from "lucide-react"

import { useState } from "react"

import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useSummaryReport } from "@/hooks/use-firm-data"
import type { SummaryReport } from "@/lib/api"
import { formatCents } from "@/lib/money"
import { cn } from "@/lib/utils"

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

function monthLabel(month: string): string {
  const [year, number] = month.split("-")
  return `${MONTH_NAMES[Number(number) - 1] ?? month} ${year}`
}

// Whole dollars for chart labels; the exact cents are in the tooltip and the boxes.
function compactDollars(cents: number): string {
  const dollars = cents / 100
  if (dollars >= 1_000_000) return `$${(dollars / 1_000_000).toFixed(1)}M`
  if (dollars >= 10_000) return `$${Math.round(dollars / 1_000)}k`
  if (dollars >= 1_000) return `$${(dollars / 1_000).toFixed(1)}k`
  return `$${Math.round(dollars)}`
}

export function ReportsPage() {
  const report = useSummaryReport()

  return (
    <div className="grid animate-in gap-6 duration-300 fade-in">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Reports</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            What this firm has quoted. Computed in the database from each proposal's own lines.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => report.refetch()} disabled={report.isFetching}>
          <RefreshCw className={cn(report.isFetching && "animate-spin")} /> Refresh
        </Button>
      </div>

      {report.isError ? (
        <QueryError error={report.error} onRetry={report.refetch} />
      ) : report.isPending ? (
        <div className="grid gap-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {Array.from({ length: 4 }, (_, index) => (
              <Skeleton key={index} className="h-28" />
            ))}
          </div>
          <Skeleton className="h-80" />
        </div>
      ) : report.data.total_proposals === 0 ? (
        <Card>
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <BarChart3 />
              </EmptyMedia>
              <EmptyTitle>Nothing to report yet</EmptyTitle>
              <EmptyDescription>Create or import proposals and their figures appear here.</EmptyDescription>
            </EmptyHeader>
          </Empty>
        </Card>
      ) : (
        <Report data={report.data} />
      )}
    </div>
  )
}

function Report({ data }: { data: SummaryReport }) {
  const share = data.needed_review_share ?? 0
  const drafts = data.count_by_status.draft ?? 0
  const inReview = data.count_by_status.needs_review ?? 0

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Wallet} label="Total quoted" value={formatCents(data.total_quoted_value)} />
        <Stat icon={FileText} label="Proposals" value={String(data.total_proposals)} />
        <Stat
          icon={AlertTriangle}
          label="Needed review"
          value={`${Math.round(share * 100)}%`}
          note={`${data.needed_review} of ${data.total_proposals}, including ones since resolved`}
        />
        <Card className="gap-3 p-4">
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <CheckCircle2 className="size-4" /> By status
          </p>
          <StatusSplit drafts={drafts} inReview={inReview} />
        </Card>
      </div>

      <MonthlyChart months={data.by_month} />
    </>
  )
}

function Stat({
  icon: Icon,
  label,
  value,
  note,
}: {
  icon: typeof Wallet
  label: string
  value: string
  note?: string
}) {
  return (
    <Card className="gap-1 p-4">
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Icon className="size-4" /> {label}
      </p>
      <p className="text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  )
}

function StatusSplit({ drafts, inReview }: { drafts: number; inReview: number }) {
  const total = Math.max(drafts + inReview, 1)
  return (
    <div className="grid gap-2">
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted">
        <div className="bg-primary transition-all duration-500" style={{ width: `${(drafts / total) * 100}%` }} />
        <div className="bg-amber-400 transition-all duration-500" style={{ width: `${(inReview / total) * 100}%` }} />
      </div>
      <div className="flex justify-between text-xs">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-full bg-primary" /> Draft <b className="tabular-nums">{drafts}</b>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-full bg-amber-400" /> Needs review{" "}
          <b className="tabular-nums">{inReview}</b>
        </span>
      </div>
    </div>
  )
}

type Month = SummaryReport["by_month"][number]

const MIN_MONTHS = 6

function shiftMonth(month: string, by: number): string {
  const [year, number] = month.split("-").map(Number)
  const date = new Date(Date.UTC(year, number - 1 + by, 1))
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`
}

// The API returns only the span from the first to the last month with proposals,
// so one month of data would draw one bar across the whole chart. Pad the window
// back to at least MIN_MONTHS, ending at the later of the last month and now.
function padMonths(months: Month[]): Month[] {
  const now = new Date()
  const current = `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`
  const last = months.length && months[months.length - 1].month > current ? months[months.length - 1].month : current
  const first = months.length ? months[0].month : last
  const byKey = new Map(months.map((month) => [month.month, month]))
  const out: Month[] = []
  for (let key = last; out.length < MIN_MONTHS || key >= first; key = shiftMonth(key, -1)) {
    out.unshift(byKey.get(key) ?? { month: key, proposal_count: 0, quoted_value: 0 })
  }
  return out
}

// A round axis top (1, 2, 2.5 or 5 × 10^n per step) so tick labels read cleanly.
function niceScale(maxCents: number, steps = 4): number[] {
  const raw = Math.max(maxCents, 100) / steps
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((candidate) => candidate >= raw) ?? raw
  return Array.from({ length: steps + 1 }, (_, index) => step * (steps - index))
}

function MonthlyChart({ months: raw }: { months: SummaryReport["by_month"] }) {
  const [hovered, setHovered] = useState<number | null>(null)
  const months = padMonths(raw)
  const ticks = niceScale(Math.max(...months.map((month) => month.quoted_value)))
  const top = ticks[0]
  const spansYears = new Set(months.map((month) => month.month.slice(0, 4))).size > 1

  return (
    <Card className="gap-4 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-medium">Quoted value per month</h2>
        <p className="text-xs text-muted-foreground">Calendar months in UTC</p>
      </div>

      <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2">
        <div className="relative h-56 w-10 text-right text-[11px] text-muted-foreground tabular-nums">
          {ticks.map((tick) => (
            <span key={tick} className="absolute right-0 -translate-y-1/2" style={{ top: `${(1 - tick / top) * 100}%` }}>
              {compactDollars(tick)}
            </span>
          ))}
        </div>
        <div className="relative h-56 overflow-hidden">
          {ticks.map((tick) => (
            <div
              key={tick}
              className={cn("pointer-events-none absolute inset-x-0 border-t", tick === 0 ? "border-border" : "border-dashed border-border/60")}
              style={{ top: `${(1 - tick / top) * 100}%` }}
            />
          ))}
          <div className="relative flex h-full items-end">
            {months.map((month, index) => {
              const height = (month.quoted_value / top) * 100
              return (
                <Tooltip key={month.month}>
                  <TooltipTrigger asChild>
                    <div
                      className="flex h-full min-w-0 flex-1 cursor-default flex-col items-center justify-end px-2"
                      onMouseEnter={() => setHovered(index)}
                      onMouseLeave={() => setHovered(null)}
                    >
                      {month.quoted_value > 0 && (
                        <span className="mb-1 text-[11px] font-medium text-foreground tabular-nums">
                          {compactDollars(month.quoted_value)}
                        </span>
                      )}
                      <div
                        className={cn(
                          "w-full max-w-8 rounded-t-md bg-gradient-to-t from-blue-500/70 to-blue-400/50 transition-all duration-500 ease-out dark:from-blue-400/60 dark:to-blue-300/40",
                          hovered === index && "from-blue-600/80 to-blue-500/70",
                          month.quoted_value === 0 && "h-0.5! rounded-full bg-none bg-muted-foreground/20",
                          hovered !== null && hovered !== index && "opacity-50",
                        )}
                        style={{ height: `${month.quoted_value > 0 ? Math.max(height, 1) : 0}%` }}
                      />
                    </div>
                  </TooltipTrigger>
                  <TooltipContent>
                    <p className="font-medium">{monthLabel(month.month)}</p>
                    <p className="tabular-nums">{formatCents(month.quoted_value)}</p>
                    <p className="text-xs opacity-70">
                      {month.proposal_count} proposal{month.proposal_count === 1 ? "" : "s"}
                    </p>
                  </TooltipContent>
                </Tooltip>
              )
            })}
          </div>
        </div>
        <div />
        <div className="flex">
          {months.map((month, index) => (
            <span
              key={month.month}
              className={cn(
                "flex-1 truncate text-center text-[11px] text-muted-foreground",
                hovered === index && "font-medium text-foreground",
              )}
            >
              {spansYears ? monthLabel(month.month) : monthLabel(month.month).split(" ")[0]}
            </span>
          ))}
        </div>
      </div>
    </Card>
  )
}
