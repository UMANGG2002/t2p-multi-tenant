import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  Clock,
  Copy,
  ExternalLink,
  FileArchive,
  FileText,
  FolderOpen,
  Inbox,
  Loader2,
  Plus,
  RotateCcw,
  SkipForward,
  Upload,
  X,
  XCircle,
  Zap,
} from "lucide-react"
import { useMemo, useRef, useState } from "react"
import { useNavigate, useParams } from "react-router"
import { toast } from "sonner"

import { QueryError } from "@/components/query-error"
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
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useActiveFirm, useImport, useImports } from "@/hooks/use-firm-data"
import { ApiError, api, type ImportBatch, type ImportCounts, type ImportItem, type ImportState } from "@/lib/api"
import { cn } from "@/lib/utils"

const MAX_ITEMS = 500

// ------------------------------------------------------------------ shared bits

const STATE_STYLE: Record<ImportState, { label: string; icon: typeof Clock; bar: string; text: string }> = {
  done: { label: "Done", icon: CheckCircle2, bar: "bg-emerald-500", text: "text-emerald-600 dark:text-emerald-400" },
  skipped: { label: "Skipped", icon: SkipForward, bar: "bg-amber-400", text: "text-amber-600 dark:text-amber-400" },
  failed: { label: "Failed", icon: XCircle, bar: "bg-destructive", text: "text-destructive" },
  working: { label: "Working", icon: Loader2, bar: "bg-sky-500 animate-pulse", text: "text-sky-600 dark:text-sky-400" },
  queued: { label: "Queued", icon: Clock, bar: "bg-muted-foreground/25", text: "text-muted-foreground" },
}

const OUTCOME_LABEL: Record<string, string> = {
  unreadable_file: "Unreadable file",
  duplicate: "Already a proposal",
  near_duplicate: "Looks like an earlier call",
  invalid_transcript: "Unusable transcript",
  fee_table_empty: "No fee table",
  model_failed: "Model failed",
  unexpected: "Unexpected error",
}

function ProgressBar({ counts, className }: { counts: ImportCounts; className?: string }) {
  const order: ImportState[] = ["done", "skipped", "failed", "working", "queued"]
  return (
    <div className={cn("flex h-2 w-full overflow-hidden rounded-full bg-muted", className)}>
      {order.map((state) =>
        counts[state] > 0 ? (
          <div
            key={state}
            className={cn("h-full transition-all duration-500", STATE_STYLE[state].bar)}
            style={{ width: `${(counts[state] / Math.max(counts.total, 1)) * 100}%` }}
          />
        ) : null,
      )}
    </div>
  )
}

function StateLabel({ state }: { state: ImportState }) {
  const { label, icon: Icon, text } = STATE_STYLE[state]
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-sm font-medium", text)}>
      <Icon className={cn("size-4", state === "working" && "animate-spin")} />
      {label}
    </span>
  )
}

function CountChips({ counts }: { counts: ImportCounts }) {
  const order: ImportState[] = ["done", "skipped", "failed", "working", "queued"]
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {order
        .filter((state) => counts[state] > 0)
        .map((state) => (
          <span key={state} className="inline-flex items-center gap-1.5">
            <span className={cn("size-2 rounded-full", STATE_STYLE[state].bar.replace("animate-pulse", ""))} />
            {counts[state]} {STATE_STYLE[state].label.toLowerCase()}
          </span>
        ))}
    </div>
  )
}

// ------------------------------------------------------------------ list page

export function ImportsPage() {
  const [createOpen, setCreateOpen] = useState(false)
  const imports = useImports()
  const navigate = useNavigate()

  return (
    <div className="grid animate-in gap-6 duration-300 fade-in">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Imports</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Upload many transcripts at once. Each one is priced in the background.
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus /> New import
        </Button>
      </div>

      {imports.isError ? (
        <QueryError error={imports.error} onRetry={imports.refetch} />
      ) : imports.isPending ? (
        <div className="grid gap-3">
          {Array.from({ length: 3 }, (_, index) => (
            <Skeleton key={index} className="h-20 w-full" />
          ))}
        </div>
      ) : imports.data.items.length === 0 ? (
        <Card>
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <Inbox />
              </EmptyMedia>
              <EmptyTitle>No imports yet</EmptyTitle>
              <EmptyDescription>
                Drop a folder's worth of .txt transcripts and watch them turn into proposals.
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent className="flex-row justify-center">
              <Button onClick={() => setCreateOpen(true)}>
                <Upload /> Upload transcripts
              </Button>
            </EmptyContent>
          </Empty>
        </Card>
      ) : (
        <div className="grid gap-3">
          {imports.data.items.map((batch) => (
            <BatchCard key={batch.id} batch={batch} onOpen={() => navigate(`/imports/${batch.id}`)} />
          ))}
        </div>
      )}

      <CreateImportDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  )
}

function BatchCard({ batch, onOpen }: { batch: ImportBatch; onOpen: () => void }) {
  const running = batch.status === "running"
  return (
    <Card
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(event) => event.key === "Enter" && onOpen()}
      className="group animate-in cursor-pointer gap-3 p-4 transition-colors fade-in hover:bg-muted/40"
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="truncate font-medium">{batch.label}</span>
          {running ? (
            <Badge variant="outline" className="gap-1 border-sky-500/40 text-sky-600 dark:text-sky-400">
              <Loader2 className="size-3 animate-spin" /> Running
            </Badge>
          ) : (
            <Badge variant="secondary" className="gap-1">
              <CheckCircle2 className="size-3" /> Finished
            </Badge>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-3 text-sm text-muted-foreground">
          <span className="tabular-nums">
            {batch.counts.finished}/{batch.counts.total}
          </span>
          <span className="hidden sm:inline">{new Date(batch.created_at).toLocaleString()}</span>
          <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" />
        </div>
      </div>
      <ProgressBar counts={batch.counts} />
      <CountChips counts={batch.counts} />
    </Card>
  )
}

// ------------------------------------------------------------------ create dialog

type Pending = { transcript: string; reference: string }
type Picked = { file: File; name: string }

// A dropped folder arrives in `dataTransfer.files` as one empty, unreadable entry, so walk the
// dropped entries instead and keep each file's path inside the folder as its name.
async function droppedFiles(transfer: DataTransfer): Promise<Picked[]> {
  const entries = Array.from(transfer.items)
    .map((item) => item.webkitGetAsEntry?.())
    .filter((entry): entry is FileSystemEntry => entry != null)
  if (entries.length === 0) return Array.from(transfer.files).map((file) => ({ file, name: file.name }))

  const picked: Picked[] = []
  async function walk(entry: FileSystemEntry, path: string): Promise<void> {
    if (entry.isFile) {
      const file = await new Promise<File>((resolve, reject) =>
        (entry as FileSystemFileEntry).file(resolve, reject),
      )
      picked.push({ file, name: path + entry.name })
    } else if (entry.isDirectory) {
      const reader = (entry as FileSystemDirectoryEntry).createReader()
      // readEntries returns at most ~100 entries per call; keep reading until it returns none.
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((resolve, reject) =>
          reader.readEntries(resolve, reject),
        )
        if (batch.length === 0) break
        for (const child of batch) await walk(child, `${path}${entry.name}/`)
      }
    }
  }
  for (const entry of entries) await walk(entry, "")
  return picked
}

function CreateImportDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const fileInput = useRef<HTMLInputElement>(null)
  const [mode, setMode] = useState<"files" | "paste">("files")
  const [label, setLabel] = useState("")
  const [files, setFiles] = useState<Picked[]>([])
  const folderInput = useRef<HTMLInputElement>(null)
  const [pasted, setPasted] = useState("")
  const [dragging, setDragging] = useState(false)

  // Pasted calls are separated by a line holding only "---".
  const pastedItems = useMemo<Pending[]>(
    () =>
      pasted
        .split(/^\s*-{3,}\s*$/m)
        .map((text) => text.trim())
        .filter(Boolean)
        .map((transcript, index) => ({ transcript, reference: `pasted-${index + 1}` })),
    [pasted],
  )
  const hasZip = files.some((entry) => /\.zip$/i.test(entry.name))
  const count = mode === "files" ? files.length : pastedItems.length
  const tooMany = !hasZip && count > MAX_ITEMS

  function reset() {
    setLabel("")
    setFiles([])
    setPasted("")
    create.reset()
  }

  function addFiles(list: FileList | File[] | Picked[]) {
    // Everything goes to the server as is: it opens zips, leaves out OS clutter, and records
    // a file it cannot read as failed with the reason, so nothing is silently dropped here.
    const picked = Array.from<File | Picked>(list).map((entry) =>
      entry instanceof File
        ? {
            file: entry,
            name: (entry as File & { webkitRelativePath?: string }).webkitRelativePath || entry.name,
          }
        : entry,
    )
    setFiles((current) => {
      const known = new Set(current.map((entry) => entry.name))
      return [...current, ...picked.filter((entry) => !known.has(entry.name))]
    })
  }

  const create = useMutation({
    mutationFn: () =>
      mode === "files"
        ? api.uploadImport(firm.apiKey, label, files)
        : api.createImport(
            firm.apiKey,
            label.trim() || `Pasted ${new Date().toLocaleString()}`,
            pastedItems.map((entry) => ({ transcript: entry.transcript, reference: entry.reference })),
          ),
    onSuccess: (batch) => {
      queryClient.invalidateQueries({ queryKey: ["imports", firm.id] })
      queryClient.setQueryData(["import", firm.id, batch.id], batch)
      const unreadable = batch.counts.failed
      toast.success(`Queued ${batch.counts.total - unreadable} transcript(s)`, {
        description: unreadable
          ? `${unreadable} file(s) could not be read; see the reasons on the import.`
          : "They are being priced in the background.",
      })
      onOpenChange(false)
      reset()
      navigate(`/imports/${batch.id}`)
    },
  })

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !create.isPending) reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>New import</DialogTitle>
          <DialogDescription>
            Up to {MAX_ITEMS} transcripts. Repeats of calls you already have are skipped, and a
            transcript that cannot be read fails on its own without stopping the rest.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <label className="text-sm font-medium" htmlFor="import-label">
              Name
            </label>
            <Input
              id="import-label"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="Optional, e.g. October discovery calls"
              maxLength={200}
            />
          </div>

          <Tabs value={mode} onValueChange={(value) => setMode(value as "files" | "paste")}>
            <TabsList>
              <TabsTrigger value="files">
                <Upload /> Files
              </TabsTrigger>
              <TabsTrigger value="paste">
                <FileText /> Paste
              </TabsTrigger>
            </TabsList>
          </Tabs>

          {mode === "files" ? (
            <div className="grid gap-2">
              <div
                onDragOver={(event) => {
                  event.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault()
                  setDragging(false)
                  void droppedFiles(event.dataTransfer).then(addFiles)
                }}
                onClick={() => fileInput.current?.click()}
                className={cn(
                  "grid cursor-pointer place-items-center gap-2 rounded-lg border-2 border-dashed p-8 text-center transition-colors",
                  dragging ? "border-primary bg-primary/5" : "hover:border-muted-foreground/40 hover:bg-muted/30",
                )}
              >
                <Upload className="size-6 text-muted-foreground" />
                <p className="text-sm">
                  <span className="font-medium">Drop transcripts or a .zip here</span>{" "}
                  <span className="text-muted-foreground">or click to choose files</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  Unreadable files are kept and reported, not dropped.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="justify-self-start"
                onClick={() => folderInput.current?.click()}
              >
                <FolderOpen /> Choose a folder
              </Button>
              <input
                ref={folderInput}
                type="file"
                multiple
                className="hidden"
                {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
                onChange={(event) => {
                  if (event.target.files) addFiles(event.target.files)
                  event.target.value = ""
                }}
              />
              <input
                ref={fileInput}
                type="file"
                multiple
                className="hidden"
                onChange={(event) => {
                  if (event.target.files) addFiles(event.target.files)
                  event.target.value = ""
                }}
              />
              {files.length > 0 && (
                <div className="max-h-48 overflow-y-auto rounded-md border">
                  {files.map((entry, index) => (
                    <div
                      key={entry.name}
                      className="flex items-center justify-between gap-2 border-b px-3 py-1.5 text-sm last:border-0"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        {/\.zip$/i.test(entry.name) ? (
                          <FileArchive className="size-3.5 shrink-0 text-muted-foreground" />
                        ) : (
                          <FileText className="size-3.5 shrink-0 text-muted-foreground" />
                        )}
                        <span className="truncate">{entry.name}</span>
                        <span className="shrink-0 text-xs text-muted-foreground">
                          {(entry.file.size / 1024).toFixed(1)} KB
                        </span>
                      </span>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-6"
                        onClick={() => setFiles(files.filter((_, position) => position !== index))}
                      >
                        <X className="size-3.5" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="grid gap-1.5">
              <Textarea
                value={pasted}
                onChange={(event) => setPasted(event.target.value)}
                placeholder={"Advisor: First call...\n---\nAdvisor: Second call..."}
                className="min-h-56 font-mono text-xs leading-relaxed"
              />
              <p className="text-xs text-muted-foreground">
                Separate calls with a line containing only <code>---</code>.
              </p>
            </div>
          )}

          {create.error && (
            <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
              <AlertCircle className="mt-0.5 size-4 shrink-0" />
              {create.error instanceof ApiError ? create.error.detail : "Something went wrong."}
            </div>
          )}
        </div>

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className={cn("text-sm", tooMany ? "text-destructive" : "text-muted-foreground")}>
            {mode === "files"
              ? `${count} file${count === 1 ? "" : "s"}${hasZip ? " (archives are opened on upload)" : ""}`
              : `${count} transcript${count === 1 ? "" : "s"}`}
            {tooMany && ` (max ${MAX_ITEMS})`}
          </span>
          <Button onClick={() => create.mutate()} disabled={count === 0 || tooMany || create.isPending}>
            {create.isPending ? <Loader2 className="animate-spin" /> : <Zap />}
            Start import
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ detail page

type Filter = "all" | "attention" | ImportState

export function ImportDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const batch = useImport(id!)
  const [filter, setFilter] = useState<Filter>("all")

  if (batch.isError) return <QueryError error={batch.error} onRetry={batch.refetch} />
  if (batch.isPending) {
    return (
      <div className="grid gap-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }

  const data = batch.data
  const attention = data.items.filter((item) => item.state === "failed" || item.state === "skipped")
  const shown = data.items.filter((item) =>
    filter === "all" ? true : filter === "attention" ? attention.includes(item) : item.state === filter,
  )
  const percent = Math.round((data.counts.finished / Math.max(data.counts.total, 1)) * 100)

  return (
    <div className="grid animate-in gap-6 pb-10 duration-300 fade-in">
      <Button variant="ghost" size="sm" className="w-fit text-muted-foreground" onClick={() => navigate("/imports")}>
        <ArrowLeft /> All imports
      </Button>

      <Card className="gap-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{data.label}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Started {new Date(data.created_at).toLocaleString()}
            </p>
          </div>
          <div className="text-right">
            <p className="text-3xl font-semibold tabular-nums">{percent}%</p>
            <p className="text-xs text-muted-foreground">
              {data.counts.finished} of {data.counts.total} finished
            </p>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {(
            [
              ["Created", data.summary.created, "text-emerald-600 dark:text-emerald-400"],
              ["Skipped as duplicate", data.summary.skipped_as_duplicate, "text-amber-600 dark:text-amber-400"],
              ["Failed", data.summary.failed, "text-destructive"],
              ["Pending", data.summary.pending, "text-muted-foreground"],
            ] as const
          ).map(([label, value, color]) => (
            <div key={label} className="rounded-lg border bg-muted/20 px-3 py-2">
              <p className="text-xs text-muted-foreground">{label}</p>
              <p className={cn("text-xl font-semibold tabular-nums", color)}>{value}</p>
            </div>
          ))}
        </div>
        <ProgressBar counts={data.counts} className="h-3" />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CountChips counts={data.counts} />
          {data.status === "running" && (
            <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-sky-400 opacity-75" />
                <span className="relative inline-flex size-2 rounded-full bg-sky-500" />
              </span>
              Live
            </span>
          )}
        </div>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={filter} onValueChange={(value) => setFilter(value as Filter)}>
          <TabsList>
            <TabsTrigger value="all">All ({data.counts.total})</TabsTrigger>
            <TabsTrigger value="attention" disabled={attention.length === 0}>
              Needs attention ({attention.length})
            </TabsTrigger>
            <TabsTrigger value="done" disabled={data.counts.done === 0}>
              Done ({data.counts.done})
            </TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      <Card className="overflow-hidden p-0">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/40 hover:bg-muted/40">
              <TableHead className="w-12 pl-4">#</TableHead>
              <TableHead>Transcript</TableHead>
              <TableHead className="w-32">State</TableHead>
              <TableHead>Result</TableHead>
              <TableHead className="w-40 pr-4 text-right" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {shown.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="py-10 text-center text-sm text-muted-foreground">
                  Nothing here.
                </TableCell>
              </TableRow>
            ) : (
              shown.map((item) => <ItemRow key={item.id} batchId={data.id} item={item} />)
            )}
          </TableBody>
        </Table>
      </Card>
    </div>
  )
}

function ItemRow({ batchId, item }: { batchId: string; item: ImportItem }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const navigate = useNavigate()

  const retry = useMutation({
    mutationFn: (force: boolean) => api.retryImportItem(firm.apiKey, batchId, item.id, force),
    onSuccess: (_, force) => {
      toast.success(force ? "Queued to be priced anyway" : "Queued again")
      queryClient.invalidateQueries({ queryKey: ["import", firm.id, batchId] })
      queryClient.invalidateQueries({ queryKey: ["imports", firm.id] })
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.detail : "Could not retry"),
  })

  const isDuplicate = item.outcome === "duplicate" || item.outcome === "near_duplicate"

  return (
    <TableRow className="animate-in align-top fade-in">
      <TableCell className="pt-3.5 pl-4 text-xs text-muted-foreground tabular-nums">{item.position + 1}</TableCell>
      <TableCell className="pt-3.5">
        <span className="font-medium">{item.reference ?? `Transcript ${item.position + 1}`}</span>
        {item.forced && (
          <Badge variant="outline" className="ml-2 font-normal">
            forced
          </Badge>
        )}
      </TableCell>
      <TableCell className="pt-3">
        <StateLabel state={item.state} />
      </TableCell>
      <TableCell className="max-w-md pt-3.5 text-sm">
        {item.outcome ? (
          <div>
            <p className="font-medium">{OUTCOME_LABEL[item.outcome] ?? item.outcome}</p>
            {item.reason && <p className="mt-0.5 text-xs text-muted-foreground">{item.reason}</p>}
          </div>
        ) : item.state === "done" ? (
          <span className="text-muted-foreground">Proposal created</span>
        ) : item.attempts > 1 ? (
          <span className="text-xs text-muted-foreground">Attempt {item.attempts}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell className="pt-2.5 pr-4">
        <div className="flex justify-end gap-1.5">
          {item.proposal_id && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  size="sm"
                  variant={isDuplicate ? "ghost" : "outline"}
                  onClick={() => navigate(`/proposals/${item.proposal_id}`)}
                >
                  {isDuplicate ? <Copy /> : <ExternalLink />}
                  {isDuplicate ? "Original" : "Open"}
                </Button>
              </TooltipTrigger>
              <TooltipContent>
                {isDuplicate ? "The earlier proposal this matches" : "Open the proposal"}
              </TooltipContent>
            </Tooltip>
          )}
          {item.can_be_forced && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button size="sm" onClick={() => retry.mutate(true)} disabled={retry.isPending}>
                  {retry.isPending ? <Loader2 className="animate-spin" /> : <Zap />}
                  Price anyway
                </Button>
              </TooltipTrigger>
              <TooltipContent>It really is a different call: price it</TooltipContent>
            </Tooltip>
          )}
          {item.can_be_retried && !item.can_be_forced && item.outcome !== "duplicate" && (
            <Button size="sm" variant="outline" onClick={() => retry.mutate(false)} disabled={retry.isPending}>
              {retry.isPending ? <Loader2 className="animate-spin" /> : <RotateCcw />}
              Retry
            </Button>
          )}
        </div>
      </TableCell>
    </TableRow>
  )
}
