import type { ReactNode } from "react"
import { Navigate } from "react-router"

import { useFirms } from "@/lib/firms"

// Renders its children only when a firm is selected; otherwise goes back to the start page.
export function WithFirm({ children }: { children: (firmId: string) => ReactNode }) {
  const { active } = useFirms()
  return active ? children(active.id) : <Navigate to="/" replace />
}
