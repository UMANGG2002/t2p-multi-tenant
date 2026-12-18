import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  AlertTriangle,
  FileJson,
  History,
  Loader2,
  Pencil,
  Plus,
  Save,
  Table2,
  Trash2,
  Undo2,
  Upload,
  Wand2,
} from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"
import { useBlocker } from "react-router"
import { toast } from "sonner"

import { QueryError } from "@/components/query-error"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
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
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useActiveFirm, useFeeTable } from "@/hooks/use-firm-data"
import { ApiError, api, type FeeTable, type FeeTableRow, type FieldProblem } from "@/lib/api"
import {
  KNOWN_RULES,
  blankRow,
  describeRule,
  extractRows,
  locate,
  toEditable,
  toWire,
  type EditableRow,
} from "@/lib/fee-table"
import { formatCents } from "@/lib/money"
import { cn } from "@/lib/utils"

type Mode = { kind: "view" } | { kind: "edit"; tab: "table" | "json" }

export function FeeTablePage() {
  const [version, setVersion] = useState<number | undefined>(undefined)
  const [mode, setMode] = useState<Mode>({ kind: "view" })
  const [draft, setDraft] = useState<EditableRow[]>([])
  const [importOpen, setImportOpen] = useState(false)

  const current = useFeeTable()
  const viewed = useFeeTable(version)
  const shown = version ? viewed : current

  // Switching firm remounts this page (it is keyed by firm id), so no state carries over.
  const currentRows = useMemo(() => current.data?.rows ?? [], [current.data])
  const originalWire = useMemo(() => JSON.stringify(currentRows), [currentRows])
  const dirty = mode.kind === "edit" && JSON.stringify(toWire(draft).wire) !== originalWire

  function startEditing(rows: FeeTableRow[] = currentRows) {
    setVersion(undefined)
    setDraft(rows.length ? rows.map(toEditable) : [blankRow()])
    setMode({ kind: "edit", tab: "table" })
  }

  if (current.isError) return <QueryError error={current.error} onRetry={current.refetch} />

  return (
    <div className="grid animate-in gap-6 pb-24 duration-300 fade-in">
      <PageHeader
        table={current.data}
        version={version}
        onVersionChange={setVersion}
        editing={mode.kind === "edit"}
        onEdit={() => startEditing()}
        onImport={() => setImportOpen(true)}
      />

      {version && shown.data && (
        <Alert className="animate-in fade-in slide-in-from-top-1">
          <History />
          <AlertTitle>Viewing version {version} (read-only)</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center gap-3">
            Proposals priced from this version keep these prices forever.
            <Button size="sm" variant="outline" onClick={() => setVersion(undefined)}>
              Back to current
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {mode.kind === "edit" ? (
        <Editor
          draft={draft}
          setDraft={setDraft}
          tab={mode.tab}
          onTabChange={(tab) => setMode({ kind: "edit", tab })}
          dirty={dirty}
          onDone={() => setMode({ kind: "view" })}
        />
      ) : shown.isPending ? (
        <TableSkeleton />
      ) : shown.isError ? (
        <QueryError error={shown.error} onRetry={shown.refetch} />
      ) : shown.data.rows.length === 0 ? (
        <EmptyTable onAdd={() => startEditing([])} onImport={() => setImportOpen(true)} />
      ) : (
        <ReadOnlyTable rows={shown.data.rows} />
      )}

      <ImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        onLoad={(rows) => {
          startEditing(rows)
          toast.info(`Loaded ${rows.length} row(s) into the editor`, {
            description: "Nothing is saved until you press Save.",
          })
        }}
      />
      <UnsavedChangesGuard when={dirty} />
    </div>
  )
}

// ------------------------------------------------------------------ header and versions

function PageHeader({
  table,
  version,
  onVersionChange,
  editing,
  onEdit,
  onImport,
}: {
  table: FeeTable | undefined
  version: number | undefined
  onVersionChange: (version: number | undefined) => void
  editing: boolean
  onEdit: () => void
  onImport: () => void
}) {
  const latest = table?.version ?? null
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="flex items-center gap-3 text-2xl font-semibold tracking-tight">
          Fee table
          {latest && (
            <Badge variant="secondary" className="font-normal">
              v{latest}
            </Badge>
          )}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {table?.created_at
            ? `Current version saved ${new Date(table.created_at).toLocaleString()}`
            : "Codes, prices and rules this firm quotes from. Prices are in US dollars."}
        </p>
      </div>
      {!editing && (
        <div className="flex flex-wrap items-center gap-2">
          {latest && latest > 1 && (
            <Select
              value={String(version ?? latest)}
              onValueChange={(value) =>
                onVersionChange(Number(value) === latest ? undefined : Number(value))
              }
            >
              <SelectTrigger className="w-40">
                <History className="size-4 text-muted-foreground" />
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Array.from({ length: latest }, (_, index) => latest - index).map((number) => (
                  <SelectItem key={number} value={String(number)}>
                    Version {number}
                    {number === latest ? " (current)" : ""}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          <Button variant="outline" onClick={onImport}>
            <Upload /> Import JSON
          </Button>
          {latest !== null && (
            <Button onClick={onEdit}>
              <Pencil /> Edit
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ read-only view

function ReadOnlyTable({ rows }: { rows: FeeTableRow[] }) {
  return (
    <Card className="overflow-hidden p-0">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead className="w-48 pl-4">Code</TableHead>
            <TableHead>Service</TableHead>
            <TableHead className="text-right">Unit price</TableHead>
            <TableHead>Rule</TableHead>
            <TableHead className="hidden lg:table-cell">Quantity hint</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.code} className="animate-in fade-in">
              <TableCell className="pl-4">
                <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{row.code}</code>
              </TableCell>
              <TableCell className="font-medium">{row.name}</TableCell>
              <TableCell className="text-right tabular-nums">{formatCents(row.unit_price)}</TableCell>
              <TableCell>
                <Badge variant={row.rule === "per_unit" ? "outline" : "secondary"} className="font-normal">
                  {describeRule(row)}
                </Badge>
              </TableCell>
              <TableCell className="hidden max-w-xs truncate text-muted-foreground lg:table-cell">
                {row.quantity_hint ?? "—"}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  )
}

function TableSkeleton() {
  return (
    <Card className="gap-0 p-4">
      {Array.from({ length: 6 }, (_, index) => (
        <div key={index} className="flex items-center gap-4 py-3">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-5 flex-1" />
          <Skeleton className="h-5 w-20" />
          <Skeleton className="h-5 w-24" />
        </div>
      ))}
    </Card>
  )
}

function EmptyTable({ onAdd, onImport }: { onAdd: () => void; onImport: () => void }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()

  const generate = useMutation({
    mutationFn: () => api.sampleFeeTable(firm.apiKey),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["fee-table", firm.id] })
      queryClient.invalidateQueries({ queryKey: ["firm", firm.id] })
      queryClient.invalidateQueries({ queryKey: ["eval-mapping", firm.id] })
      toast.success(`Generated ${result.rows.length} services`, {
        description: "Random codes, names and prices — the evaluation's mapping is already set.",
      })
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not generate"),
  })

  return (
    <Card>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <Table2 />
          </EmptyMedia>
          <EmptyTitle>No fee table yet</EmptyTitle>
          <EmptyDescription>
            Add the services this firm offers, import a JSON file such as
            data/firms/ridgeway.json, or generate one to try things out.
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="flex-row flex-wrap justify-center gap-2">
          <Button variant="outline" onClick={() => generate.mutate()} disabled={generate.isPending}>
            {generate.isPending ? <Loader2 className="animate-spin" /> : <Wand2 />}
            Generate a sample
          </Button>
          <Button variant="outline" onClick={onImport}>
            <Upload /> Import JSON
          </Button>
          <Button onClick={onAdd}>
            <Plus /> Add rows
          </Button>
        </EmptyContent>
      </Empty>
    </Card>
  )
}

// ------------------------------------------------------------------ editor

function Editor({
  draft,
  setDraft,
  tab,
  onTabChange,
  dirty,
  onDone,
}: {
  draft: EditableRow[]
  setDraft: (rows: EditableRow[]) => void
  tab: "table" | "json"
  onTabChange: (tab: "table" | "json") => void
  dirty: boolean
  onDone: () => void
}) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const [jsonText, setJsonText] = useState("")
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [localProblems, setLocalProblems] = useState<Record<string, string>>({})

  const save = useMutation({
    mutationFn: (rows: unknown) => api.replaceFeeTable(firm.apiKey, rows),
    onSuccess: (result) => {
      queryClient.setQueryData(["fee-table", firm.id, "current"], result)
      queryClient.invalidateQueries({ queryKey: ["firm", firm.id] })
      queryClient.invalidateQueries({ queryKey: ["fee-table", firm.id] })
      if (result.changed) toast.success(`Saved as version ${result.version}`)
      else toast.info(`No changes: still version ${result.version}`)
      onDone()
    },
  })

  const apiProblems = useMemo(
    () => (save.error instanceof ApiError ? save.error.errors : []),
    [save.error],
  )
  const cellProblems = useMemo(() => {
    const byCell: Record<string, string> = { ...localProblems }
    for (const problem of apiProblems) {
      const { index, field } = locate(problem)
      if (index !== null) byCell[`${index}.${field}`] ??= problem.message
    }
    return byCell
  }, [apiProblems, localProblems])
  const tableLevel = apiProblems.filter((problem) => locate(problem).index === null)

  function switchTab(next: "table" | "json") {
    if (next === "json") {
      setJsonText(JSON.stringify(toWire(draft).wire, null, 2))
      setJsonError(null)
    } else {
      const parsed = parseJsonRows(jsonText)
      if (typeof parsed === "string") {
        setJsonError(parsed)
        return
      }
      setDraft(parsed.map(toEditable))
    }
    onTabChange(next)
  }

  function submit() {
    if (tab === "json") {
      const parsed = parseJsonRows(jsonText)
      if (typeof parsed === "string") return setJsonError(parsed)
      setJsonError(null)
      return save.mutate(parsed)
    }
    const { wire, problems } = toWire(draft)
    setLocalProblems(problems)
    if (Object.keys(problems).length) {
      toast.error("Fix the highlighted fields first")
      return
    }
    save.mutate(wire)
  }

  function update(index: number, patch: Partial<EditableRow>) {
    setDraft(draft.map((row, position) => (position === index ? { ...row, ...patch } : row)))
    setLocalProblems((problems) => {
      const next = { ...problems }
      for (const field of Object.keys(patch)) delete next[`${index}.${fieldName(field)}`]
      return next
    })
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={tab} onValueChange={(value) => switchTab(value as "table" | "json")}>
          <TabsList>
            <TabsTrigger value="table">
              <Table2 /> Table
            </TabsTrigger>
            <TabsTrigger value="json">
              <FileJson /> JSON
            </TabsTrigger>
          </TabsList>
        </Tabs>
        <p className="text-sm text-muted-foreground">
          Saving replaces the whole table as one new version. Earlier versions never change.
        </p>
      </div>

      {save.error && (
        <ProblemSummary error={save.error} tableLevel={tableLevel} rowCount={apiProblems.length - tableLevel.length} />
      )}

      {tab === "table" ? (
        <Card className="overflow-hidden p-0">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead className="w-10 pl-4">#</TableHead>
                <TableHead className="min-w-36">Code</TableHead>
                <TableHead className="min-w-48">Service</TableHead>
                <TableHead className="w-36">Unit price ($)</TableHead>
                <TableHead className="w-52">Rule</TableHead>
                <TableHead className="min-w-48">Quantity hint</TableHead>
                <TableHead className="w-12" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {draft.map((row, index) => (
                <EditorRow
                  key={row.key}
                  row={row}
                  index={index}
                  problems={cellProblems}
                  onChange={(patch) => update(index, patch)}
                  onRemove={() => setDraft(draft.filter((_, position) => position !== index))}
                />
              ))}
            </TableBody>
          </Table>
          <div className="border-t p-2">
            <Button variant="ghost" size="sm" onClick={() => setDraft([...draft, blankRow()])}>
              <Plus /> Add row
            </Button>
          </div>
        </Card>
      ) : (
        <div className="grid gap-2">
          <Textarea
            value={jsonText}
            onChange={(event) => setJsonText(event.target.value)}
            className="min-h-96 font-mono text-xs leading-relaxed"
            spellCheck={false}
            aria-invalid={Boolean(jsonError)}
          />
          {jsonError && <p className="text-sm text-destructive">{jsonError}</p>}
          <p className="text-xs text-muted-foreground">
            Edit any field here, including settings for rule types the table view does not know.
          </p>
        </div>
      )}

      <div className="fixed inset-x-0 bottom-0 z-20 border-t bg-background/85 backdrop-blur-md animate-in slide-in-from-bottom-4">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3">
          <span className="flex items-center gap-2 text-sm text-muted-foreground">
            {dirty || tab === "json" ? (
              <>
                <span className="size-2 rounded-full bg-warning" /> Unsaved changes
              </>
            ) : (
              "No changes yet"
            )}
            {tab === "table" && <span className="hidden sm:inline">· {draft.length} row(s)</span>}
          </span>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={onDone} disabled={save.isPending}>
              <Undo2 /> Discard
            </Button>
            <Button onClick={submit} disabled={save.isPending}>
              {save.isPending ? <Spinner /> : <Save />}
              Save
            </Button>
          </div>
        </div>
      </div>
    </>
  )
}

function EditorRow({
  row,
  index,
  problems,
  onChange,
  onRemove,
}: {
  row: EditableRow
  index: number
  problems: Record<string, string>
  onChange: (patch: Partial<EditableRow>) => void
  onRemove: () => void
}) {
  const problem = (field: string) => problems[`${index}.${field}`]
  const rowProblem = problem("row")
  const unknownRule = !(KNOWN_RULES as readonly string[]).includes(row.rule)
  const extraProblems = Object.entries(problems)
    .filter(([key]) => key.startsWith(`${index}.`))
    .map(([key, message]) => [key.slice(String(index).length + 1), message] as const)
    .filter(([field]) => !["code", "name", "unit_price", "rule", "free_units", "quantity_hint", "row"].includes(field))

  return (
    <TableRow className={cn("align-top", (rowProblem || extraProblems.length > 0) && "bg-destructive/5")}>
      <TableCell className="pt-4 pl-4 text-xs text-muted-foreground tabular-nums">{index + 1}</TableCell>
      <TableCell>
        <CellInput value={row.code} onChange={(code) => onChange({ code })} error={problem("code")} mono placeholder="CODE" />
      </TableCell>
      <TableCell>
        <CellInput value={row.name} onChange={(name) => onChange({ name })} error={problem("name")} placeholder="Service name" />
        {extraProblems.map(([field, message]) => (
          <p key={field} className="mt-1 text-xs text-destructive">
            {field}: {message}
          </p>
        ))}
      </TableCell>
      <TableCell>
        <CellInput
          value={row.price}
          onChange={(price) => onChange({ price })}
          error={problem("unit_price")}
          inputMode="decimal"
          placeholder="0.00"
          className="text-right tabular-nums"
        />
      </TableCell>
      <TableCell>
        <div className="flex gap-2">
          <Select value={row.rule} onValueChange={(rule) => onChange({ rule })}>
            <SelectTrigger className={cn("w-full", problem("rule") && "border-destructive")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="per_unit">Per unit</SelectItem>
              <SelectItem value="per_unit_after_free">Free units first</SelectItem>
              {unknownRule && <SelectItem value={row.rule}>{row.rule}</SelectItem>}
            </SelectContent>
          </Select>
          {row.rule === "per_unit_after_free" && (
            <Tooltip>
              <TooltipTrigger asChild>
                <div className="w-16 shrink-0 animate-in fade-in zoom-in-95">
                  <Input
                    value={row.freeUnits}
                    onChange={(event) => onChange({ freeUnits: event.target.value })}
                    inputMode="numeric"
                    placeholder="0"
                    aria-label="Free units"
                    aria-invalid={Boolean(problem("free_units"))}
                    className="text-center tabular-nums"
                  />
                </div>
              </TooltipTrigger>
              <TooltipContent>Free units: the first N cost nothing</TooltipContent>
            </Tooltip>
          )}
        </div>
        {(problem("rule") || problem("free_units")) && (
          <p className="mt-1 text-xs text-destructive">{problem("rule") ?? problem("free_units")}</p>
        )}
      </TableCell>
      <TableCell>
        <CellInput
          value={row.hint}
          onChange={(hint) => onChange({ hint })}
          error={problem("quantity_hint")}
          placeholder="e.g. Per return"
        />
      </TableCell>
      <TableCell className="pr-3">
        <Button variant="ghost" size="icon" className="size-9 text-muted-foreground hover:text-destructive" onClick={onRemove}>
          <Trash2 className="size-4" />
          <span className="sr-only">Remove row {index + 1}</span>
        </Button>
      </TableCell>
    </TableRow>
  )
}

function CellInput({
  value,
  onChange,
  error,
  mono,
  className,
  ...props
}: {
  value: string
  onChange: (value: string) => void
  error?: string
  mono?: boolean
} & Omit<React.ComponentProps<typeof Input>, "value" | "onChange">) {
  return (
    <div>
      <Input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={Boolean(error)}
        className={cn(mono && "font-mono text-xs", className)}
        {...props}
      />
      {error && <p className="mt-1 text-xs text-destructive animate-in fade-in">{error}</p>}
    </div>
  )
}

function ProblemSummary({
  error,
  tableLevel,
  rowCount,
}: {
  error: Error
  tableLevel: FieldProblem[]
  rowCount: number
}) {
  return (
    <Alert variant="destructive" className="animate-in fade-in slide-in-from-top-1">
      <AlertTriangle />
      <AlertTitle>{error instanceof ApiError ? error.detail : error.message}</AlertTitle>
      <AlertDescription>
        {rowCount > 0 && <p>Problems in rows are highlighted below.</p>}
        {tableLevel.map((problem) => (
          <p key={problem.path}>
            {problem.path}: {problem.message}
          </p>
        ))}
      </AlertDescription>
    </Alert>
  )
}

// ------------------------------------------------------------------ import

function ImportDialog({
  open,
  onOpenChange,
  onLoad,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onLoad: (rows: FeeTableRow[]) => void
}) {
  const [text, setText] = useState("")
  const [error, setError] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  async function readFile(file: File) {
    setText(await file.text())
    setError(null)
  }

  function load() {
    const parsed = parseJsonRows(text)
    if (typeof parsed === "string") return setError(parsed)
    onLoad(parsed)
    onOpenChange(false)
    setText("")
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Import a fee table</DialogTitle>
          <DialogDescription>
            Paste JSON or choose a file: a list of rows, {'{"rows": [...]}'}, or a firm file like
            data/firms/northbeam.json. It opens in the editor; nothing is saved until you press Save.
          </DialogDescription>
        </DialogHeader>
        <div
          className="grid gap-2"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault()
            const file = event.dataTransfer.files[0]
            if (file) void readFile(file)
          }}
        >
          <Textarea
            value={text}
            onChange={(event) => {
              setText(event.target.value)
              setError(null)
            }}
            placeholder='[{"code": "...", "name": "...", "unit_price": 10000, "rule": "per_unit"}]'
            className="min-h-64 font-mono text-xs"
            spellCheck={false}
            aria-invalid={Boolean(error)}
          />
          {error && <p className="text-sm text-destructive">{error}</p>}
          <input
            ref={fileInput}
            type="file"
            accept="application/json,.json"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void readFile(file)
              event.target.value = ""
            }}
          />
        </div>
        <DialogFooter className="gap-2 sm:justify-between">
          <Button variant="outline" onClick={() => fileInput.current?.click()}>
            <Upload /> Choose file
          </Button>
          <Button onClick={load} disabled={!text.trim()}>
            Open in editor
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ guard against losing edits

function UnsavedChangesGuard({ when }: { when: boolean }) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => when && currentLocation.pathname !== nextLocation.pathname)

  useEffect(() => {
    if (!when) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [when])

  return (
    <AlertDialog open={blocker.state === "blocked"}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Leave without saving?</AlertDialogTitle>
          <AlertDialogDescription>Your changes to the fee table will be lost.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel onClick={() => blocker.reset?.()}>Keep editing</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => blocker.proceed?.()}>
            Discard changes
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

// ------------------------------------------------------------------ helpers

function parseJsonRows(text: string): FeeTableRow[] | string {
  let json: unknown
  try {
    json = JSON.parse(text)
  } catch (error) {
    return `Not valid JSON: ${(error as Error).message}`
  }
  return extractRows(json) ?? 'Expected a list of rows, {"rows": [...]}, or a file with "fee_table"'
}

function fieldName(editorField: string): string {
  return ({ price: "unit_price", freeUnits: "free_units", hint: "quantity_hint" } as Record<string, string>)[editorField] ?? editorField
}
