import { ArrowRight, Building2, KeyRound, LogIn, Terminal, Trash2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { ConnectFirmDialog, SignUpDialog } from "@/components/firm-dialogs"
import { Button } from "@/components/ui/button"
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { firmsStore, useFirms } from "@/lib/firms"

export function WelcomePage() {
  const { firms } = useFirms()
  const [signUpOpen, setSignUpOpen] = useState(false)
  const [connectOpen, setConnectOpen] = useState(false)

  return (
    <div className="mx-auto max-w-3xl animate-in py-10 duration-500 fade-in slide-in-from-bottom-2">
      <div className="mb-10 text-center">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Transcripts in, priced proposals out
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-muted-foreground">
          Each accounting firm brings its own fee table. Prices always come from that table,
          never from the model, and one firm never sees another firm's data.
        </p>
      </div>

      {firms.length > 0 && (
        <Card className="mb-6 gap-0 overflow-hidden py-0">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead className="pl-4">Firms in this browser</TableHead>
                <TableHead>Added</TableHead>
                <TableHead className="pr-4 text-right">&nbsp;</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {firms.map((firm) => (
                <TableRow key={firm.id}>
                  <TableCell className="pl-4 font-medium">{firm.name}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(firm.addedAt).toLocaleString()}
                  </TableCell>
                  <TableCell className="pr-4">
                    <div className="flex justify-end gap-1">
                      <Button size="sm" variant="outline" onClick={() => firmsStore.activate(firm.id)}>
                        <LogIn /> Log in
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-muted-foreground hover:text-destructive"
                        onClick={() => {
                          firmsStore.remove(firm.id)
                          toast(`Forgot ${firm.name} in this browser`, {
                            description: "The firm still exists in the API.",
                          })
                        }}
                      >
                        <Trash2 />
                        <span className="sr-only">Forget {firm.name}</span>
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <ActionCard
          icon={Building2}
          title="Sign up a firm"
          description="Create a firm and get its API key and webhook secret."
          onClick={() => setSignUpOpen(true)}
        />
        <ActionCard
          icon={KeyRound}
          title="Log in with an API key"
          description="Use a firm that already exists, such as a seeded sample firm."
          onClick={() => setConnectOpen(true)}
        />
      </div>

      <p className="mt-8 flex items-center justify-center gap-2 text-sm text-muted-foreground">
        <Terminal className="size-4" />
        Sample firms: run <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
          uv run python -m t2p.tools.seed
        </code>
        and connect with a key from .secrets/firms.json
      </p>

      <SignUpDialog open={signUpOpen} onOpenChange={setSignUpOpen} />
      <ConnectFirmDialog open={connectOpen} onOpenChange={setConnectOpen} />
    </div>
  )
}

function ActionCard({
  icon: Icon,
  title,
  description,
  onClick,
}: {
  icon: typeof Building2
  title: string
  description: string
  onClick: () => void
}) {
  return (
    <button type="button" onClick={onClick} className="group text-left">
      <Card className="h-full transition-all duration-200 group-hover:-translate-y-0.5 group-hover:border-foreground/20 group-hover:shadow-md group-focus-visible:ring-2 group-focus-visible:ring-ring">
        <CardHeader>
          <span className="mb-3 grid size-10 place-items-center rounded-lg border bg-muted/50">
            <Icon className="size-5" />
          </span>
          <CardTitle className="flex items-center gap-2">
            {title}
            <ArrowRight className="size-4 -translate-x-1 opacity-0 transition-all group-hover:translate-x-0 group-hover:opacity-100" />
          </CardTitle>
          <CardDescription>{description}</CardDescription>
        </CardHeader>
      </Card>
    </button>
  )
}
