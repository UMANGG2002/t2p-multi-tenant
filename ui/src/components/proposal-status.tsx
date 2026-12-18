import { AlertTriangle, CheckCircle2 } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import type { ProposalStatus } from "@/lib/api"

export function StatusBadge({
  status,
  openReviewCount,
}: {
  status: ProposalStatus
  openReviewCount: number
}) {
  if (status === "needs_review") {
    return (
      <Badge variant="outline" className="gap-1 border-warning/40 bg-warning/10 text-warning-foreground">
        <AlertTriangle className="size-3" />
        Needs review {openReviewCount > 0 && `(${openReviewCount})`}
      </Badge>
    )
  }
  return (
    <Badge variant="secondary" className="gap-1">
      <CheckCircle2 className="size-3" />
      Draft
    </Badge>
  )
}
