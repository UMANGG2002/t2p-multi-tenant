import { AlertTriangle, RefreshCw } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/lib/api"

export function QueryError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const apiError = error instanceof ApiError ? error : null
  const title =
    apiError?.status === 401
      ? "This firm's API key is no longer accepted"
      : apiError?.code === "unreachable"
        ? "Cannot reach the API"
        : "Something went wrong"

  return (
    <Alert variant="destructive" className="animate-in fade-in">
      <AlertTriangle />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="flex flex-wrap items-center gap-3">
        <span>
          {apiError?.status === 401
            ? "It may have been revoked, or the database was reset. Forget this firm and connect again."
            : (apiError?.detail ?? String(error))}
        </span>
        {onRetry && (
          <Button size="sm" variant="outline" onClick={onRetry}>
            <RefreshCw /> Retry
          </Button>
        )}
      </AlertDescription>
    </Alert>
  )
}
