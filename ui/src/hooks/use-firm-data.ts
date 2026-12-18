import { useInfiniteQuery, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { useFirms } from "@/lib/firms"

// Every query key includes the firm id, so switching firms never shows another firm's data,
// even for a moment from the cache.

export function useActiveFirm() {
  const { active } = useFirms()
  if (!active) throw new Error("useActiveFirm needs an active firm")
  return active
}

export function useFirmProfile() {
  const firm = useActiveFirm()
  return useQuery({ queryKey: ["firm", firm.id], queryFn: () => api.getFirm(firm.apiKey) })
}

export function useFeeTable(version?: number) {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["fee-table", firm.id, version ?? "current"],
    queryFn: () => api.getFeeTable(firm.apiKey, version),
  })
}

export function useProposals(status?: import("@/lib/api").ProposalStatus) {
  const firm = useActiveFirm()
  return useInfiniteQuery({
    queryKey: ["proposals", firm.id, status ?? "all"],
    queryFn: ({ pageParam }) => api.listProposals(firm.apiKey, { status, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
}

export function useProposal(id: string) {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["proposal", firm.id, id],
    queryFn: () => api.getProposal(firm.apiKey, id),
  })
}

export function useProposalDocument(id: string, format: "markdown" | "html") {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["proposal-document", firm.id, id, format],
    queryFn: () => api.getDocument(firm.apiKey, id, format),
  })
}

export function useImports() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["imports", firm.id],
    queryFn: () => api.listImports(firm.apiKey),
    // Keep the list moving while anything is still running.
    refetchInterval: (query) =>
      query.state.data?.items.some((batch) => batch.status === "running") ? 2000 : false,
  })
}

export function useImport(id: string) {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["import", firm.id, id],
    queryFn: () => api.getImport(firm.apiKey, id),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1500 : false),
  })
}

export function useSummaryReport() {
  const firm = useActiveFirm()
  return useQuery({
    queryKey: ["report-summary", firm.id],
    queryFn: () => api.reportSummary(firm.apiKey),
  })
}
