import { useQuery } from "@tanstack/react-query"

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

export function ApiStatus() {
  const { isSuccess, isError, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 15_000,
    retry: false,
  })
  const label = isPending ? "Checking API…" : isSuccess ? "API online" : "API unreachable"

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="flex items-center gap-2 rounded-full border px-2.5 py-1 text-xs text-muted-foreground">
          <span className="relative flex size-2">
            {isSuccess && (
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-success opacity-40" />
            )}
            <span
              className={cn(
                "relative inline-flex size-2 rounded-full transition-colors",
                isPending && "bg-muted-foreground/40",
                isSuccess && "bg-success",
                isError && "bg-destructive",
              )}
            />
          </span>
          <span className="hidden sm:inline">{label}</span>
        </span>
      </TooltipTrigger>
      <TooltipContent>
        {isError ? "Start it with: docker compose up -d" : "GET /healthz every 15 seconds"}
      </TooltipContent>
    </Tooltip>
  )
}
