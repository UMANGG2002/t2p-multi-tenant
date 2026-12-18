import { useMutation, useQueryClient } from "@tanstack/react-query"
import { AlertCircle, ChevronRight, FileText, Loader2, Plus, Upload } from "lucide-react"
import { useRef, useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { QueryError } from "@/components/query-error"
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
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { useActiveFirm, useProposals } from "@/hooks/use-firm-data"
import { ApiError, api, type ProposalStatus, type ProposalSummary } from "@/lib/api"
import { formatCents } from "@/lib/money"
import { StatusBadge } from "@/components/proposal-status"

export function ProposalsPage() {
  const [status, setStatus] = useState<ProposalStatus | "all">("all")
  const [createOpen, setCreateOpen] = useState(false)
  const query = useProposals(status === "all" ? undefined : status)
  const items = query.data?.pages.flatMap((page) => page.items) ?? []

  return (
    <div className="grid animate-in gap-6 duration-300 fade-in">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Proposals</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Turn a call transcript into a priced proposal.
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus /> New proposal
        </Button>
      </div>

      <Tabs value={status} onValueChange={(value) => setStatus(value as ProposalStatus | "all")}>
        <TabsList>
          <TabsTrigger value="all">All</TabsTrigger>
          <TabsTrigger value="needs_review">Needs review</TabsTrigger>
          <TabsTrigger value="draft">Draft</TabsTrigger>
        </TabsList>
      </Tabs>

      {query.isError ? (
        <QueryError error={query.error} onRetry={query.refetch} />
      ) : query.isPending ? (
        <ListSkeleton />
      ) : items.length === 0 ? (
        <EmptyList onNew={() => setCreateOpen(true)} filtered={status !== "all"} />
      ) : (
        <>
          <ProposalTable items={items} />
          {query.hasNextPage && (
            <Button
              variant="outline"
              className="justify-self-center"
              onClick={() => query.fetchNextPage()}
              disabled={query.isFetchingNextPage}
            >
              {query.isFetchingNextPage ? <Spinner /> : null}
              Load more
            </Button>
          )}
        </>
      )}

      <CreateProposalDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  )
}

function ProposalTable({ items }: { items: ProposalSummary[] }) {
  const navigate = useNavigate()
  return (
    <Card className="overflow-hidden p-0">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead className="pl-4">Client</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Total</TableHead>
            <TableHead className="hidden sm:table-cell">Services</TableHead>
            <TableHead className="hidden md:table-cell">Created</TableHead>
            <TableHead className="w-10" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow
              key={item.id}
              className="animate-in cursor-pointer fade-in"
              onClick={() => navigate(`/proposals/${item.id}`)}
            >
              <TableCell className="pl-4 font-medium">
                {item.client_name ?? <span className="text-muted-foreground">No client name</span>}
              </TableCell>
              <TableCell>
                <StatusBadge status={item.status} openReviewCount={item.open_review_count} />
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatCents(item.total)}</TableCell>
              <TableCell className="hidden text-muted-foreground sm:table-cell">
                {item.line_count}
              </TableCell>
              <TableCell className="hidden text-muted-foreground md:table-cell">
                {new Date(item.created_at).toLocaleString()}
              </TableCell>
              <TableCell className="pr-3 text-muted-foreground">
                <ChevronRight className="size-4" />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  )
}

function ListSkeleton() {
  return (
    <Card className="gap-0 p-4">
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index} className="flex items-center gap-4 py-3">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-5 w-24" />
          <Skeleton className="h-5 flex-1" />
          <Skeleton className="h-5 w-28" />
        </div>
      ))}
    </Card>
  )
}

function EmptyList({ onNew, filtered }: { onNew: () => void; filtered: boolean }) {
  return (
    <Card>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <FileText />
          </EmptyMedia>
          <EmptyTitle>{filtered ? "Nothing here" : "No proposals yet"}</EmptyTitle>
          <EmptyDescription>
            {filtered
              ? "Switch tabs, or create a proposal from a call transcript."
              : "Paste a call transcript and the services, quantities and prices are worked out automatically."}
          </EmptyDescription>
        </EmptyHeader>
        {!filtered && (
          <EmptyContent className="flex-row justify-center">
            <Button onClick={onNew}>
              <Plus /> New proposal
            </Button>
          </EmptyContent>
        )}
      </Empty>
    </Card>
  )
}

// ------------------------------------------------------------------ create

function CreateProposalDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const firm = useActiveFirm()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [transcript, setTranscript] = useState("")
  const fileInput = useRef<HTMLInputElement>(null)

  const create = useMutation({
    mutationFn: (text: string) => api.createProposal(firm.apiKey, text),
    onSuccess: ({ proposal, created }) => {
      queryClient.invalidateQueries({ queryKey: ["proposals", firm.id] })
      queryClient.setQueryData(["proposal", firm.id, proposal.id], proposal)
      toast[created ? "success" : "info"](
        created ? "Proposal created" : "This transcript is already a proposal",
      )
      onOpenChange(false)
      setTranscript("")
      navigate(`/proposals/${proposal.id}`)
    },
  })

  async function readFile(file: File) {
    setTranscript(await file.text())
  }

  const failureHint =
    create.error instanceof ApiError && "failure_kind" in create.error
      ? (create.error as unknown as { failure_kind?: string }).failure_kind
      : undefined

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) create.reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>New proposal from a transcript</DialogTitle>
          <DialogDescription>
            Paste the call transcript, or choose a file. Services are matched against the
            current fee table; the model call can take a little while.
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
            value={transcript}
            onChange={(event) => setTranscript(event.target.value)}
            placeholder="Advisor: Thanks for joining. Tell me about your situation..."
            className="min-h-64 font-mono text-xs leading-relaxed"
            disabled={create.isPending}
          />
          <input
            ref={fileInput}
            type="file"
            accept="text/plain,.txt"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void readFile(file)
              event.target.value = ""
            }}
          />
        </div>

        {create.error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            <div>
              <p>{create.error instanceof ApiError ? create.error.detail : "Something went wrong."}</p>
              {failureHint && <p className="mt-1 text-xs opacity-80">Reason: {failureHint}</p>}
            </div>
          </div>
        )}

        <DialogFooter className="gap-2 sm:justify-between">
          <Button variant="outline" onClick={() => fileInput.current?.click()} disabled={create.isPending}>
            <Upload /> Choose file
          </Button>
          <Button
            onClick={() => create.mutate(transcript)}
            disabled={!transcript.trim() || create.isPending}
          >
            {create.isPending ? <Loader2 className="animate-spin" /> : null}
            {create.isPending ? "Reading the transcript…" : "Create proposal"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
