import { ArrowRight, Check, Circle, Table2 } from "lucide-react"
import { Link } from "react-router"

import { CopyButton } from "@/components/copy-button"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useFeeTable, useFirmProfile } from "@/hooks/use-firm-data"
import { formatCents } from "@/lib/money"

export function OverviewPage() {
  const profile = useFirmProfile()
  const feeTable = useFeeTable()

  if (profile.isError) return <QueryError error={profile.error} onRetry={profile.refetch} />

  const firm = profile.data
  const rows = feeTable.data?.rows ?? []
  const prices = rows.map((row) => row.unit_price).filter((price) => typeof price === "number")

  return (
    <div className="grid animate-in gap-6 duration-300 fade-in">
      <div>
        {firm ? (
          <h1 className="text-2xl font-semibold tracking-tight">{firm.name}</h1>
        ) : (
          <Skeleton className="h-8 w-56" />
        )}
        <div className="mt-1 text-sm text-muted-foreground">
          {firm ? firm.contact_email : <Skeleton className="mt-2 h-4 w-40" />}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle>Firm</CardTitle>
            <CardDescription>What the API knows about the firm behind this key.</CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="grid gap-3 text-sm sm:grid-cols-[10rem_1fr]">
              <dt className="text-muted-foreground">Firm id</dt>
              <dd className="flex min-w-0 items-center gap-1">
                {firm ? (
                  <>
                    <code className="truncate font-mono text-xs">{firm.id}</code>
                    <CopyButton value={firm.id} label="Copy firm id" />
                  </>
                ) : (
                  <Skeleton className="h-4 w-72" />
                )}
              </dd>
              <dt className="text-muted-foreground">Signed up</dt>
              <dd>
                {firm ? new Date(firm.created_at).toLocaleString() : <Skeleton className="h-4 w-40" />}
              </dd>
              <dt className="text-muted-foreground">Fee table</dt>
              <dd>
                {firm ? (
                  firm.fee_table_version ? (
                    <Badge variant="secondary">version {firm.fee_table_version}</Badge>
                  ) : (
                    <Badge variant="outline">none yet</Badge>
                  )
                ) : (
                  <Skeleton className="h-5 w-20" />
                )}
              </dd>
            </dl>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Fee table</CardTitle>
            <CardDescription>Services and prices used for every proposal.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            {feeTable.isPending ? (
              <Skeleton className="h-16 w-full" />
            ) : (
              <div className="grid grid-cols-2 gap-3">
                <Stat label="Services" value={String(rows.length)} />
                <Stat
                  label="Price range"
                  value={
                    prices.length
                      ? `${formatCents(Math.min(...prices))} – ${formatCents(Math.max(...prices))}`
                      : "—"
                  }
                  small
                />
              </div>
            )}
            <Button asChild variant="outline" className="w-full">
              <Link to="/fee-table">
                <Table2 /> {rows.length ? "Open fee table" : "Add a fee table"}
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Getting to a proposal</CardTitle>
          <CardDescription>The path every firm takes; later steps arrive with the API.</CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="grid gap-3 sm:grid-cols-4">
            <Step done label="Sign up" />
            <Step done={Boolean(firm?.fee_table_version)} label="Upload a fee table" to="/fee-table" />
            <Step label="Turn a transcript into a proposal" soon />
            <Step label="Review and send" soon />
          </ol>
        </CardContent>
      </Card>
    </div>
  )
}

function Stat({ label, value, small }: { label: string; value: string; small?: boolean }) {
  return (
    <div className="rounded-lg border bg-muted/30 p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={small ? "mt-1 text-sm font-medium tabular-nums" : "mt-1 text-2xl font-semibold tabular-nums"}>
        {value}
      </p>
    </div>
  )
}

function Step({ label, done, soon, to }: { label: string; done?: boolean; soon?: boolean; to?: string }) {
  const body = (
    <span className="flex items-start gap-2.5">
      {done ? (
        <span className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-success text-white">
          <Check className="size-3" />
        </span>
      ) : (
        <Circle className="mt-0.5 size-5 shrink-0 text-muted-foreground/50" />
      )}
      <span className={soon ? "text-muted-foreground" : ""}>
        {label}
        {soon && <span className="ml-1.5 text-xs text-muted-foreground">(soon)</span>}
      </span>
    </span>
  )
  return (
    <li className="rounded-lg border p-3 text-sm">
      {to && !done ? (
        <Link to={to} className="group flex items-center justify-between gap-2">
          {body}
          <ArrowRight className="size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
        </Link>
      ) : (
        body
      )}
    </li>
  )
}
