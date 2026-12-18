import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Code2,
  Copy,
  FileCode,
  FileText,
  Minus,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import { useNavigate, useParams } from "react-router"
import { toast } from "sonner"

import { StatusBadge } from "@/components/proposal-status"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { useProposal, useProposalDocument, useActiveFirm } from "@/hooks/use-firm-data"
import { ApiError, api, type Proposal, type ProposalLine, type ReviewItem } from "@/lib/api"
import { formatCents } from "@/lib/money"

export function ProposalDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const proposal = useProposal(id!)

  if (proposal.isError) return <QueryError error={proposal.error} onRetry={proposal.refetch} />
  if (proposal.isPending) return <DetailSkeleton />

  return (
    <div className="grid animate-in gap-6 pb-10 duration-300 fade-in">
      <Button
        variant="ghost"
        size="sm"
        className="w-fit text-muted-foreground"
        onClick={() => navigate("/proposals")}
      >
        <ArrowLeft /> All proposals
      </Button>

      <Header proposal={proposal.data} />

      {proposal.data.review_items.length > 0 && <ReviewItems proposal={proposal.data} />}

      <LinesSection proposal={proposal.data} />

      <DocumentPreview proposalId={proposal.data.id} />
    </div>
  )
}

function Header({ proposal }: { proposal: Proposal }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="flex flex-wrap items-center gap-3 text-2xl font-semibold tracking-tight">
          {proposal.client_name ?? "No client name"}
          <StatusBadge status={proposal.status} openReviewCount={proposal.open_review_count} />
        </h1>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <span>Created {new Date(proposal.created_at).toLocaleString()}</span>
          <span className="text-border">·</span>
          <Badge variant="outline" className="font-normal">
            Fee table v{proposal.fee_table_version}
          </Badge>
          <span className="text-border">·</span>
          <span className="font-mono text-xs">{proposal.extraction.model}</span>
        </p>
      </div>
      <div className="text-right">
        <p className="text-xs text-muted-foreground uppercase tracking-wide">Total</p>
        <p className="text-2xl font-semibold tabular-nums">{formatCents(proposal.total)}</p>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ review items

function ReviewItems({ proposal }: { proposal: Proposal }) {
  const open = proposal.review_items.filter((item) => item.status === "open")
  const resolved = proposal.review_items.filter((item) => item.status === "resolved")

  return (
    <Card className="border-warning/30 bg-warning/5 p-4">
      <div className="mb-3 flex items-center gap-2 font-medium">
        <AlertTriangle className="size-4 text-warning-foreground" />
        Review items {open.length > 0 && `(${open.length} open)`}
      </div>
      <div className="grid gap-3">
        {open.map((item) => (
          <ReviewItemRow key={item.id} proposal={proposal} item={item} />
        ))}
        {resolved.map((item) => (
          <div key={item.id} className="rounded-md border bg-background p-3 text-sm opacity-70">
            <div className="flex items-center gap-2">
              <Check className="size-3.5 text-muted-foreground" />
              <span className="font-medium">{item.reason}</span>
            </div>
            {item.resolution_note && (
              <p className="mt-1 pl-5.5 text-muted-foreground">{item.resolution_note}</p>
            )}
          </div>
        ))}
      </div>
    </Card>
  )
}

function ReviewItemRow({ proposal, item }: { proposal: Proposal; item: ReviewItem }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const [note, setNote] = useState("")

  const resolve = useMutation({
    mutationFn: (note: string) =>
      api.resolveReviewItem(firm.apiKey, proposal.id, item.id, note, proposal.revision),
    onSuccess: (updated) => {
      queryClient.setQueryData(["proposal", firm.id, proposal.id], updated)
      toast.success("Review item resolved")
      setNote("")
    },
    onError: (error) => reportConflict(error, queryClient, firm.id, proposal.id),
  })

  return (
    <div className="rounded-md border bg-background p-3">
      <p className="font-medium">{item.reason}</p>
      {item.evidence && <p className="mt-1 text-sm text-muted-foreground italic">“{item.evidence}”</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Input
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder="What did you decide? (required)"
          className="flex-1"
          onKeyDown={(event) => {
            if (event.key === "Enter" && note.trim()) resolve.mutate(note.trim())
          }}
        />
        <Button
          size="sm"
          variant="outline"
          onClick={() => resolve.mutate(note.trim())}
          disabled={!note.trim() || resolve.isPending}
        >
          {resolve.isPending ? <Spinner /> : <Check />}
          Resolve
        </Button>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ lines

function LinesSection({ proposal }: { proposal: Proposal }) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const [addOpen, setAddOpen] = useState(false)
  const [addCode, setAddCode] = useState("")
  const [addQuantity, setAddQuantity] = useState("1")

  function onUpdated(updated: Proposal) {
    queryClient.setQueryData(["proposal", firm.id, proposal.id], updated)
  }

  const removeLine = useMutation({
    mutationFn: (lineId: string) =>
      api.editLines(firm.apiKey, proposal.id, { remove: [lineId], expected_revision: proposal.revision }),
    onSuccess: onUpdated,
    onError: (error) => reportConflict(error, queryClient, firm.id, proposal.id),
  })

  const addLine = useMutation({
    mutationFn: () =>
      api.editLines(firm.apiKey, proposal.id, {
        add: [{ code: addCode.trim(), quantity: Number(addQuantity) }],
        expected_revision: proposal.revision,
      }),
    onSuccess: (updated) => {
      onUpdated(updated)
      setAddOpen(false)
      setAddCode("")
      setAddQuantity("1")
      toast.success(`Added ${addCode.trim()}`)
    },
    onError: (error) => reportConflict(error, queryClient, firm.id, proposal.id),
  })

  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-medium">Services</h2>
        <Button size="sm" variant="outline" onClick={() => setAddOpen((value) => !value)}>
          <Plus /> Add service
        </Button>
      </div>

      {addOpen && (
        <Card className="flex flex-wrap items-end gap-2 p-3 animate-in fade-in slide-in-from-top-1">
          <div className="grid gap-1">
            <label className="text-xs text-muted-foreground">Service code</label>
            <Input
              value={addCode}
              onChange={(event) => setAddCode(event.target.value)}
              placeholder="e.g. BOOKKEEPING_MONTHLY"
              className="w-56 font-mono text-xs"
            />
          </div>
          <div className="grid gap-1">
            <label className="text-xs text-muted-foreground">Quantity</label>
            <Input
              value={addQuantity}
              onChange={(event) => setAddQuantity(event.target.value)}
              inputMode="numeric"
              className="w-24"
            />
          </div>
          <Button size="sm" onClick={() => addLine.mutate()} disabled={!addCode.trim() || addLine.isPending}>
            {addLine.isPending ? <Spinner /> : <Plus />}
            Add
          </Button>
          {addLine.error instanceof ApiError && (
            <p className="w-full text-sm text-destructive">{addLine.error.detail}</p>
          )}
        </Card>
      )}

      {proposal.lines.length === 0 ? (
        <Card className="p-6 text-center text-sm text-muted-foreground">No services on this proposal.</Card>
      ) : (
        <Card className="overflow-hidden p-0">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead className="pl-4">Service</TableHead>
                <TableHead className="w-32">Quantity</TableHead>
                <TableHead className="text-right">Unit price</TableHead>
                <TableHead>Pricing</TableHead>
                <TableHead className="text-right">Amount</TableHead>
                <TableHead className="w-10" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {proposal.lines.map((line) => (
                <LineRow
                  key={line.id}
                  proposal={proposal}
                  line={line}
                  onRemove={() => removeLine.mutate(line.id)}
                  removing={removeLine.isPending && removeLine.variables === line.id}
                />
              ))}
            </TableBody>
          </Table>
          <div className="flex items-center justify-end gap-3 border-t p-3 text-sm">
            <span className="text-muted-foreground">Total</span>
            <span className="text-base font-semibold tabular-nums">{formatCents(proposal.total)}</span>
          </div>
        </Card>
      )}
    </div>
  )
}

function LineRow({
  proposal,
  line,
  onRemove,
  removing,
}: {
  proposal: Proposal
  line: ProposalLine
  onRemove: () => void
  removing: boolean
}) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const [quantity, setQuantity] = useState(String(line.quantity))

  const changeQuantity = useMutation({
    mutationFn: (value: number) =>
      api.editLines(firm.apiKey, proposal.id, {
        change: [{ line_id: line.id, quantity: value }],
        expected_revision: proposal.revision,
      }),
    onSuccess: (updated) => queryClient.setQueryData(["proposal", firm.id, proposal.id], updated),
    onError: (error) => {
      setQuantity(String(line.quantity))
      reportConflict(error, queryClient, firm.id, proposal.id)
    },
  })

  function commit() {
    const value = Number(quantity)
    if (!Number.isInteger(value) || value < 1) {
      setQuantity(String(line.quantity))
      return
    }
    if (value !== line.quantity) changeQuantity.mutate(value)
  }

  return (
    <TableRow className="animate-in fade-in">
      <TableCell className="pl-4">
        <p className="font-medium">{line.name}</p>
        <p className="text-xs text-muted-foreground">
          <code className="rounded bg-muted px-1 py-0.5 font-mono">{line.code}</code>
          {line.source === "added" && (
            <Badge variant="outline" className="ml-2 font-normal">
              added
            </Badge>
          )}
        </p>
        {line.evidence && <p className="mt-1 text-xs text-muted-foreground italic">“{line.evidence}”</p>}
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="icon"
            className="size-7 shrink-0"
            onClick={() => {
              const value = Math.max(1, line.quantity - 1)
              setQuantity(String(value))
              changeQuantity.mutate(value)
            }}
            disabled={changeQuantity.isPending || line.quantity <= 1}
          >
            <Minus className="size-3" />
          </Button>
          <Input
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => event.key === "Enter" && commit()}
            inputMode="numeric"
            className="h-7 w-14 text-center tabular-nums"
            disabled={changeQuantity.isPending}
          />
          <Button
            variant="outline"
            size="icon"
            className="size-7 shrink-0"
            onClick={() => {
              const value = line.quantity + 1
              setQuantity(String(value))
              changeQuantity.mutate(value)
            }}
            disabled={changeQuantity.isPending}
          >
            <Plus className="size-3" />
          </Button>
        </div>
      </TableCell>
      <TableCell className="text-right tabular-nums text-muted-foreground">
        {formatCents(line.unit_price)}
      </TableCell>
      <TableCell className="text-muted-foreground">{line.pricing_note}</TableCell>
      <TableCell className="text-right font-medium tabular-nums">{formatCents(line.line_total)}</TableCell>
      <TableCell className="pr-3">
        <Button
          variant="ghost"
          size="icon"
          className="size-8 text-muted-foreground hover:text-destructive"
          onClick={onRemove}
          disabled={removing}
        >
          {removing ? <Spinner /> : <Trash2 className="size-4" />}
        </Button>
      </TableCell>
    </TableRow>
  )
}

// ------------------------------------------------------------------ document

function DocumentPreview({ proposalId }: { proposalId: string }) {
  const [format, setFormat] = useState<"markdown" | "html">("html")
  const document = useProposalDocument(proposalId, format)

  async function copy() {
    if (!document.data) return
    await navigator.clipboard.writeText(document.data)
    toast.success("Copied to clipboard")
  }

  function download() {
    if (!document.data) return
    const blob = new Blob([document.data], {
      type: format === "html" ? "text/html" : "text/markdown",
    })
    const url = URL.createObjectURL(blob)
    const link = window.document.createElement("a")
    link.href = url
    link.download = `proposal-${proposalId.slice(0, 8)}.${format === "html" ? "html" : "md"}`
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-medium">Client proposal</h2>
          <p className="text-muted-foreground text-sm">What the client receives. Review items stay internal.</p>
        </div>
        <div className="flex items-center gap-2">
          <Tabs value={format} onValueChange={(value) => setFormat(value as "markdown" | "html")}>
            <TabsList>
              <TabsTrigger value="html">
                <FileCode /> Preview
              </TabsTrigger>
              <TabsTrigger value="markdown">
                <FileText /> Markdown
              </TabsTrigger>
            </TabsList>
          </Tabs>
          <Separator orientation="vertical" className="!h-5" />
          <Button variant="outline" size="sm" onClick={copy} disabled={!document.data}>
            <Copy /> Copy
          </Button>
          <Button variant="outline" size="sm" onClick={download} disabled={!document.data}>
            <Code2 /> Download
          </Button>
        </div>
      </div>

      <Card className="overflow-hidden p-0">
        {document.isError ? (
          <div className="p-4">
            <QueryError error={document.error} onRetry={document.refetch} />
          </div>
        ) : document.isPending ? (
          <div className="p-4">
            <Skeleton className="h-64 w-full" />
          </div>
        ) : format === "html" ? (
          <iframe
            title="Proposal document"
            srcDoc={document.data}
            sandbox=""
            className="h-[56rem] w-full bg-[#ece7dc]"
          />
        ) : (
          <Textarea
            readOnly
            value={document.data}
            className="h-[32rem] resize-none rounded-none border-0 font-mono text-xs leading-relaxed focus-visible:ring-0"
          />
        )}
      </Card>
    </div>
  )
}

function DetailSkeleton() {
  return (
    <div className="grid gap-6">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-32 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

// ------------------------------------------------------------------ helpers

function reportConflict(
  error: unknown,
  queryClient: ReturnType<typeof useQueryClient>,
  firmId: string,
  proposalId: string,
) {
  if (error instanceof ApiError && error.code === "revision_conflict") {
    toast.error("This proposal changed elsewhere", {
      description: "Reloading the latest version.",
      icon: <RefreshCw className="size-4" />,
    })
    queryClient.invalidateQueries({ queryKey: ["proposal", firmId, proposalId] })
    return
  }
  toast.error(error instanceof ApiError ? error.detail : "Something went wrong")
}
