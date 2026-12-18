import "@fontsource-variable/inter"
import "./index.css"

import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { Navigate, RouterProvider, createBrowserRouter } from "react-router"

import { AppShell } from "@/components/app-shell"
import { WithFirm } from "@/components/with-firm"
import { ThemeProvider } from "@/components/theme"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ApiError } from "@/lib/api"
import { EvalsPage } from "@/pages/evals"
import { FeeTablePage } from "@/pages/fee-table"
import { HomePage } from "@/pages/home"
import { ImportDetailPage, ImportsPage } from "@/pages/imports"
import { ProposalDetailPage } from "@/pages/proposal-detail"
import { ProposalsPage } from "@/pages/proposals"
import { ReportsPage } from "@/pages/reports"

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      // Retry only what might succeed later: not a refused key or a bad request.
      retry: (failures, error) =>
        failures < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    },
  },
})

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { index: true, element: <HomePage /> },
      {
        path: "fee-table",
        element: <WithFirm>{(firmId) => <FeeTablePage key={firmId} />}</WithFirm>,
      },
      {
        path: "imports",
        element: <WithFirm>{(firmId) => <ImportsPage key={firmId} />}</WithFirm>,
      },
      {
        path: "imports/:id",
        element: <WithFirm>{(firmId) => <ImportDetailPage key={firmId} />}</WithFirm>,
      },
      {
        path: "reports",
        element: <WithFirm>{(firmId) => <ReportsPage key={firmId} />}</WithFirm>,
      },
      {
        path: "evals",
        element: <WithFirm>{(firmId) => <EvalsPage key={firmId} />}</WithFirm>,
      },
      {
        path: "proposals",
        element: <WithFirm>{(firmId) => <ProposalsPage key={firmId} />}</WithFirm>,
      },
      {
        path: "proposals/:id",
        element: <WithFirm>{(firmId) => <ProposalDetailPage key={firmId} />}</WithFirm>,
      },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
])

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delayDuration={300}>
          <RouterProvider router={router} />
          <Toaster position="bottom-right" richColors closeButton />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
