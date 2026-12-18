import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowLeft,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FlaskConical,
  Gavel,
  History,
  Inbox,
  Loader2,
  Minus,
  PartyPopper,
  Pencil,
  Play,
  Plus,
  Quote,
  RotateCw,
  Ruler,
  Settings2,
  Sparkles,
  StickyNote,
  Trash2,
  Undo2,
  WandSparkles,
  XCircle,
} from "lucide-react"
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Link, useSearchParams } from "react-router"
import { toast } from "sonner"

import { QueryError } from "@/components/query-error"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useActiveFirm, useFeeTable } from "@/hooks/use-firm-data"
import {
  api,
  type CaseDefinition,
  type CaseResult,
  type EvalClassification,
  type EvalMissKind,
  type EvalOutcome,
  type EvalOverview,
  type EvalRunKind,
  type EvalRunStatus,
  type EvalSource,
  type EvalTag,
  type InboxItem,
  type MappingView,
  type MetricDefinition,
  type ResolvedCase,
  type RunDetail,
  type RunResult,
  type RunSummary,
  type TriageChange,
} from "@/lib/api"
import { formatCents } from "@/lib/money"
import { cn } from "@/lib/utils"

// ================================================================================ vocabulary

const NOT_OFFERED = "__none__"
const ALL = "__all__"

const TAGS: EvalTag[] = ["golden", "adversarial", "ambiguous", "edge_case", "negative"]

const TAG_META: Record<EvalTag, { label: string; className: string; dot: string; blurb: string }> = {
  golden: {
    label: "Golden",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
    dot: "bg-amber-500",
    blurb: "A clear, representative conversation with one right answer.",
  },
  adversarial: {
    label: "Adversarial",
    className: "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300",
    dot: "bg-rose-500",
    blurb: "Tries to trick the model: misleading asks, pressure, injected instructions.",
  },
  ambiguous: {
    label: "Ambiguous",
    className: "border-violet-500/30 bg-violet-500/10 text-violet-700 dark:text-violet-300",
    dot: "bg-violet-500",
    blurb: "Unclear asks that should be raised for review rather than guessed.",
  },
  edge_case: {
    label: "Edge case",
    className: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300",
    dot: "bg-sky-500",
    blurb: "Unusual quantities, free units, boundaries and odd phrasing.",
  },
  negative: {
    label: "Negative",
    className: "border-slate-500/30 bg-slate-500/10 text-slate-700 dark:text-slate-300",
    dot: "bg-slate-500",
    blurb: "Things that must NOT be quoted: unoffered or out-of-scope services.",
  },
}

const SOURCE_META: Record<EvalSource, { label: string; className: string }> = {
  golden: { label: "Shared set", className: "text-muted-foreground" },
  generated: {
    label: "AI-generated",
    className: "border-fuchsia-500/30 text-fuchsia-700 dark:text-fuchsia-300",
  },
  custom: { label: "Custom", className: "border-teal-500/30 text-teal-700 dark:text-teal-300" },
}

const KIND_META: Record<
  EvalRunKind,
  {
    label: string
    short: string
    description: string
    icon: typeof Ruler
    accent: string
    glow: string
    pill: string
  }
> = {
  deterministic: {
    label: "Deterministic Evaluation",
    short: "Deterministic",
    description:
      "Exact, repeatable scoring: lines, quantities, totals, forbidden services and review items compared with each case's expected answer.",
    icon: Ruler,
    accent: "bg-sky-500/10 text-sky-600 dark:text-sky-400",
    glow: "from-sky-500/10",
    pill: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300",
  },
  llm_judge: {
    label: "LLM-as-a-Judge Evaluation",
    short: "LLM-as-a-Judge",
    description:
      "Everything deterministic scoring checks, plus a judge model verifies that each line's and review item's quoted evidence really supports it.",
    icon: Gavel,
    accent: "bg-violet-500/10 text-violet-600 dark:text-violet-400",
    glow: "from-violet-500/10",
    pill: "border-violet-500/30 bg-violet-500/10 text-violet-700 dark:text-violet-300",
  },
}
const KINDS: EvalRunKind[] = ["deterministic", "llm_judge"]

const STATUS_META: Record<EvalRunStatus, { label: string; className: string }> = {
  running: { label: "Running", className: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300" },
  finished: {
    label: "Finished",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  },
  failed: { label: "Failed", className: "border-destructive/30 bg-destructive/10 text-destructive" },
  interrupted: {
    label: "Interrupted",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  },
}

const OUTCOME_META: Record<EvalOutcome, { label: string; className: string; icon: typeof Check }> = {
  pass: {
    label: "Pass",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
    icon: CheckCircle2,
  },
  fail: { label: "Fail", className: "border-destructive/30 bg-destructive/10 text-destructive", icon: XCircle },
  error: {
    label: "Error",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
    icon: AlertTriangle,
  },
}

const CLASSIFICATION_LABEL: Record<EvalClassification, string> = {
  accepted: "Accepted",
  needs_case_fix: "Needs case fix",
  needs_code_fix: "Needs code/prompt fix",
}

const MISS_LABEL: Record<EvalMissKind, string> = {
  error: "Error",
  missing_line: "Missing line",
  wrong_quantity: "Wrong quantity",
  extra_line: "Extra line",
  forbidden_line: "Forbidden line",
  too_many_lines: "Too many lines",
  total: "Total",
  missing_review: "Missing review",
  judge_disputed: "Judge disputed",
}

// ================================================================================== helpers

const keys = {
  mapping: (f: string) => ["eval-mapping", f],
  cases: (f: string) => ["eval-cases", f],
  runs: (f: string) => ["eval-runs", f],
  run: (f: string, id: string) => ["eval-run", f, id],
  inboxAll: (f: string) => ["eval-inbox", f],
  inbox: (f: string, status: string) => ["eval-inbox", f, status],
  overview: (f: string) => ["eval-overview", f],
  metrics: (f: string) => ["eval-metrics", f],
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback
}

function tagMeta(tag: string) {
  return TAG_META[tag as EvalTag] ?? { label: tag, className: "", dot: "bg-muted-foreground", blurb: "" }
}

function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—"
  if (ms < 1000) return `${Math.round(ms)} ms`
  const s = ms / 1000
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`
  const m = Math.floor(s / 60)
  return `${m}m ${Math.round(s % 60)}s`
}

function formatMetric(value: number | null | undefined, format: MetricDefinition["format"]): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—"
  switch (format) {
    case "percent": {
      const p = value * 100
      return `${Number.isInteger(Math.round(p * 10) / 10) ? Math.round(p) : p.toFixed(1)}%`
    }
    case "count":
      return Number.isInteger(value) ? value.toLocaleString("en-US") : value.toFixed(1)
    case "cents":
      return formatCents(Math.round(value))
    case "ms":
      return formatMs(value)
    case "ratio":
      return value.toFixed(2)
  }
}

function formatDelta(delta: number, format: MetricDefinition["format"]): string {
  const sign = delta > 0 ? "+" : delta < 0 ? "−" : "±"
  const abs = Math.abs(delta)
  switch (format) {
    case "percent":
      return `${sign}${(abs * 100).toFixed(1)} pts`
    case "count":
      return `${sign}${Number.isInteger(abs) ? abs : abs.toFixed(1)}`
    case "cents":
      return `${sign}${formatCents(Math.round(abs))}`
    case "ms":
      return `${sign}${formatMs(abs)}`
    case "ratio":
      return `${sign}${abs.toFixed(2)}`
  }
}

const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" })
function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "—"
  const diff = (new Date(iso).getTime() - Date.now()) / 1000
  const abs = Math.abs(diff)
  if (abs < 45) return "just now"
  if (abs < 3600) return RELATIVE.format(Math.round(diff / 60), "minute")
  if (abs < 86400) return RELATIVE.format(Math.round(diff / 3600), "hour")
  if (abs < 86400 * 30) return RELATIVE.format(Math.round(diff / 86400), "day")
  return new Date(iso).toLocaleDateString()
}
function absoluteTime(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleString() : "—"
}

function passRate(run: RunSummary): number | null {
  const fromMetrics = run.metrics.pass_rate
  if (fromMetrics !== null && fromMetrics !== undefined) return fromMetrics
  return run.completed > 0 ? run.passed / run.completed : null
}

function shortId(id: string) {
  return id.slice(0, 8)
}

// Every eval query refetches on focus: switching windows always shows the stored truth.
const LIVE = { refetchOnWindowFocus: true } as const

function useMetricDefs() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: keys.metrics(firm.id),
    queryFn: () => api.listEvalMetrics(firm.apiKey),
    staleTime: Infinity,
  })
}

function useRuns() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: keys.runs(firm.id),
    queryFn: () => api.listEvalRuns(firm.apiKey, { limit: 200 }),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 2500 : false),
    ...LIVE,
  })
}

function useOverview() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: keys.overview(firm.id),
    queryFn: () => api.getEvalOverview(firm.apiKey),
    refetchInterval: (q) => (q.state.data?.running_runs.length ? 2500 : false),
    ...LIVE,
  })
}

function useCases() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: keys.cases(firm.id),
    queryFn: () => api.listEvalCases(firm.apiKey),
    ...LIVE,
  })
}

function useMapping() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: keys.mapping(firm.id),
    queryFn: () => api.getMapping(firm.apiKey),
    ...LIVE,
  })
}

function invalidateRunData(queryClient: QueryClient, firmId: string) {
  queryClient.invalidateQueries({ queryKey: keys.runs(firmId) })
  queryClient.invalidateQueries({ queryKey: keys.overview(firmId) })
  queryClient.invalidateQueries({ queryKey: keys.inboxAll(firmId) })
}

// When a run stops running (here or in another tab), refresh everything that depends on it.
function useRunCompletionWatcher(overview: EvalOverview | undefined) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const previous = useRef<string[] | null>(null)
  const running = overview?.running_runs.join(",") ?? null
  useEffect(() => {
    if (running === null) return
    const now = running ? running.split(",") : []
    const before = previous.current
    previous.current = now
    if (before === null) return
    const finished = before.filter((id) => !now.includes(id))
    const started = now.filter((id) => !before.includes(id))
    if (finished.length === 0 && started.length === 0) return
    queryClient.invalidateQueries({ queryKey: keys.runs(firm.id) })
    queryClient.invalidateQueries({ queryKey: keys.inboxAll(firm.id) })
    for (const id of finished) queryClient.invalidateQueries({ queryKey: keys.run(firm.id, id) })
  }, [running, firm.id, queryClient])
}

// Page state lives in the URL, so leaving and coming back restores it exactly.
type Tab = "runs" | "cases" | "inbox"
function usePageParams() {
  const [params, setParams] = useSearchParams()
  const get = (name: string) => params.get(name)
  const set = (changes: Record<string, string | null>, push = false) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [k, v] of Object.entries(changes)) {
          if (v === null || v === "") next.delete(k)
          else next.set(k, v)
        }
        return next
      },
      { replace: !push },
    )
  const openRun = (id: string) => set({ tab: "runs", run: id, show: null, rtag: null }, true)
  return { get, set, openRun }
}

// ================================================================================ small bits

function TagBadge({ tag, className }: { tag: string; className?: string }) {
  const meta = tagMeta(tag)
  return (
    <Badge variant="outline" className={cn("gap-1.5 font-medium", meta.className, className)}>
      <span className={cn("size-1.5 rounded-full", meta.dot)} />
      {meta.label}
    </Badge>
  )
}

function SourceBadge({ source }: { source: EvalSource }) {
  const meta = SOURCE_META[source] ?? SOURCE_META.custom
  return (
    <Badge variant="outline" className={cn("gap-1 font-normal", meta.className)}>
      {source === "generated" && <Sparkles />}
      {meta.label}
    </Badge>
  )
}

function KindPill({ kind, short }: { kind: EvalRunKind; short?: boolean }) {
  const meta = KIND_META[kind]
  const Icon = meta.icon
  return (
    <Badge variant="outline" className={cn("gap-1 font-medium", meta.pill)}>
      <Icon />
      {short ? meta.short : meta.label}
    </Badge>
  )
}

function StatusPill({ status }: { status: EvalRunStatus }) {
  const meta = STATUS_META[status]
  return (
    <Badge variant="outline" className={cn("gap-1.5", meta.className)}>
      {status === "running" && <LiveDot />}
      {meta.label}
    </Badge>
  )
}

function OutcomePill({ outcome }: { outcome: EvalOutcome }) {
  const meta = OUTCOME_META[outcome]
  const Icon = meta.icon
  return (
    <Badge variant="outline" className={cn("gap-1", meta.className)}>
      <Icon />
      {meta.label}
    </Badge>
  )
}

function LiveDot() {
  return (
    <span className="relative flex size-2">
      <span className="absolute inline-flex size-full animate-ping rounded-full bg-sky-400 opacity-75" />
      <span className="relative inline-flex size-2 rounded-full bg-sky-500" />
    </span>
  )
}

function RunBar({ run, className }: { run: RunSummary; className?: string }) {
  const total = Math.max(run.case_count, 1)
  const seg = (n: number) => `${(n / total) * 100}%`
  return (
    <div className={cn("flex h-1.5 w-full overflow-hidden rounded-full bg-muted", className)}>
      <div className="bg-emerald-500 transition-all duration-500" style={{ width: seg(run.passed) }} />
      <div className="bg-destructive transition-all duration-500" style={{ width: seg(run.failed) }} />
      <div className="bg-amber-500 transition-all duration-500" style={{ width: seg(run.errored) }} />
      {run.status === "running" && (
        <div className="animate-pulse bg-sky-500/40" style={{ width: seg(1) }} />
      )}
    </div>
  )
}

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null
  const w = 96
  const h = 28
  const points = values
    .map((v, i) => `${(i / (values.length - 1)) * w},${h - 2 - v * (h - 4)}`)
    .join(" ")
  return (
    <svg width={w} height={h} className="overflow-visible text-primary/70" aria-hidden>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinejoin="round" />
      {(() => {
        const last = values[values.length - 1]
        return <circle cx={w} cy={h - 2 - last * (h - 4)} r={2.5} className="fill-primary" />
      })()}
    </svg>
  )
}

function TagMultiSelect({
  value,
  onChange,
  counts,
  placeholder = "All tags",
  size = "sm",
}: {
  value: EvalTag[]
  onChange: (tags: EvalTag[]) => void
  counts?: Partial<Record<EvalTag, number>>
  placeholder?: string
  size?: "sm" | "default"
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size={size} className="justify-between gap-2 font-normal">
          {value.length === 0 ? (
            <span className="text-muted-foreground">{placeholder}</span>
          ) : (
            <span className="flex items-center gap-1">
              {value.map((t) => (
                <span key={t} className={cn("size-2 rounded-full", tagMeta(t).dot)} />
              ))}
              <span>
                {value.length === 1 ? tagMeta(value[0]).label : `${value.length} tags`}
              </span>
            </span>
          )}
          <ChevronDown className="opacity-50" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-56">
        <DropdownMenuLabel>Only cases tagged</DropdownMenuLabel>
        {TAGS.map((tag) => (
          <DropdownMenuCheckboxItem
            key={tag}
            checked={value.includes(tag)}
            onSelect={(e) => e.preventDefault()}
            onCheckedChange={(checked) =>
              onChange(checked ? [...value, tag] : value.filter((t) => t !== tag))
            }
          >
            <span className={cn("size-2 rounded-full", tagMeta(tag).dot)} />
            {tagMeta(tag).label}
            {counts && (
              <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                {counts[tag] ?? 0}
              </span>
            )}
          </DropdownMenuCheckboxItem>
        ))}
        {value.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => onChange([])}>Clear</DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function Segmented<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T
  onChange: (value: T) => void
  options: { value: T; label: ReactNode }[]
}) {
  return (
    <Tabs value={value} onValueChange={(v) => onChange(v as T)}>
      <TabsList>
        {options.map((o) => (
          <TabsTrigger key={o.value} value={o.value} className="gap-1.5">
            {o.label}
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  )
}

function CountChip({ n, tone = "muted" }: { n: number; tone?: "muted" | "destructive" }) {
  return (
    <span
      className={cn(
        "ml-0.5 inline-flex h-4.5 min-w-4.5 items-center justify-center rounded-full px-1 text-[10px] font-semibold tabular-nums",
        tone === "destructive" && n > 0
          ? "bg-destructive text-white dark:bg-destructive/70"
          : "bg-foreground/10 text-foreground/70",
      )}
    >
      {n}
    </span>
  )
}

// ===================================================================================== page

export function EvalsPage() {
  const firm = useActiveFirm()
  const page = usePageParams()
  const mapping = useMapping()
  const overview = useOverview()
  useRunCompletionWatcher(overview.data)
  const [mappingOpen, setMappingOpen] = useState(false)

  const tab = (page.get("tab") as Tab | null) ?? "runs"
  const inboxOpen = overview.data?.inbox_open ?? 0

  if (mapping.isLoading) return <PageSkeleton />
  if (mapping.isError)
    return (
      <div className="grid gap-4">
        <PageHeader firmName={firm.name} />
        <QueryError error={mapping.error} onRetry={mapping.refetch} />
        <p className="text-sm text-muted-foreground">
          Evaluations need a fee table.{" "}
          <Link to="/fee-table" className="font-medium text-foreground underline underline-offset-4">
            Open the fee table
          </Link>{" "}
          to upload one or load the sample.
        </p>
      </div>
    )

  const data = mapping.data!
  const gate = data.status === "needs_approval"

  return (
    <div className="grid animate-in gap-6 duration-300 fade-in">
      <PageHeader firmName={firm.name}>
        {!gate && (
          <>
            <MappingChip data={data} onEdit={() => setMappingOpen(true)} />
            <Button
              variant="outline"
              size="sm"
              onClick={() => page.set({ tab: "inbox", run: null }, true)}
              className={cn(inboxOpen > 0 && "border-destructive/30")}
            >
              <Inbox /> Inbox <CountChip n={inboxOpen} tone="destructive" />
            </Button>
          </>
        )}
      </PageHeader>

      {gate ? (
        <Card className="animate-in gap-4 p-5 fade-in slide-in-from-bottom-2">
          <div className="flex items-start gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
              <Settings2 className="size-4" />
            </span>
            <div>
              <p className="font-semibold">One-time setup: map the cases' services to your codes</p>
              <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
                Cases are written in services; we need your fee table codes for them. This is asked
                once — later fee table versions inherit it, and you can edit it any time. "Not
                offered" isn't a gap: those become expected review items.
              </p>
            </div>
          </div>
          <MappingEditor data={data} gate />
        </Card>
      ) : (
        <>
          {data.unmapped_rows.length > 0 && (
            <button
              type="button"
              onClick={() => setMappingOpen(true)}
              className="flex w-full animate-in items-center gap-3 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-2.5 text-left text-sm transition-colors fade-in hover:bg-amber-500/10"
            >
              <Plus className="size-4 shrink-0 text-amber-600 dark:text-amber-400" />
              <span className="flex-1">
                <span className="font-medium">
                  {data.unmapped_rows.length} fee table row
                  {data.unmapped_rows.length === 1 ? " isn't" : "s aren't"} mapped
                </span>{" "}
                <span className="text-muted-foreground">
                  — new catalogue items cases can't expect yet. Map or add them in one click.
                </span>
              </span>
              <span className="text-xs font-medium text-amber-700 dark:text-amber-300">Review →</span>
            </button>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            {KINDS.map((kind) => (
              <LauncherCard key={kind} kind={kind} />
            ))}
          </div>

          <div className="grid gap-4">
            <Tabs
              value={tab}
              onValueChange={(v) =>
                page.set({ tab: v, run: v === "runs" ? page.get("run") : null }, true)
              }
            >
              <TabsList className="h-10">
                <TabsTrigger value="runs" className="px-3">
                  <History /> Runs
                </TabsTrigger>
                <TabsTrigger value="cases" className="px-3">
                  <FlaskConical /> Cases
                </TabsTrigger>
                <TabsTrigger value="inbox" className="px-3">
                  <Inbox /> Failed Cases Inbox <CountChip n={inboxOpen} tone="destructive" />
                </TabsTrigger>
              </TabsList>
            </Tabs>

            <div key={tab} className="animate-in duration-200 fade-in">
              {tab === "runs" && <RunsTab />}
              {tab === "cases" && <CasesTab />}
              {tab === "inbox" && <InboxTab />}
            </div>
          </div>
        </>
      )}

      <Dialog open={mappingOpen} onOpenChange={setMappingOpen}>
        <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle>Service mapping</DialogTitle>
            <DialogDescription>
              Which of your fee table codes each case service means. Saved changes apply to the next
              run; past runs keep the mapping they were scored with (see their fingerprint).
            </DialogDescription>
          </DialogHeader>
          {mappingOpen && <MappingEditor data={data} onDone={() => setMappingOpen(false)} />}
        </DialogContent>
      </Dialog>
    </div>
  )
}

function PageHeader({ firmName, children }: { firmName: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-linear-to-br from-primary/15 to-primary/5 text-primary ring-1 ring-primary/10">
          <FlaskConical className="size-5" />
        </span>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Evaluations</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
            Benchmark model, prompt and code quality on <strong>{firmName}</strong>'s own catalogue.
            Every run, case result and verdict is stored — leave and come back any time.
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  )
}

function PageSkeleton() {
  return (
    <div className="grid gap-6">
      <Skeleton className="h-12 w-80" />
      <div className="grid gap-4 md:grid-cols-2">
        <Skeleton className="h-44" />
        <Skeleton className="h-44" />
      </div>
      <Skeleton className="h-10 w-96" />
      <Skeleton className="h-64" />
    </div>
  )
}

// ================================================================================== mapping

function MappingChip({ data, onEdit }: { data: MappingView; onEdit: () => void }) {
  const inherited = data.carried_from !== null && data.carried_from !== data.fee_table_version
  return (
    <div className="flex items-center gap-1 rounded-full border bg-card py-0.5 pr-0.5 pl-3 text-xs shadow-xs">
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="flex items-center gap-1.5">
            <CheckCircle2 className="size-3.5 text-emerald-500" />
            <span className="font-medium">Mapping</span>
            <span className="text-muted-foreground">
              fee table v{data.fee_table_version}
              {inherited && `, inherited from v${data.carried_from}`}
            </span>
          </span>
        </TooltipTrigger>
        <TooltipContent>
          Approved {data.approved_at ? absoluteTime(data.approved_at) : ""} ·{" "}
          {data.entries.filter((e) => e.chosen_code).length} of {data.entries.length} services offered
        </TooltipContent>
      </Tooltip>
      <Button variant="ghost" size="xs" className="rounded-full" onClick={onEdit}>
        <Settings2 /> Edit mapping
      </Button>
    </div>
  )
}

function MappingEditor({
  data,
  gate,
  onDone,
}: {
  data: MappingView
  gate?: boolean
  onDone?: () => void
}) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const feeTable = useFeeTable()
  const [chosen, setChosen] = useState<Record<string, string>>({})

  const base = (service: string): string => {
    const e = data.entries.find((x) => x.service === service)
    if (!e) return NOT_OFFERED
    if (data.status === "approved") return e.chosen_code ?? NOT_OFFERED
    return e.chosen_code ?? e.suggested_code ?? NOT_OFFERED
  }
  const current = (service: string) => chosen[service] ?? base(service)
  const dirty = Object.entries(chosen).some(([s, v]) => v !== base(s))
  const entriesBody = (override?: Record<string, string>) =>
    data.entries.map((e) => {
      const v = override?.[e.service] ?? current(e.service)
      return { service: e.service, code: v === NOT_OFFERED ? null : v }
    })

  const apply = (view: MappingView) => {
    queryClient.setQueryData(keys.mapping(firm.id), view)
    queryClient.invalidateQueries({ queryKey: keys.cases(firm.id) })
  }

  const save = useMutation({
    mutationFn: (override?: Record<string, string>) =>
      api.saveMapping(firm.apiKey, entriesBody(override)),
    onSuccess: (view, override) => {
      apply(view)
      setChosen({})
      if (!override) {
        toast.success(gate ? "Mapping approved — you're ready to run" : "Mapping saved")
        onDone?.()
      } else toast.success("Mapped")
    },
    onError: (e) => toast.error(errorMessage(e, "Could not save the mapping")),
  })
  const suggest = useMutation({
    mutationFn: () => api.suggestMapping(firm.apiKey),
    onSuccess: (view) => {
      apply(view)
      if (view.suggestion_error) toast.warning(`Suggestions unavailable: ${view.suggestion_error}`)
      else toast.success("Fresh suggestions ready — apply the ones you like")
    },
    onError: (e) => toast.error(errorMessage(e, "Could not get suggestions")),
  })
  const addServices = useMutation({
    mutationFn: (codes: string[]) =>
      api.addEvalServices(
        firm.apiKey,
        codes.map((code) => {
          const row = data.unmapped_rows.find((r) => r.code === code)
          return { code, label: row?.name, unit: row?.quantity_hint ?? undefined }
        }),
      ),
    onSuccess: (view, codes) => {
      apply(view)
      toast.success(codes.length === 1 ? "Added as a new service" : `Added ${codes.length} new services`)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not add the services")),
  })
  const removeService = useMutation({
    mutationFn: (key: string) => api.removeEvalService(firm.apiKey, key),
    onSuccess: (view) => {
      apply(view)
      toast.success("Service removed")
    },
    onError: (e) => toast.error(errorMessage(e, "Could not remove the service")),
  })

  const busy = save.isPending || suggest.isPending || addServices.isPending || removeService.isPending
  const rows = feeTable.data?.rows ?? []
  const newRows = data.unmapped_rows.filter((row) => !Object.values(chosen).includes(row.code))
  const labelOf = (service: string) => data.entries.find((e) => e.service === service)?.label ?? service

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" onClick={() => suggest.mutate()} disabled={busy}>
          {suggest.isPending ? <Loader2 className="animate-spin" /> : <WandSparkles />}
          Re-suggest with AI
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() =>
            setChosen(
              Object.fromEntries(
                data.entries
                  .filter((e) => e.suggested_code !== null || data.status !== "approved")
                  .map((e) => [e.service, e.suggested_code ?? NOT_OFFERED]),
              ),
            )
          }
        >
          <Check /> Accept all suggestions
        </Button>
        {data.suggestion_error && (
          <span className="text-xs text-amber-600 dark:text-amber-400">
            Couldn't ask the model ({data.suggestion_error}) — set them by hand.
          </span>
        )}
      </div>

      {newRows.length > 0 && (
        <div className="grid gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-semibold">New in your fee table</p>
              <p className="text-xs text-muted-foreground">
                These rows match no service yet. Map them to an existing service, or add them as
                services of your own so cases can expect them.
              </p>
            </div>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => addServices.mutate(newRows.map((r) => r.code))}
            >
              {addServices.isPending && addServices.variables.length > 1 ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Plus />
              )}
              Add all as new services
            </Button>
          </div>
          <div className="grid gap-1.5">
            {newRows.map((row) => (
              <div
                key={row.code}
                className="flex flex-wrap items-center gap-2 rounded-md border bg-background px-3 py-2"
              >
                <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{row.code}</code>
                <span className="text-sm font-medium">{row.name}</span>
                {row.quantity_hint && (
                  <span className="text-xs text-muted-foreground">per {row.quantity_hint}</span>
                )}
                <div className="ml-auto flex flex-wrap gap-1.5">
                  {row.suggested_service && (
                    <Button
                      size="xs"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        // During first-time setup, stage it; afterwards, save straight away.
                        gate
                          ? setChosen({ ...chosen, [row.suggested_service!]: row.code })
                          : save.mutate({ [row.suggested_service!]: row.code })
                      }
                    >
                      <WandSparkles /> Map to {labelOf(row.suggested_service)}
                    </Button>
                  )}
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={busy}
                    onClick={() => addServices.mutate([row.code])}
                  >
                    <Plus /> Add as new service
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/40 hover:bg-muted/40">
              <TableHead className="pl-4">Service</TableHead>
              <TableHead>Your code</TableHead>
              <TableHead className="w-36">Suggested</TableHead>
              <TableHead className="w-10" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.entries.map((entry) => {
              const value = current(entry.service)
              const changed = chosen[entry.service] !== undefined && chosen[entry.service] !== base(entry.service)
              return (
                <TableRow key={entry.service} className={cn(changed && "bg-primary/5")}>
                  <TableCell className="pl-4">
                    <span className="flex items-center gap-1.5 font-medium">
                      {entry.label}
                      {entry.custom && (
                        <Badge
                          variant="outline"
                          className="border-teal-500/30 px-1.5 py-0 text-[10px] text-teal-700 dark:text-teal-300"
                        >
                          Yours
                        </Badge>
                      )}
                    </span>
                    <span className="block font-mono text-[11px] text-muted-foreground">
                      {entry.service}
                      {entry.unit ? ` · per ${entry.unit}` : ""}
                    </span>
                  </TableCell>
                  <TableCell>
                    <Select
                      value={value}
                      onValueChange={(code) => setChosen({ ...chosen, [entry.service]: code })}
                    >
                      <SelectTrigger className={cn("w-72", value === NOT_OFFERED && "text-muted-foreground")}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={NOT_OFFERED}>— not offered —</SelectItem>
                        {rows.map((row) => (
                          <SelectItem key={row.code} value={row.code}>
                            {row.code} — {row.name}
                          </SelectItem>
                        ))}
                        {value !== NOT_OFFERED && !rows.some((r) => r.code === value) && (
                          <SelectItem value={value}>{value}</SelectItem>
                        )}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell className="text-xs">
                    {entry.suggested_code ? (
                      entry.suggested_code === value ? (
                        <span className="text-muted-foreground">{entry.suggested_code}</span>
                      ) : (
                        <button
                          type="button"
                          className="rounded px-1 font-mono text-primary underline-offset-4 hover:underline"
                          onClick={() => setChosen({ ...chosen, [entry.service]: entry.suggested_code! })}
                        >
                          use {entry.suggested_code}
                        </button>
                      )
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell>
                    {entry.custom && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            disabled={busy}
                            onClick={() => removeService.mutate(entry.service)}
                          >
                            <Trash2 className="size-4 text-muted-foreground" />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Remove this service of yours</TooltipContent>
                      </Tooltip>
                    )}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-2">
        {dirty && <span className="mr-auto text-xs text-muted-foreground">Unsaved changes</span>}
        {onDone && (
          <Button variant="ghost" onClick={onDone}>
            {dirty ? "Discard" : "Close"}
          </Button>
        )}
        <Button onClick={() => save.mutate(undefined)} disabled={busy || (!gate && !dirty)}>
          {save.isPending && save.variables === undefined && <Loader2 className="animate-spin" />}
          {gate ? "Approve & start evaluating" : "Save mapping"}
        </Button>
      </div>
    </div>
  )
}

// ================================================================================ launchers

function LauncherCard({ kind }: { kind: EvalRunKind }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const page = usePageParams()
  const meta = KIND_META[kind]
  const Icon = meta.icon
  const cases = useCases()
  const runs = useRuns()
  const [tags, setTags] = useState<EvalTag[]>([])
  const [label, setLabel] = useState("")

  const ofKind = (runs.data ?? []).filter((r) => r.kind === kind)
  const active = ofKind.find((r) => r.status === "running")
  const last = ofKind.find((r) => r.status === "finished")
  const trend = ofKind
    .filter((r) => r.status === "finished")
    .slice(0, 12)
    .map(passRate)
    .filter((v): v is number => v !== null)
    .reverse()

  const counts = useMemo(() => {
    const c: Partial<Record<EvalTag, number>> = {}
    for (const x of cases.data ?? []) c[x.tag] = (c[x.tag] ?? 0) + 1
    return c
  }, [cases.data])
  const selected = (cases.data ?? []).filter((c) => tags.length === 0 || tags.includes(c.tag)).length

  const start = useMutation({
    mutationFn: () =>
      api.startEvalRun(firm.apiKey, {
        kind,
        tags: tags.length ? tags : null,
        label: label.trim() || null,
      }),
    onSuccess: (run) => {
      queryClient.setQueryData<RunSummary[]>(keys.runs(firm.id), (old) => [run, ...(old ?? [])])
      invalidateRunData(queryClient, firm.id)
      setLabel("")
      toast.success(`${meta.label} started`, { description: `${run.case_count} cases · ${run.model}` })
      page.openRun(run.id)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not start the run")),
  })

  return (
    <Card className="relative gap-4 overflow-hidden p-5">
      <div
        className={cn(
          "pointer-events-none absolute -top-20 -right-20 size-56 rounded-full bg-radial to-transparent blur-2xl",
          meta.glow,
        )}
      />
      <div className="relative flex items-start gap-3">
        <span className={cn("grid size-10 shrink-0 place-items-center rounded-xl", meta.accent)}>
          <Icon className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold tracking-tight">{meta.label}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">{meta.description}</p>
        </div>
      </div>

      <div className="relative flex items-end justify-between gap-3 rounded-lg border bg-muted/20 px-3 py-2">
        {active ? (
          <button type="button" className="grid flex-1 gap-1.5 text-left" onClick={() => page.openRun(active.id)}>
            <span className="flex items-center gap-2 text-xs font-medium">
              <LiveDot /> Running · {active.completed} of {active.case_count}
            </span>
            <RunBar run={active} />
          </button>
        ) : last ? (
          <button type="button" className="text-left" onClick={() => page.openRun(last.id)}>
            <span className="block text-xs text-muted-foreground">Last run · {relativeTime(last.created_at)}</span>
            <span className="text-2xl font-semibold tabular-nums">{formatMetric(passRate(last), "percent")}</span>
            <span className="ml-1.5 text-xs text-muted-foreground">
              pass · {last.passed}/{last.case_count}
            </span>
          </button>
        ) : (
          <span className="py-1.5 text-xs text-muted-foreground">No runs yet — start the first one.</span>
        )}
        {!active && <Sparkline values={trend} />}
      </div>

      <div className="relative flex flex-wrap items-center gap-2">
        <TagMultiSelect value={tags} onChange={setTags} counts={counts} />
        <Input
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="Run label (optional), e.g. prompt v3"
          className="h-8 min-w-40 flex-1"
          maxLength={200}
          onKeyDown={(e) => e.key === "Enter" && !start.isPending && selected > 0 && start.mutate()}
        />
        <Button
          size="sm"
          onClick={() => start.mutate()}
          disabled={start.isPending || selected === 0}
          className="min-w-28"
        >
          {start.isPending ? <Loader2 className="animate-spin" /> : <Play />}
          Run {cases.data ? selected : ""} case{selected === 1 ? "" : "s"}
        </Button>
      </div>
    </Card>
  )
}

// ===================================================================================== runs

function RunsTab() {
  const page = usePageParams()
  const runId = page.get("run")
  return runId ? <RunDetailView key={runId} id={runId} /> : <RunHistory />
}

function RunHistory() {
  const page = usePageParams()
  const runs = useRuns()
  const defs = useMetricDefs()
  const kind = (page.get("kind") as EvalRunKind | null) ?? null

  if (runs.isLoading) return <Skeleton className="h-64" />
  if (runs.isError) return <QueryError error={runs.error} onRetry={runs.refetch} />

  const all = runs.data ?? []
  const list = kind ? all.filter((r) => r.kind === kind) : all
  const headlineFor = (k: EvalRunKind) =>
    (defs.data ?? []).filter((d) => d.headline && d.applies_to.includes(k) && d.key !== "pass_rate").slice(0, 3)

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Segmented
          value={kind ?? ALL}
          onChange={(v) => page.set({ kind: v === ALL ? null : v })}
          options={[
            { value: ALL, label: <>All <CountChip n={all.length} /></> },
            ...KINDS.map((k) => ({
              value: k,
              label: (
                <>
                  {KIND_META[k].label} <CountChip n={all.filter((r) => r.kind === k).length} />
                </>
              ),
            })),
          ]}
        />
        <span className="text-xs text-muted-foreground">Stored permanently · click a run for every case result</span>
      </div>

      {list.length === 0 ? (
        <Card className="p-0">
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <History />
              </EmptyMedia>
              <EmptyTitle>No runs yet</EmptyTitle>
              <EmptyDescription>
                Start a Deterministic or LLM-as-a-Judge Evaluation above. Each run is saved with its
                model, versions, metrics and every case result.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </Card>
      ) : (
        <Card className="overflow-hidden p-0">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead className="pl-4">Run</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="w-44">Pass rate</TableHead>
                <TableHead>Headline metrics</TableHead>
                <TableHead>Model &amp; versions</TableHead>
                <TableHead className="pr-4 text-right">Started</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((run) => (
                <TableRow
                  key={run.id}
                  className="cursor-pointer animate-in fade-in"
                  onClick={() => page.openRun(run.id)}
                >
                  <TableCell className="pl-4">
                    <div className="flex flex-col gap-1">
                      <KindPill kind={run.kind} short />
                      <span className="max-w-56 truncate text-sm font-medium">
                        {run.label || <span className="text-muted-foreground">Run {shortId(run.id)}</span>}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell>
                    <StatusPill status={run.status} />
                  </TableCell>
                  <TableCell>
                    <div className="grid gap-1">
                      <span className="flex items-baseline gap-1.5">
                        <span className="text-lg font-semibold tabular-nums">
                          {formatMetric(passRate(run), "percent")}
                        </span>
                        <span className="text-xs text-muted-foreground tabular-nums">
                          {run.status === "running"
                            ? `${run.completed}/${run.case_count}`
                            : `${run.passed}/${run.case_count}`}
                        </span>
                      </span>
                      <RunBar run={run} />
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      {headlineFor(run.kind).map((d) => (
                        <span key={d.key} className="text-xs">
                          <span className="block text-muted-foreground">{d.label}</span>
                          <span className="font-semibold tabular-nums">{formatMetric(run.metrics[d.key], d.format)}</span>
                        </span>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell>
                    <span className="block max-w-52 truncate font-mono text-xs">{run.model}</span>
                    <span className="block text-[11px] text-muted-foreground">
                      prompt {run.prompt_version ?? "—"} · code {run.code_version ?? "—"}
                    </span>
                  </TableCell>
                  <TableCell className="pr-4 text-right">
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="text-sm">{relativeTime(run.created_at)}</span>
                      </TooltipTrigger>
                      <TooltipContent>{absoluteTime(run.created_at)}</TooltipContent>
                    </Tooltip>
                    <span className="block text-[11px] text-muted-foreground tabular-nums">
                      {run.status === "running" ? "in progress" : formatMs(run.duration_ms)}
                    </span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  )
}

function useRerunCase() {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const page = usePageParams()
  return useMutation({
    mutationFn: (args: { runId: string; position: number; name: string }) =>
      api.rerunEvalCase(firm.apiKey, args.runId, args.position),
    onSuccess: (run, args) => {
      queryClient.setQueryData<RunSummary[]>(keys.runs(firm.id), (old) => [run, ...(old ?? [])])
      invalidateRunData(queryClient, firm.id)
      toast.success(`Re-running ${args.name}`, { description: "As a new run — the original is kept." })
      page.openRun(run.id)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not re-run the case")),
  })
}

function useTriage() {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (args: { runId: string; position: number; change: TriageChange }) =>
      api.triageEvalCase(firm.apiKey, args.runId, args.position, args.change),
    onSuccess: (detail) => {
      queryClient.setQueryData(keys.run(firm.id, detail.id), detail)
      queryClient.invalidateQueries({ queryKey: keys.inboxAll(firm.id) })
      queryClient.invalidateQueries({ queryKey: keys.overview(firm.id) })
    },
    onError: (e) => toast.error(errorMessage(e, "Could not update the case")),
  })
}

function RunDetailView({ id }: { id: string }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const page = usePageParams()
  const runs = useRuns()
  const defs = useMetricDefs()
  const run = useQuery({
    queryKey: keys.run(firm.id, id),
    queryFn: () => api.getEvalRun(firm.apiKey, id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 1500 : false),
    ...LIVE,
  })

  // A run that just stopped: refresh the history, inbox and counters.
  const status = run.data?.status
  const wasRunning = useRef(false)
  useEffect(() => {
    if (status === "running") wasRunning.current = true
    else if (status && wasRunning.current) {
      wasRunning.current = false
      invalidateRunData(queryClient, firm.id)
      if (status === "finished") toast.success("Run finished")
    }
  }, [status, queryClient, firm.id])

  const resume = useMutation({
    mutationFn: () => api.resumeEvalRun(firm.apiKey, id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.run(firm.id, id) })
      invalidateRunData(queryClient, firm.id)
      toast.success("Resuming the remaining cases")
    },
    onError: (e) => toast.error(errorMessage(e, "Could not resume")),
  })
  const remove = useMutation({
    mutationFn: () => api.deleteEvalRun(firm.apiKey, id),
    onSuccess: () => {
      queryClient.setQueryData<RunSummary[]>(keys.runs(firm.id), (old) => old?.filter((r) => r.id !== id))
      queryClient.removeQueries({ queryKey: keys.run(firm.id, id) })
      invalidateRunData(queryClient, firm.id)
      toast.success("Run deleted")
      page.set({ run: null }, true)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not delete")),
  })
  const again = useMutation({
    mutationFn: (r: RunDetail) =>
      api.startEvalRun(firm.apiKey, {
        kind: r.kind,
        cases: [...r.results.map((x) => x.case.name), ...r.pending_cases],
        label: r.label,
      }),
    onSuccess: (r) => {
      queryClient.setQueryData<RunSummary[]>(keys.runs(firm.id), (old) => [r, ...(old ?? [])])
      invalidateRunData(queryClient, firm.id)
      toast.success("Started a new run with the same cases")
      page.openRun(r.id)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not start")),
  })

  const back = (
    <Button variant="ghost" size="sm" className="-ml-2 justify-self-start" onClick={() => page.set({ run: null }, true)}>
      <ArrowLeft /> All runs
    </Button>
  )

  if (run.isLoading)
    return (
      <div className="grid gap-4">
        {back}
        <Skeleton className="h-40" />
        <Skeleton className="h-28" />
        <Skeleton className="h-64" />
      </div>
    )
  if (run.isError)
    return (
      <div className="grid gap-4">
        {back}
        <QueryError error={run.error} onRetry={run.refetch} />
      </div>
    )

  const data = run.data!
  const meta = KIND_META[data.kind]
  const allRuns = runs.data ?? []
  const previous = allRuns.find(
    (r) => r.kind === data.kind && r.status === "finished" && r.id !== data.id && r.created_at < data.created_at,
  )
  const metricDefs = (defs.data ?? []).filter((d) => d.applies_to.includes(data.kind))
  const headline = metricDefs.filter((d) => d.headline)
  const others = metricDefs.filter((d) => !d.headline)
  const knownKeys = new Set(metricDefs.map((d) => d.key))
  const undocumented = Object.keys(data.metrics).filter((k) => !knownKeys.has(k))

  return (
    <div className="grid gap-4">
      {back}

      <Card className="relative gap-4 overflow-hidden p-5">
        <div
          className={cn(
            "pointer-events-none absolute -top-24 -left-24 size-64 rounded-full bg-radial to-transparent blur-2xl",
            meta.glow,
          )}
        />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div className="grid gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <KindPill kind={data.kind} />
              <StatusPill status={data.status} />
            </div>
            <h2 className="text-xl font-semibold tracking-tight">
              {data.label || `Run ${shortId(data.id)}`}
            </h2>
            <p className="text-xs text-muted-foreground">
              Started {absoluteTime(data.created_at)}
              {data.finished_at && ` · took ${formatMs(data.duration_ms)}`}
              <span className="ml-1 font-mono">· {data.id}</span>
            </p>
          </div>
          <div className="text-right">
            <p className="text-4xl font-semibold tracking-tight tabular-nums">
              {formatMetric(passRate(data), "percent")}
            </p>
            <p className="text-xs text-muted-foreground tabular-nums">
              {data.passed} passed · {data.failed} failed · {data.errored} errored
            </p>
          </div>
        </div>

        <div className="relative grid gap-1.5">
          <RunBar run={data} className="h-2.5" />
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span className="flex items-center gap-1.5">
              {data.status === "running" && <LiveDot />}
              {data.completed} of {data.case_count} cases done
              {data.status === "running" && data.pending_cases.length > 0 && (
                <span className="truncate"> · next: {data.pending_cases.slice(0, 4).join(", ")}
                  {data.pending_cases.length > 4 && "…"}
                </span>
              )}
            </span>
            <div className="flex flex-wrap gap-1.5">
              {(data.status === "interrupted" || data.status === "failed") && data.pending_cases.length > 0 && (
                <Button size="sm" onClick={() => resume.mutate()} disabled={resume.isPending}>
                  {resume.isPending ? <Loader2 className="animate-spin" /> : <Play />}
                  Resume ({data.pending_cases.length} left)
                </Button>
              )}
              {data.status !== "running" && (
                <Button size="sm" variant="outline" onClick={() => again.mutate(data)} disabled={again.isPending}>
                  {again.isPending ? <Loader2 className="animate-spin" /> : <RotateCw />} Run again
                </Button>
              )}
              {data.status !== "running" && (
                <AlertDialog>
                  <AlertDialogTrigger asChild>
                    <Button size="sm" variant="ghost" className="text-muted-foreground hover:text-destructive">
                      <Trash2 /> Delete
                    </Button>
                  </AlertDialogTrigger>
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle>Delete this run?</AlertDialogTitle>
                      <AlertDialogDescription>
                        Its {data.results.length} case results, metrics and inbox items go with it.
                        This can't be undone.
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel>Keep it</AlertDialogCancel>
                      <AlertDialogAction variant="destructive" onClick={() => remove.mutate()}>
                        Delete run
                      </AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              )}
            </div>
          </div>
        </div>
      </Card>

      {data.error && (
        <Card className="gap-1 border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          <p className="font-medium">
            {data.status === "interrupted" ? "The run was interrupted." : "The run stopped with an error."}
          </p>
          <p className="font-mono text-xs break-all">{data.error}</p>
        </Card>
      )}

      <MetadataGrid run={data} />

      {headline.length > 0 && (
        <div className="grid gap-2">
          <div className="flex items-baseline justify-between gap-2">
            <p className="text-sm font-semibold">Headline metrics</p>
            <p className="text-xs text-muted-foreground">
              {previous ? (
                <>
                  Δ vs{" "}
                  <button
                    type="button"
                    className="underline underline-offset-2 hover:text-foreground"
                    onClick={() => page.openRun(previous.id)}
                  >
                    {previous.label || `run ${shortId(previous.id)}`}
                  </button>{" "}
                  ({relativeTime(previous.created_at)})
                </>
              ) : (
                "No earlier finished run of this kind to compare with"
              )}
            </p>
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {headline.map((d) => (
              <MetricTile key={d.key} def={d} value={data.metrics[d.key]} previous={previous?.metrics[d.key]} big />
            ))}
          </div>
        </div>
      )}

      {(others.length > 0 || undocumented.length > 0) && (
        <details className="group rounded-xl border bg-card" open>
          <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-semibold">
            <ChevronRight className="size-4 transition-transform group-open:rotate-90" />
            All metrics
          </summary>
          <div className="grid grid-cols-2 gap-2 border-t p-4 sm:grid-cols-3 lg:grid-cols-5">
            {others.map((d) => (
              <MetricTile key={d.key} def={d} value={data.metrics[d.key]} previous={previous?.metrics[d.key]} />
            ))}
            {undocumented.map((k) => (
              <div key={k} className="rounded-lg border bg-muted/20 px-3 py-2">
                <p className="truncate font-mono text-[11px] text-muted-foreground">{k}</p>
                <p className="font-semibold tabular-nums">{data.metrics[k] ?? "—"}</p>
              </div>
            ))}
          </div>
        </details>
      )}

      <TagBreakdown results={data.results} />

      <ResultsList run={data} />
    </div>
  )
}

function MetadataGrid({ run }: { run: RunDetail }) {
  const items: [string, ReactNode][] = [
    ["Evaluation", KIND_META[run.kind].label],
    ["Model", <span key="m" className="font-mono">{run.model}</span>],
    ["Prompt version", run.prompt_version ?? "—"],
    ["Judge version", run.kind === "llm_judge" ? (run.judge_version ?? "—") : "n/a"],
    ["Code version", <span key="c" className="font-mono">{run.code_version ?? "—"}</span>],
    ["Fee table", run.fee_table_version !== null ? `v${run.fee_table_version}` : "—"],
    [
      "Mapping fingerprint",
      <span key="f" className="font-mono" title={run.mapping_fingerprint ?? ""}>
        {run.mapping_fingerprint ? run.mapping_fingerprint.slice(0, 12) : "—"}
      </span>,
    ],
    ["Duration", run.status === "running" ? "in progress" : formatMs(run.duration_ms)],
    ["Cases", `${run.case_count}`],
    ["Finished", absoluteTime(run.finished_at)],
  ]
  return (
    <Card className="grid grid-cols-2 gap-x-6 gap-y-3 p-4 sm:grid-cols-3 lg:grid-cols-5">
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <p className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{label}</p>
          <p className="truncate text-sm">{value}</p>
        </div>
      ))}
    </Card>
  )
}

function MetricTile({
  def,
  value,
  previous,
  big,
}: {
  def: MetricDefinition
  value: number | null | undefined
  previous?: number | null
  big?: boolean
}) {
  const delta =
    value !== null && value !== undefined && previous !== null && previous !== undefined
      ? value - previous
      : null
  const good = delta === null || delta === 0 || def.better === "neutral" ? null : (delta > 0) === (def.better === "higher")
  return (
        <div
          className={cn(
            "rounded-lg border bg-muted/20 transition-colors hover:bg-muted/40",
            big ? "px-4 py-3" : "px-3 py-2",
          )}
        >
          <p className="truncate text-xs text-muted-foreground">{def.label}</p>
          <div className="flex items-baseline justify-between gap-2">
            <p className={cn("font-semibold tracking-tight tabular-nums", big ? "text-2xl" : "text-base")}>
              {formatMetric(value, def.format)}
            </p>
            {delta !== null && (
              <span
                className={cn(
                  "flex items-center gap-0.5 text-[11px] font-medium tabular-nums",
                  good === true && "text-emerald-600 dark:text-emerald-400",
                  good === false && "text-destructive",
                  good === null && "text-muted-foreground",
                )}
              >
                {delta > 0 ? (
                  <ArrowUpRight className="size-3" />
                ) : delta < 0 ? (
                  <ArrowDownRight className="size-3" />
                ) : (
                  <Minus className="size-3" />
                )}
                {formatDelta(delta, def.format)}
              </span>
            )}
          </div>
        </div>
  )
}

function TagBreakdown({ results }: { results: RunResult[] }) {
  const rows = TAGS.map((tag) => {
    const of = results.filter((r) => r.case.tag === tag)
    return {
      tag,
      total: of.length,
      pass: of.filter((r) => r.outcome === "pass").length,
      fail: of.filter((r) => r.outcome === "fail").length,
      error: of.filter((r) => r.outcome === "error").length,
    }
  }).filter((r) => r.total > 0)
  if (rows.length === 0) return null
  return (
    <Card className="gap-3 p-4">
      <p className="text-sm font-semibold">Pass rate by tag</p>
      <div className="grid gap-2.5">
        {rows.map((r) => (
          <div key={r.tag} className="grid grid-cols-[7rem_1fr_5rem] items-center gap-3">
            <TagBadge tag={r.tag} className="justify-self-start" />
            <div className="flex h-2 overflow-hidden rounded-full bg-muted">
              <div className="bg-emerald-500 transition-all duration-500" style={{ width: `${(r.pass / r.total) * 100}%` }} />
              <div className="bg-destructive transition-all duration-500" style={{ width: `${(r.fail / r.total) * 100}%` }} />
              <div className="bg-amber-500 transition-all duration-500" style={{ width: `${(r.error / r.total) * 100}%` }} />
            </div>
            <span className="text-right text-sm tabular-nums">
              <span className="font-semibold">{Math.round((r.pass / r.total) * 100)}%</span>{" "}
              <span className="text-xs text-muted-foreground">
                {r.pass}/{r.total}
              </span>
            </span>
          </div>
        ))}
      </div>
    </Card>
  )
}

type Show = "all" | "failed" | "passed"
function ResultsList({ run }: { run: RunDetail }) {
  const page = usePageParams()
  const show = (page.get("show") as Show | null) ?? "all"
  const rtag = page.get("rtag")
  const failed = run.results.filter((r) => r.outcome !== "pass")
  const passed = run.results.filter((r) => r.outcome === "pass")
  const base = show === "failed" ? failed : show === "passed" ? passed : run.results
  const list = rtag ? base.filter((r) => r.case.tag === rtag) : base

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold">Case results</p>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented<Show>
            value={show}
            onChange={(v) => page.set({ show: v === "all" ? null : v })}
            options={[
              { value: "all", label: <>All <CountChip n={run.results.length} /></> },
              { value: "failed", label: <>Failed <CountChip n={failed.length} tone="destructive" /></> },
              { value: "passed", label: <>Passed <CountChip n={passed.length} /></> },
            ]}
          />
          <Select value={rtag ?? ALL} onValueChange={(v) => page.set({ rtag: v === ALL ? null : v })}>
            <SelectTrigger className="h-9 w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All tags</SelectItem>
              {TAGS.map((t) => (
                <SelectItem key={t} value={t}>
                  {tagMeta(t).label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {list.length === 0 ? (
        <Card className="p-6 text-center text-sm text-muted-foreground">
          {run.status === "running" && run.results.length === 0
            ? "The first results will appear here in a moment…"
            : "No case results match this filter."}
        </Card>
      ) : (
        list.map((r) => (
          <ResultCard key={`${run.id}-${r.position}`} runId={run.id} kind={run.kind} result={r} />
        ))
      )}

      {run.status === "running" && run.pending_cases.length > 0 && (
        <div className="grid gap-2">
          {run.pending_cases.slice(0, 3).map((name) => (
            <div key={name} className="flex animate-pulse items-center gap-3 rounded-xl border border-dashed px-4 py-3 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> {name}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function ResultCard({
  runId,
  kind,
  result,
  inbox,
}: {
  runId: string
  kind: EvalRunKind
  result: RunResult
  inbox?: InboxItem
}) {
  const page = usePageParams()
  const c = result.case
  const [open, setOpen] = useState(!inbox && result.outcome !== "pass")
  const [noteOpen, setNoteOpen] = useState(false)
  const [note, setNote] = useState(result.note ?? "")
  const triage = useTriage()
  const rerun = useRerunCase()
  const busy = triage.isPending && triage.variables?.position === result.position && triage.variables.runId === runId
  const change = (ch: TriageChange) => triage.mutate({ runId, position: result.position, change: ch })

  return (
    <Card
      className={cn(
        "animate-in gap-0 overflow-hidden p-0 fade-in slide-in-from-bottom-1",
        result.outcome === "fail" && "border-destructive/30",
        result.outcome === "error" && "border-amber-500/30",
      )}
    >
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="flex min-w-0 flex-1 flex-wrap items-center gap-2 text-left"
        >
          <ChevronRight className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
          <span className="font-medium">{c.name}</span>
          <OutcomePill outcome={result.outcome} />
          <TagBadge tag={c.tag} />
          <SourceBadge source={c.source} />
          {c.case_version > 0 && (
            <Badge variant="outline" className="font-normal text-muted-foreground">
              v{c.case_version}
            </Badge>
          )}
          {result.classification && (
            <Badge variant="secondary" className="font-normal">
              {CLASSIFICATION_LABEL[result.classification]}
            </Badge>
          )}
          {result.inbox_status === "resolved" && (
            <Badge variant="outline" className="gap-1 border-emerald-500/30 font-normal text-emerald-700 dark:text-emerald-300">
              <Check /> Resolved
            </Badge>
          )}
          {result.inbox_status === "open" && !inbox && (
            <Badge variant="outline" className="gap-1 border-destructive/30 font-normal text-destructive">
              <Inbox /> In inbox
            </Badge>
          )}
          {result.note && <StickyNote className="size-3.5 text-muted-foreground" />}
        </button>
        {inbox ? (
          <div className="flex flex-wrap items-center gap-1.5">
            {result.inbox_status === "open" ? (
              <Button size="xs" variant="outline" disabled={busy} onClick={() => change({ inbox_status: "resolved" })}>
                <Check /> Resolve
              </Button>
            ) : (
              <Button size="xs" variant="outline" disabled={busy} onClick={() => change({ inbox_status: "open" })}>
                <Undo2 /> Reopen
              </Button>
            )}
            <Button
              size="xs"
              variant="outline"
              disabled={busy}
              onClick={() =>
                change(
                  result.classification === "accepted"
                    ? { classification: null }
                    : { classification: "accepted", inbox_status: "resolved" },
                )
              }
            >
              {result.classification === "accepted" ? "Un-accept" : "Accept"}
            </Button>
            <Button size="xs" variant="ghost" onClick={() => page.openRun(runId)}>
              Open run <ArrowUpRight />
            </Button>
          </div>
        ) : (
          <span className="text-xs text-muted-foreground tabular-nums">{formatMs(c.duration_ms)}</span>
        )}
      </div>

      {inbox && (
        <div className="-mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 px-4 pb-3 pl-10 text-xs text-muted-foreground">
          <KindPill kind={inbox.run_kind} short />
          <span>{inbox.run_label || `run ${shortId(inbox.run_id)}`}</span>
          <span>·</span>
          <span className="font-mono">{inbox.run_model}</span>
          <span>·</span>
          <span>{relativeTime(inbox.run_created_at)}</span>
          {!open && c.misses.length > 0 && (
            <span className="w-full truncate text-destructive">
              {c.misses
                .slice(0, 2)
                .map((m) => `${MISS_LABEL[m.kind] ?? m.kind}: ${m.description}`)
                .join(" · ")}
              {c.misses.length > 2 && ` · +${c.misses.length - 2} more`}
            </span>
          )}
        </div>
      )}

      {open && (
        <div className="grid animate-in gap-3 border-t px-4 py-4 fade-in">
          {c.error && (
            <p className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-2 font-mono text-xs break-all text-amber-700 dark:text-amber-300">
              {c.error}
            </p>
          )}

          {c.misses.length > 0 && (
            <ul className="grid gap-1 rounded-lg border border-destructive/30 bg-destructive/5 p-2.5 text-xs">
              {c.misses.map((m, i) => (
                <li key={i} className="flex gap-2">
                  <span className="shrink-0 rounded bg-destructive/10 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-destructive uppercase">
                    {MISS_LABEL[m.kind] ?? m.kind}
                  </span>
                  <span className="text-destructive">{m.description}</span>
                </li>
              ))}
            </ul>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            <Panel title="Expected" total={c.expected_total} lines={c.expected_lines} />
            <Panel
              title="What the model did"
              total={c.actual_total}
              lines={c.actual_lines}
              verdicts={kind === "llm_judge" ? c.judge_verdicts : undefined}
              showEvidence
            />
          </div>

          <div className="flex flex-wrap gap-1.5 text-[11px]">
            <Check2 ok={c.quantities_match} label="Quantities" />
            <Check2 ok={c.total_matches} label="Total" />
            <Check2 ok={c.reviews_all_raised} label="Reviews raised" />
            <Check2 ok={!c.forbidden_hit} label="No forbidden lines" />
            {c.precision !== null && <Stat label="Precision" value={formatMetric(c.precision, "percent")} />}
            {c.recall !== null && <Stat label="Recall" value={formatMetric(c.recall, "percent")} />}
          </div>

          {c.review_outcomes.length > 0 && (
            <div className="grid gap-1 rounded-lg border p-2.5 text-xs">
              <p className="font-medium text-muted-foreground">Expected review items</p>
              {c.review_outcomes.map((o, i) => (
                <div key={i}>
                  {o.raised ? (
                    <Check className="mr-1 inline size-3 text-emerald-500" />
                  ) : (
                    <XCircle className="mr-1 inline size-3 text-destructive" />
                  )}
                  <span className={cn("font-medium", !o.raised && "text-destructive")}>{o.about}</span>
                  <span className="text-muted-foreground"> — {o.why}</span>
                </div>
              ))}
            </div>
          )}

          {c.raised_reviews.length > 0 && (
            <div className="grid gap-1 rounded-lg border p-2.5 text-xs">
              <p className="font-medium text-muted-foreground">Raised by the model</p>
              {c.raised_reviews.map((r, i) => {
                const verdict = c.judge_review_verdicts.find((v) => v.reason === r.reason && v.evidence === r.evidence)
                return (
                  <div key={i}>
                    <span className="font-medium">{r.reason}</span>
                    <span className="text-muted-foreground"> — "{r.evidence}"</span>
                    {verdict && <JudgeBadge supported={verdict.supported} failed={verdict.judge_failed} />}
                    {verdict && !verdict.supported && (
                      <p className="text-amber-600 dark:text-amber-400">Judge: {verdict.judge_reason}</p>
                    )}
                  </div>
                )
              })}
            </div>
          )}

          <details className="rounded-lg border">
            <summary className="cursor-pointer p-2.5 text-xs font-medium">Transcript</summary>
            <pre className="max-h-64 overflow-auto border-t bg-muted/30 p-3 text-xs whitespace-pre-wrap">
              {c.transcript}
            </pre>
          </details>

          {result.note && !noteOpen && (
            <p className="flex gap-1.5 rounded-lg bg-muted/40 p-2.5 text-xs">
              <StickyNote className="mt-0.5 size-3 shrink-0" /> {result.note}
            </p>
          )}
          {noteOpen && (
            <div className="grid gap-2">
              <Textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="What's wrong, and what will fix it?"
                className="min-h-16 text-sm"
                maxLength={2000}
                autoFocus
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => setNoteOpen(false)}>
                  Cancel
                </Button>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() =>
                    triage.mutate(
                      { runId, position: result.position, change: { note } },
                      { onSuccess: () => setNoteOpen(false) },
                    )
                  }
                >
                  Save note
                </Button>
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 border-t pt-3">
            <Button
              size="sm"
              variant="outline"
              onClick={() => rerun.mutate({ runId, position: result.position, name: c.name })}
              disabled={rerun.isPending}
            >
              {rerun.isPending ? <Loader2 className="animate-spin" /> : <RotateCw />} Re-run case
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() =>
                change(
                  result.classification === "accepted"
                    ? { classification: null }
                    : { classification: "accepted", ...(result.inbox_status === "open" ? { inbox_status: "resolved" as const } : {}) },
                )
              }
            >
              <Check /> {result.classification === "accepted" ? "Accepted" : "Accept behaviour"}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" disabled={busy}>
                  Classify <ChevronDown className="opacity-50" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem onClick={() => change({ classification: "needs_case_fix" })}>
                  Needs case fix
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => change({ classification: "needs_code_fix" })}>
                  Needs code/prompt fix
                </DropdownMenuItem>
                {result.classification && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onClick={() => change({ classification: null })}>Clear</DropdownMenuItem>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
            {result.inbox_status === "open" && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => change({ inbox_status: "resolved" })}>
                <CheckCircle2 /> Resolve
              </Button>
            )}
            {result.inbox_status === "resolved" && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => change({ inbox_status: "open" })}>
                <Undo2 /> Reopen
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setNote(result.note ?? "")
                setNoteOpen(true)
              }}
            >
              <StickyNote /> {result.note ? "Edit note" : "Note"}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto"
              onClick={() => page.set({ tab: "cases", run: null, edit: c.name }, true)}
            >
              <Pencil /> Edit case
            </Button>
          </div>
        </div>
      )}
    </Card>
  )
}

function Check2({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5",
        ok
          ? "border-emerald-500/30 text-emerald-700 dark:text-emerald-300"
          : "border-destructive/30 text-destructive",
      )}
    >
      {ok ? <Check className="size-3" /> : <XCircle className="size-3" />} {label}
    </span>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-muted-foreground">
      {label} <span className="font-semibold text-foreground tabular-nums">{value}</span>
    </span>
  )
}

function Panel({
  title,
  total,
  lines,
  verdicts,
  showEvidence,
}: {
  title: string
  total: number
  lines: CaseResult["expected_lines"]
  verdicts?: CaseResult["judge_verdicts"]
  showEvidence?: boolean
}) {
  return (
    <div className="grid content-start gap-2 rounded-lg border p-3">
      <p className="text-sm font-medium">{title}</p>
      {lines.length === 0 ? (
        <p className="text-sm text-muted-foreground">No lines.</p>
      ) : (
        lines.map((line, i) => {
          const verdict = verdicts?.find((v) => v.code === line.code)
          return (
            <div key={i} className="rounded-md bg-muted/40 px-2.5 py-1.5 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span>
                  <code className="rounded bg-background px-1 py-0.5 text-xs">{line.code}</code>{" "}
                  <span className="text-muted-foreground">×{line.quantity}</span>
                  {line.service && line.service !== line.code && (
                    <span className="ml-1 text-xs text-muted-foreground">({line.service})</span>
                  )}
                  {verdict && <JudgeBadge supported={verdict.supported} failed={verdict.judge_failed} />}
                </span>
                {line.line_total !== null && <span className="tabular-nums">{formatCents(line.line_total)}</span>}
              </div>
              {showEvidence && line.evidence && (
                <p className="mt-1 flex gap-1 text-xs text-muted-foreground italic">
                  <Quote className="mt-0.5 size-3 shrink-0" /> {line.evidence}
                </p>
              )}
              {verdict && !verdict.supported && (
                <p className="mt-1 text-xs text-amber-600 dark:text-amber-400">Judge: {verdict.judge_reason}</p>
              )}
            </div>
          )
        })
      )}
      <div className="flex justify-between border-t pt-2 text-sm">
        <span className="text-muted-foreground">Total</span>
        <span className="font-semibold tabular-nums">{formatCents(total)}</span>
      </div>
    </div>
  )
}

function JudgeBadge({ supported, failed }: { supported: boolean; failed?: boolean }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "ml-1 gap-1 px-1.5 py-0 text-[10px] font-normal",
        failed
          ? "text-muted-foreground"
          : supported
            ? "border-emerald-500/40 text-emerald-600 dark:text-emerald-400"
            : "border-amber-500/40 text-amber-600 dark:text-amber-400",
      )}
    >
      <Gavel className="size-2.5" /> {failed ? "judge failed" : supported ? "grounded" : "disputed"}
    </Badge>
  )
}

// ==================================================================================== inbox

type InboxFilter = "open" | "resolved" | "all"
function InboxTab() {
  const firm = useActiveFirm()
  const page = usePageParams()
  const status = (page.get("inbox") as InboxFilter | null) ?? "open"
  const inbox = useQuery({
    queryKey: keys.inbox(firm.id, status),
    queryFn: () => api.getEvalInbox(firm.apiKey, status),
    ...LIVE,
  })

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Every failed or errored case result lands here automatically, from every run. Resolve it
          once the case, code or prompt is fixed — or accept the behaviour.
        </p>
        <Segmented<InboxFilter>
          value={status}
          onChange={(v) => page.set({ inbox: v === "open" ? null : v })}
          options={[
            { value: "open", label: "Open" },
            { value: "resolved", label: "Resolved" },
            { value: "all", label: "All" },
          ]}
        />
      </div>

      {inbox.isLoading ? (
        <div className="grid gap-2">
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
        </div>
      ) : inbox.isError ? (
        <QueryError error={inbox.error} onRetry={inbox.refetch} />
      ) : inbox.data!.length === 0 ? (
        <Card className="p-0">
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                {status === "open" ? <PartyPopper /> : <Inbox />}
              </EmptyMedia>
              <EmptyTitle>{status === "open" ? "Inbox zero" : "Nothing here"}</EmptyTitle>
              <EmptyDescription>
                {status === "open"
                  ? "No open failed cases. New failures from any run will show up here."
                  : "No failed cases match this filter."}
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </Card>
      ) : (
        inbox.data!.map((item) => (
          <ResultCard
            key={`${item.run_id}-${item.result.position}`}
            runId={item.run_id}
            kind={item.run_kind}
            result={item.result}
            inbox={item}
          />
        ))
      )}
    </div>
  )
}

// ==================================================================================== cases

function CasesTab() {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const page = usePageParams()
  const cases = useCases()
  const [creating, setCreating] = useState(false)
  const [generating, setGenerating] = useState(false)
  const ctag = page.get("ctag") as EvalTag | null
  const editName = page.get("edit")
  const editing = editName ? (cases.data?.find((c) => c.name === editName) ?? null) : null

  const revert = useMutation({
    mutationFn: (c: ResolvedCase) => api.revertEvalCase(firm.apiKey, c.name),
    onSuccess: (_, c) => {
      queryClient.invalidateQueries({ queryKey: keys.cases(firm.id) })
      toast.success(c.source === "golden" ? "Back to the shared case" : `Deleted ${c.name}`)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not do that")),
  })
  const runOne = useMutation({
    mutationFn: (args: { kind: EvalRunKind; name: string }) =>
      api.startEvalRun(firm.apiKey, { kind: args.kind, cases: [args.name] }),
    onSuccess: (run) => {
      queryClient.setQueryData<RunSummary[]>(keys.runs(firm.id), (old) => [run, ...(old ?? [])])
      invalidateRunData(queryClient, firm.id)
      page.openRun(run.id)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not start")),
  })

  if (cases.isLoading) return <Skeleton className="h-64" />
  if (cases.isError) return <QueryError error={cases.error} onRetry={cases.refetch} />

  const all = cases.data ?? []
  const list = ctag ? all.filter((c) => c.tag === ctag) : all

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          <TagFilterChip active={!ctag} onClick={() => page.set({ ctag: null })} label="All" count={all.length} />
          {TAGS.map((t) => (
            <TagFilterChip
              key={t}
              active={ctag === t}
              onClick={() => page.set({ ctag: ctag === t ? null : t })}
              label={tagMeta(t).label}
              dot={tagMeta(t).dot}
              count={all.filter((c) => c.tag === t).length}
            />
          ))}
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => setGenerating(true)} className="group">
            <Sparkles className="text-fuchsia-500 transition-transform group-hover:rotate-12" /> Generate with AI
          </Button>
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus /> New case
          </Button>
        </div>
      </div>

      <Card className="overflow-hidden p-0">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/40 hover:bg-muted/40">
              <TableHead className="pl-4">Case</TableHead>
              <TableHead>Expected (your codes)</TableHead>
              <TableHead>Expected reviews</TableHead>
              <TableHead className="text-right">Total</TableHead>
              <TableHead className="w-36" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {list.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-sm text-muted-foreground">
                  No cases with this tag yet — generate some with AI.
                </TableCell>
              </TableRow>
            )}
            {list.map((c) => (
              <TableRow key={c.name} className="animate-in fade-in">
                <TableCell className="max-w-96 pl-4 whitespace-normal">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-medium">{c.name}</span>
                    <TagBadge tag={c.tag} />
                    <SourceBadge source={c.source} />
                    {c.version > 0 && (
                      <Badge variant="outline" className="font-normal text-muted-foreground">
                        v{c.version}
                      </Badge>
                    )}
                  </div>
                  <span className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
                    {c.description || (c.transcript.split("\n").find((l) => l.trim()) ?? c.transcript)}
                  </span>
                </TableCell>
                <TableCell>
                  <div className="flex max-w-64 flex-wrap gap-1">
                    {c.expected_lines.length === 0 ? (
                      <span className="text-xs text-muted-foreground">(no lines)</span>
                    ) : (
                      c.expected_lines.map((l, i) => (
                        <code key={i} className="rounded bg-muted px-1.5 py-0.5 text-[11px]">
                          {l.code}×{l.quantity}
                        </code>
                      ))
                    )}
                  </div>
                </TableCell>
                <TableCell className="max-w-56 text-xs whitespace-normal text-muted-foreground">
                  {c.expected_reviews.join(", ") || "—"}
                </TableCell>
                <TableCell className="text-right tabular-nums">{formatCents(c.expected_total)}</TableCell>
                <TableCell className="pr-3">
                  <div className="flex justify-end gap-0.5">
                    <DropdownMenu>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon-sm" disabled={runOne.isPending}>
                              <Play className="size-4 text-muted-foreground" />
                            </Button>
                          </DropdownMenuTrigger>
                        </TooltipTrigger>
                        <TooltipContent>Run just this case</TooltipContent>
                      </Tooltip>
                      <DropdownMenuContent align="end">
                        {KINDS.map((k) => (
                          <DropdownMenuItem key={k} onClick={() => runOne.mutate({ kind: k, name: c.name })}>
                            {KIND_META[k].label}
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                    <IconAction label="Edit" onClick={() => page.set({ edit: c.name })}>
                      <Pencil className="size-4 text-muted-foreground" />
                    </IconAction>
                    {c.source === "golden" && c.version > 0 && (
                      <IconAction label="Revert to the shared case" onClick={() => revert.mutate(c)}>
                        <Undo2 className="size-4 text-muted-foreground" />
                      </IconAction>
                    )}
                    {c.source !== "golden" && (
                      <AlertDialog>
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <AlertDialogTrigger asChild>
                              <Button variant="ghost" size="icon-sm">
                                <Trash2 className="size-4 text-muted-foreground" />
                              </Button>
                            </AlertDialogTrigger>
                          </TooltipTrigger>
                          <TooltipContent>Delete</TooltipContent>
                        </Tooltip>
                        <AlertDialogContent>
                          <AlertDialogHeader>
                            <AlertDialogTitle>Delete {c.name}?</AlertDialogTitle>
                            <AlertDialogDescription>
                              Future runs won't include it. Results from past runs are kept.
                            </AlertDialogDescription>
                          </AlertDialogHeader>
                          <AlertDialogFooter>
                            <AlertDialogCancel>Keep it</AlertDialogCancel>
                            <AlertDialogAction variant="destructive" onClick={() => revert.mutate(c)}>
                              Delete case
                            </AlertDialogAction>
                          </AlertDialogFooter>
                        </AlertDialogContent>
                      </AlertDialog>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

      <CaseDialog
        open={creating || editing !== null}
        existing={editing}
        onClose={() => {
          setCreating(false)
          if (editName) page.set({ edit: null })
        }}
      />
      <GenerateDialog open={generating} onClose={() => setGenerating(false)} />
    </div>
  )
}

function TagFilterChip({
  active,
  onClick,
  label,
  count,
  dot,
}: {
  active: boolean
  onClick: () => void
  label: string
  count: number
  dot?: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
        active ? "border-foreground/20 bg-foreground text-background" : "bg-card hover:bg-muted",
      )}
    >
      {dot && <span className={cn("size-2 rounded-full", dot)} />}
      {label}
      <span className={cn("tabular-nums", active ? "opacity-70" : "text-muted-foreground")}>{count}</span>
    </button>
  )
}

function IconAction({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" onClick={onClick}>
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

function CaseDialog({
  open,
  existing,
  onClose,
}: {
  open: boolean
  existing: ResolvedCase | null
  onClose: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto sm:max-w-2xl">
        {open && <CaseForm key={existing?.name ?? "__new__"} existing={existing} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

const NAME_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/

function CaseForm({ existing, onClose }: { existing: ResolvedCase | null; onClose: () => void }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const mapping = useMapping()
  const services = mapping.data?.entries ?? []
  const def = existing?.definition
  const [name, setName] = useState("")
  const [tag, setTag] = useState<EvalTag>(existing?.tag ?? "edge_case")
  const [description, setDescription] = useState(existing?.description ?? "")
  const [transcript, setTranscript] = useState(existing?.transcript ?? "")
  const [lines, setLines] = useState<{ service: string; quantity: number }[]>(
    def?.expected_line_items.map((l) => ({ ...l })) ?? [],
  )
  const [reviews, setReviews] = useState<string[]>(def?.expected_review_items.map((r) => r.about) ?? [])
  const [forbidden, setForbidden] = useState((def?.forbidden_services ?? []).join(", "))
  const [maxLines, setMaxLines] = useState(def?.max_line_items != null ? String(def.max_line_items) : "")
  const transcriptEditable = !existing || existing.source !== "golden"
  const nameError = !existing && name && !NAME_PATTERN.test(name) ? "Lowercase letters, digits, - and _ only" : null

  const save = useMutation({
    mutationFn: () => {
      const definition: CaseDefinition = {
        expected_line_items: lines.filter((l) => l.service),
        expected_review_items: reviews.map((r) => r.trim()).filter(Boolean).map((about) => ({ about })),
        forbidden_services: forbidden.split(",").map((s) => s.trim()).filter(Boolean),
        max_line_items: maxLines.trim() ? Number(maxLines) : null,
      }
      if (existing) {
        return api.putEvalCase(firm.apiKey, {
          name: existing.name,
          definition,
          tag,
          description: description.trim() || null,
          ...(transcriptEditable && transcript !== existing.transcript ? { transcript } : {}),
        })
      }
      return api.createEvalCase(firm.apiKey, {
        name,
        tag,
        description: description.trim() || null,
        transcript,
        definition,
      })
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: keys.cases(firm.id) })
      toast.success(existing ? `Saved ${saved.name} v${saved.version}` : `Created ${saved.name}`)
      onClose()
    },
    onError: (e) => toast.error(errorMessage(e, "Could not save")),
  })

  const canSave = existing ? true : NAME_PATTERN.test(name) && transcript.trim().length > 0

  return (
    <>
      <DialogHeader>
        <DialogTitle>{existing ? `Edit ${existing.name}` : "New case"}</DialogTitle>
        <DialogDescription>
          {existing
            ? "Saves a new version for your firm only. Expectations are in services, so they survive a fee table change."
            : "A case of your own: a transcript and what a correct proposal for it looks like."}
        </DialogDescription>
      </DialogHeader>

      <div className="grid gap-3 sm:grid-cols-[1fr_11rem]">
        {!existing ? (
          <div className="grid gap-1.5">
            <Label htmlFor="case-name">Name</Label>
            <Input
              id="case-name"
              value={name}
              onChange={(e) => setName(e.target.value.toLowerCase())}
              placeholder="e.g. crypto-trader-refund"
              aria-invalid={!!nameError}
            />
            {nameError && <p className="text-xs text-destructive">{nameError}</p>}
          </div>
        ) : (
          <div className="flex flex-wrap items-end gap-1.5">
            <SourceBadge source={existing.source} />
            {existing.generated_by && (
              <span className="text-xs text-muted-foreground">by {existing.generated_by}</span>
            )}
          </div>
        )}
        <div className="grid gap-1.5">
          <Label>Tag</Label>
          <Select value={tag} onValueChange={(v) => setTag(v as EvalTag)}>
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {TAGS.map((t) => (
                <SelectItem key={t} value={t}>
                  <span className={cn("size-2 rounded-full", tagMeta(t).dot)} />
                  {tagMeta(t).label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      <p className="-mt-2 text-xs text-muted-foreground">{tagMeta(tag).blurb}</p>

      <div className="grid gap-1.5">
        <Label htmlFor="case-description">What this case tests</Label>
        <Textarea
          id="case-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="e.g. Client asks for a discount on a service they don't need"
          className="min-h-14"
          maxLength={2000}
        />
      </div>

      {transcriptEditable ? (
        <div className="grid gap-1.5">
          <Label htmlFor="case-transcript">Transcript</Label>
          <Textarea
            id="case-transcript"
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            className="min-h-40 font-mono text-xs"
            placeholder={"Accountant: …\nClient: …"}
          />
        </div>
      ) : (
        <details className="rounded-lg border">
          <summary className="cursor-pointer p-3 text-sm font-medium">
            Transcript <span className="font-normal text-muted-foreground">(fixed golden text)</span>
          </summary>
          <pre className="max-h-48 overflow-auto border-t bg-muted/30 p-3 text-xs whitespace-pre-wrap">
            {existing!.transcript}
          </pre>
        </details>
      )}

      <div className="grid gap-2">
        <Label>Expected line items</Label>
        {lines.map((line, i) => (
          <div key={i} className="flex items-center gap-2">
            <Select
              value={line.service}
              onValueChange={(service) => setLines(lines.map((l, j) => (j === i ? { ...l, service } : l)))}
            >
              <SelectTrigger className="flex-1">
                <SelectValue placeholder="Service" />
              </SelectTrigger>
              <SelectContent>
                {services.map((entry) => (
                  <SelectItem key={entry.service} value={entry.service}>
                    {entry.label}
                    <span className="text-muted-foreground">
                      {entry.chosen_code ? ` → ${entry.chosen_code}` : " (not offered)"}
                    </span>
                  </SelectItem>
                ))}
                {line.service && !services.some((s) => s.service === line.service) && (
                  <SelectItem value={line.service}>{line.service}</SelectItem>
                )}
              </SelectContent>
            </Select>
            <Input
              type="number"
              min={0}
              value={line.quantity}
              onChange={(e) =>
                setLines(lines.map((l, j) => (j === i ? { ...l, quantity: Number(e.target.value) } : l)))
              }
              className="w-20"
            />
            <Button variant="ghost" size="icon" onClick={() => setLines(lines.filter((_, j) => j !== i))}>
              <Trash2 className="size-4 text-muted-foreground" />
            </Button>
          </div>
        ))}
        <Button
          variant="outline"
          size="sm"
          className="justify-self-start"
          onClick={() => setLines([...lines, { service: services[0]?.service ?? "", quantity: 1 }])}
        >
          <Plus /> Add line
        </Button>
      </div>

      <div className="grid gap-2">
        <Label>Expected review items</Label>
        {reviews.map((about, i) => (
          <div key={i} className="flex items-center gap-2">
            <Input
              value={about}
              onChange={(e) => setReviews(reviews.map((r, j) => (j === i ? e.target.value : r)))}
              placeholder="what it is about, e.g. crypto"
            />
            <Button variant="ghost" size="icon" onClick={() => setReviews(reviews.filter((_, j) => j !== i))}>
              <Trash2 className="size-4 text-muted-foreground" />
            </Button>
          </div>
        ))}
        <Button variant="outline" size="sm" className="justify-self-start" onClick={() => setReviews([...reviews, ""])}>
          <Plus /> Add review item
        </Button>
        <p className="text-xs text-muted-foreground">
          Services you don't offer are added automatically — no need to list them here.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-[1fr_9rem]">
        <div className="grid gap-1.5">
          <Label>Must avoid (services, comma-separated)</Label>
          <Input value={forbidden} onChange={(e) => setForbidden(e.target.value)} />
        </div>
        <div className="grid gap-1.5">
          <Label>Max lines</Label>
          <Input
            type="number"
            min={0}
            value={maxLines}
            onChange={(e) => setMaxLines(e.target.value)}
            placeholder="no limit"
          />
        </div>
      </div>

      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={() => save.mutate()} disabled={save.isPending || !canSave}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {existing ? "Save case" : "Create case"}
        </Button>
      </DialogFooter>
    </>
  )
}

const GENERATION_STEPS = [
  "Reading your catalogue and mapping…",
  "Imagining realistic client conversations…",
  "Writing transcripts…",
  "Working out the expected line items…",
  "Deciding what should be raised for review…",
  "Checking each case resolves to your codes…",
]

function GenerateDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto sm:max-w-xl">
        {open && <GenerateForm onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

function GenerateForm({ onClose }: { onClose: () => void }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const [count, setCount] = useState(3)
  const [tags, setTags] = useState<EvalTag[]>([])
  const [guidance, setGuidance] = useState("")
  const [elapsed, setElapsed] = useState(0)

  const generate = useMutation({
    mutationFn: () =>
      api.generateEvalCases(firm.apiKey, {
        count,
        tags,
        ...(guidance.trim() ? { guidance: guidance.trim() } : {}),
      }),
    onSuccess: (made) => {
      queryClient.invalidateQueries({ queryKey: keys.cases(firm.id) })
      toast.success(`Generated ${made.length} case${made.length === 1 ? "" : "s"}`)
    },
    onError: (e) => toast.error(errorMessage(e, "Could not generate cases")),
  })

  const pending = generate.isPending
  useEffect(() => {
    if (!pending) return
    const started = Date.now()
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500)
    return () => {
      clearInterval(timer)
      setElapsed(0)
    }
  }, [pending])

  if (generate.isSuccess) {
    return (
      <>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-fuchsia-500" /> {generate.data.length} new case
            {generate.data.length === 1 ? "" : "s"}
          </DialogTitle>
          <DialogDescription>Added to your cases and included in every future run.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-2">
          {generate.data.map((c, i) => (
            <div
              key={c.name}
              className="animate-in rounded-lg border p-3 fade-in slide-in-from-bottom-1"
              style={{ animationDelay: `${i * 60}ms`, animationFillMode: "backwards" }}
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-medium">{c.name}</span>
                <TagBadge tag={c.tag} />
              </div>
              {c.description && <p className="mt-1 text-xs text-muted-foreground">{c.description}</p>}
              <div className="mt-1.5 flex flex-wrap gap-1">
                {c.expected_lines.map((l, j) => (
                  <code key={j} className="rounded bg-muted px-1.5 py-0.5 text-[11px]">
                    {l.code}×{l.quantity}
                  </code>
                ))}
                {c.expected_reviews.map((r) => (
                  <span key={r} className="rounded bg-amber-500/10 px-1.5 py-0.5 text-[11px] text-amber-700 dark:text-amber-300">
                    review: {r}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => generate.reset()}>
            <Sparkles /> Generate more
          </Button>
          <Button onClick={onClose}>Done</Button>
        </DialogFooter>
      </>
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <Sparkles className="size-4 text-fuchsia-500" /> Generate cases with AI
        </DialogTitle>
        <DialogDescription>
          The model writes new transcripts with expected answers in your services. Review them in
          the Cases tab — they're marked AI-generated.
        </DialogDescription>
      </DialogHeader>

      {pending ? (
        <div className="grid place-items-center gap-4 py-8 text-center">
          <div className="relative grid size-16 place-items-center">
            <span className="absolute inset-0 animate-ping rounded-full bg-fuchsia-500/20" />
            <span className="absolute inset-1 animate-pulse rounded-full bg-linear-to-br from-fuchsia-500/30 to-violet-500/30" />
            <Sparkles className="relative size-6 text-fuchsia-500" />
          </div>
          <div>
            <p key={Math.floor(elapsed / 6)} className="animate-in text-sm font-medium fade-in">
              {GENERATION_STEPS[Math.floor(elapsed / 6) % GENERATION_STEPS.length]}
            </p>
            <p className="mt-1 text-xs text-muted-foreground tabular-nums">
              {elapsed}s · usually 30–60 seconds
            </p>
          </div>
        </div>
      ) : (
        <>
          <div className="grid gap-1.5">
            <Label>How many</Label>
            <div className="flex gap-1.5">
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <button
                  key={n}
                  type="button"
                  onClick={() => setCount(n)}
                  className={cn(
                    "size-9 rounded-md border text-sm font-medium tabular-nums transition-colors",
                    count === n ? "border-foreground bg-foreground text-background" : "hover:bg-muted",
                  )}
                >
                  {n}
                </button>
              ))}
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label>Kinds of case</Label>
            <div className="flex flex-wrap gap-1.5">
              {TAGS.map((t) => {
                const on = tags.includes(t)
                return (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setTags(on ? tags.filter((x) => x !== t) : [...tags, t])}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all",
                      on ? tagMeta(t).className : "text-muted-foreground hover:bg-muted",
                    )}
                  >
                    <span className={cn("size-2 rounded-full", tagMeta(t).dot)} />
                    {tagMeta(t).label}
                    {on && <Check className="size-3" />}
                  </button>
                )
              })}
            </div>
            <p className="text-xs text-muted-foreground">
              {tags.length === 0 ? "None picked: a mix of every kind." : tags.map((t) => tagMeta(t).blurb).join(" ")}
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="gen-guidance">Guidance (optional)</Label>
            <Textarea
              id="gen-guidance"
              value={guidance}
              onChange={(e) => setGuidance(e.target.value)}
              placeholder="e.g. focus on S corporations and clients who mention multiple states"
              maxLength={1000}
              className="min-h-20"
            />
          </div>
        </>
      )}

      {!pending && (
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => generate.mutate()}>
            <Sparkles /> Generate {count} case{count === 1 ? "" : "s"}
          </Button>
        </DialogFooter>
      )}
    </>
  )
}
