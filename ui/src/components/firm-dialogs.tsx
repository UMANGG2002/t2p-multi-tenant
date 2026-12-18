import { useMutation, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, Download, Eye, EyeOff, KeyRound } from "lucide-react"
import { useId, useState, type FormEvent, type ReactNode } from "react"
import { toast } from "sonner"

import { CopyButton } from "@/components/copy-button"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Spinner } from "@/components/ui/spinner"
import { ApiError, api, type FieldProblem, type SignUpResult } from "@/lib/api"
import { firmsStore } from "@/lib/firms"

type DialogProps = { open: boolean; onOpenChange: (open: boolean) => void }

// ------------------------------------------------------------------ sign up

export function SignUpDialog({ open, onOpenChange }: DialogProps) {
  const queryClient = useQueryClient()
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [created, setCreated] = useState<SignUpResult | null>(null)

  const signUp = useMutation({
    mutationFn: () => api.signUp(name, email),
    onSuccess: (result) => {
      // Saved now so the key can never be lost, but not switched to until the user has seen
      // the credentials: switching would replace the page this dialog lives on.
      firmsStore.add(
        {
          id: result.id,
          name: result.name,
          apiKey: result.api_key,
          webhookSecret: result.webhook_secret,
          addedAt: new Date().toISOString(),
        },
        { activate: false },
      )
      setCreated(result)
    },
  })

  function close(next: boolean) {
    onOpenChange(next)
    if (!next && created) {
      firmsStore.activate(created.id)
      queryClient.invalidateQueries()
    }
    if (!next) {
      setTimeout(() => {
        setName("")
        setEmail("")
        setCreated(null)
        signUp.reset()
      }, 200) // after the closing animation
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    signUp.mutate()
  }

  const errors = fieldErrors(signUp.error)

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent
        className="sm:max-w-lg"
        // While credentials are on screen, only "Done" (or Escape) closes the dialog.
        onInteractOutside={(event) => created && event.preventDefault()}
      >
        {created ? (
          <CredentialsStep result={created} onDone={() => close(false)} />
        ) : (
          <form onSubmit={submit} className="grid gap-5" noValidate>
            <DialogHeader>
              <DialogTitle>Sign up a firm</DialogTitle>
              <DialogDescription>
                Creates the firm and returns its API key and webhook secret. They are shown only
                once.
              </DialogDescription>
            </DialogHeader>
            <Field label="Firm name" error={errors.name}>
              {(id) => (
                <Input
                  id={id}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="Northbeam CPAs"
                  autoFocus
                  aria-invalid={Boolean(errors.name)}
                />
              )}
            </Field>
            <Field label="Contact email" error={errors.contact_email}>
              {(id) => (
                <Input
                  id={id}
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="partners@firm.example"
                  aria-invalid={Boolean(errors.contact_email)}
                />
              )}
            </Field>
            <GeneralError error={signUp.error} fields={["name", "contact_email"]} />
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => close(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={signUp.isPending || !name || !email}>
                {signUp.isPending && <Spinner />}
                Sign up
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

function CredentialsStep({ result, onDone }: { result: SignUpResult; onDone: () => void }) {
  function download() {
    const blob = new Blob(
      [
        JSON.stringify(
          {
            firm_id: result.id,
            name: result.name,
            api_key: result.api_key,
            webhook_secret: result.webhook_secret,
          },
          null,
          2,
        ),
      ],
      { type: "application/json" },
    )
    const link = document.createElement("a")
    link.href = URL.createObjectURL(blob)
    link.download = `${result.name.replace(/[^\w-]+/g, "-").toLowerCase()}-credentials.json`
    link.click()
    URL.revokeObjectURL(link.href)
  }

  return (
    <div className="grid gap-5">
      <DialogHeader>
        <DialogTitle>{result.name} is ready</DialogTitle>
        <DialogDescription>
          This browser remembers the key so you can keep working. Store both values somewhere
          safe as well: the API cannot show them again.
        </DialogDescription>
      </DialogHeader>
      <Alert>
        <AlertTriangle />
        <AlertTitle>Shown only once</AlertTitle>
        <AlertDescription>
          The API keeps only a hash of the key and an encrypted copy of the secret.
        </AlertDescription>
      </Alert>
      <SecretField label="API key" value={result.api_key} />
      <SecretField label="Webhook secret" value={result.webhook_secret} />
      <DialogFooter className="gap-2 sm:justify-between">
        <Button type="button" variant="outline" onClick={download}>
          <Download /> Download as JSON
        </Button>
        <Button type="button" onClick={onDone}>
          Done
        </Button>
      </DialogFooter>
    </div>
  )
}

function SecretField({ label, value }: { label: string; value: string }) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="grid gap-1.5">
      <Label>{label}</Label>
      <div className="flex items-center gap-1 rounded-md border bg-muted/40 py-1 pr-1 pl-3">
        <code className="min-w-0 flex-1 truncate font-mono text-sm">
          {visible ? value : `${value.slice(0, 10)}${"•".repeat(24)}`}
        </code>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          onClick={() => setVisible((shown) => !shown)}
        >
          {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
          <span className="sr-only">{visible ? "Hide" : "Show"}</span>
        </Button>
        <CopyButton value={value} label={`Copy ${label.toLowerCase()}`} />
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ connect with a key

export function ConnectFirmDialog({ open, onOpenChange }: DialogProps) {
  const queryClient = useQueryClient()
  const [apiKey, setApiKey] = useState("")

  const connect = useMutation({
    mutationFn: () => api.getFirm(apiKey.trim()),
    onSuccess: (firm) => {
      firmsStore.add({
        id: firm.id,
        name: firm.name,
        apiKey: apiKey.trim(),
        addedAt: new Date().toISOString(),
      })
      queryClient.invalidateQueries()
      toast.success(`Connected to ${firm.name}`)
      onOpenChange(false)
      setApiKey("")
      connect.reset()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    connect.mutate()
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={submit} className="grid gap-5">
          <DialogHeader>
            <DialogTitle>Connect with an API key</DialogTitle>
            <DialogDescription>
              For a firm signed up elsewhere, for example by the seed script (keys are in
              .secrets/firms.json).
            </DialogDescription>
          </DialogHeader>
          <Field label="API key" error={connect.error ? connect.error.message : undefined}>
            {(id) => (
              <div className="relative">
                <KeyRound className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id={id}
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  placeholder="t2p_…"
                  className="pl-9 font-mono"
                  autoFocus
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={connect.isError}
                />
              </div>
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={connect.isPending || !apiKey.trim()}>
              {connect.isPending && <Spinner />}
              Connect
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ shared bits

function Field({
  label,
  error,
  children,
}: {
  label: string
  error?: string
  children: (id: string) => ReactNode
}) {
  const id = useId()
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children(id)}
      <p
        className="min-h-4 text-xs text-destructive transition-opacity"
        style={{ opacity: error ? 1 : 0 }}
        aria-live="polite"
      >
        {error ?? " "}
      </p>
    </div>
  )
}

function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError)) return {}
  return Object.fromEntries(error.errors.map((problem: FieldProblem) => [problem.path, problem.message]))
}

function GeneralError({ error, fields }: { error: unknown; fields: string[] }) {
  if (!error) return null
  const apiError = error instanceof ApiError ? error : null
  const unplaced = apiError?.errors.filter((problem) => !fields.includes(problem.path)) ?? []
  if (apiError && apiError.errors.length > 0 && unplaced.length === 0) return null
  return (
    <Alert variant="destructive">
      <AlertTriangle />
      <AlertTitle>{apiError?.detail ?? "Something went wrong"}</AlertTitle>
      {unplaced.length > 0 && (
        <AlertDescription>
          {unplaced.map((problem) => `${problem.path}: ${problem.message}`).join(" · ")}
        </AlertDescription>
      )}
    </Alert>
  )
}
