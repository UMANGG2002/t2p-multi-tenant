// Typed client for the T2P API. Every call goes through the Vite proxy at /api.
// Errors are always ApiError, built from the API's problem+json body.

export type FieldProblem = { path: string; message: string; code: string }

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: string
  readonly errors: FieldProblem[]

  constructor(status: number, code: string, detail: string, errors: FieldProblem[] = []) {
    super(detail)
    this.name = "ApiError"
    this.status = status
    this.code = code
    this.detail = detail
    this.errors = errors
  }
}

export type Firm = {
  id: string
  name: string
  contact_email: string
  created_at: string
  fee_table_version: number | null
}

export type SignUpResult = Firm & { api_key: string; webhook_secret: string; notice: string }

// A row in the brief's flat format. Rule settings (free_units, and any a future rule adds)
// sit next to the other fields, so unknown keys are kept as they are.
export type FeeTableRow = {
  code: string
  name: string
  unit_price: number
  rule: string
  quantity_hint?: string
  free_units?: number
  [setting: string]: unknown
}

export type FeeTable = {
  version: number | null
  content_hash: string | null
  created_at: string | null
  rows: FeeTableRow[]
}

export type ReplaceFeeTableResult = FeeTable & { changed: boolean }

export type ProposalStatus = "draft" | "needs_review"

export type ProposalLine = {
  id: string
  code: string
  name: string
  quantity: number
  unit_price: number
  pricing: Record<string, unknown> & { rule: string }
  pricing_note: string
  line_total: number
  evidence: string | null
  source: "extracted" | "added"
}

export type ReviewItem = {
  id: string
  kind: string
  reason: string
  evidence: string
  status: "open" | "resolved"
  resolution_note: string | null
  resolved_at: string | null
}

export type Proposal = {
  id: string
  status: ProposalStatus
  client_name: string | null
  total: number
  open_review_count: number
  fee_table_version: number
  revision: number
  created_at: string
  updated_at: string
  lines: ProposalLine[]
  review_items: ReviewItem[]
  transcript: string
  extraction: {
    model: string
    prompt_version: string
    output_mode: string
    attempts: number
    latency_ms: number
    input_tokens: number | null
    output_tokens: number | null
    model_output: unknown
  }
}

export type ProposalSummary = {
  id: string
  status: ProposalStatus
  client_name: string | null
  total: number
  line_count: number
  open_review_count: number
  fee_table_version: number
  created_at: string
  updated_at: string
}

export type ProposalPage = { items: ProposalSummary[]; next_cursor: string | null }

export type ImportState = "queued" | "working" | "done" | "skipped" | "failed"

export type ImportItem = {
  id: string
  position: number
  reference: string | null
  state: ImportState
  outcome: string | null
  reason: string | null
  proposal_id: string | null
  attempts: number
  forced: boolean
  can_be_retried: boolean
  can_be_forced: boolean
  updated_at: string
}

export type ImportCounts = {
  queued: number
  working: number
  done: number
  skipped: number
  failed: number
  total: number
  finished: number
}

export type ImportSummary = {
  created: number
  skipped_as_duplicate: number
  failed: number
  pending: number
}

export type ImportBatch = {
  id: string
  label: string
  status: "running" | "finished"
  summary: ImportSummary
  counts: ImportCounts
  created_at: string
  items: ImportItem[]
}

export type SummaryReport = {
  count_by_status: Record<string, number>
  total_proposals: number
  needed_review: number
  needed_review_share: number | null
  total_quoted_value: number
  by_month: { month: string; proposal_count: number; quoted_value: number }[]
}

// ---- the firm's own evaluation: cases scored against its own catalogue, every run stored

export type EvalTag = "golden" | "adversarial" | "ambiguous" | "edge_case" | "negative"
export type EvalSource = "golden" | "generated" | "custom"
export type EvalRunKind = "deterministic" | "llm_judge"
export type EvalRunStatus = "running" | "finished" | "failed" | "interrupted"
export type EvalOutcome = "pass" | "fail" | "error"
export type EvalClassification = "accepted" | "needs_case_fix" | "needs_code_fix"
export type EvalInboxStatus = "none" | "open" | "resolved"

export type MappingEntry = {
  service: string
  label: string
  unit: string
  custom: boolean
  suggested_code: string | null
  chosen_code: string | null
  offered: boolean
}
export type UnmappedRow = {
  code: string
  name: string
  quantity_hint: string | null
  suggested_service: string | null
}
export type MappingView = {
  fee_table_version: number
  status: "needs_approval" | "approved"
  entries: MappingEntry[]
  unmapped_rows: UnmappedRow[]
  carried_from: number | null
  approved_at: string | null
  suggestion_error: string | null
}

export type ResolvedLine = {
  service: string | null
  code: string
  quantity: number
  line_total: number | null
  evidence: string | null
}
export type CaseDefinition = {
  expected_line_items: { service: string; quantity: number }[]
  expected_review_items: { about: string }[]
  forbidden_services: string[]
  max_line_items?: number | null
}
export type ResolvedCase = {
  name: string
  tag: EvalTag
  source: EvalSource
  description: string | null
  transcript: string
  definition: CaseDefinition
  expected_lines: ResolvedLine[]
  expected_total: number
  expected_reviews: string[]
  unoffered_services: string[]
  forbidden_services: string[]
  version: number
  edited_at: string | null
  generated_by: string | null
}

export type ReviewOutcome = {
  about: string
  raised: boolean
  covered_by: number | null
  why: string
}
export type JudgeLineVerdict = {
  code: string
  quantity: number
  evidence: string | null
  supported: boolean
  judge_reason: string
  judge_failed: boolean
}
export type JudgeReviewVerdict = {
  reason: string
  evidence: string
  supported: boolean
  judge_reason: string
  judge_failed: boolean
}
export type EvalMissKind =
  | "error"
  | "missing_line"
  | "wrong_quantity"
  | "extra_line"
  | "forbidden_line"
  | "too_many_lines"
  | "total"
  | "missing_review"
  | "judge_disputed"
export type EvalMiss = { kind: EvalMissKind; description: string; code: string | null }

export type CaseResult = {
  name: string
  tag: EvalTag
  source: EvalSource
  case_version: number
  transcript: string
  expected_lines: ResolvedLine[]
  actual_lines: ResolvedLine[]
  raised_reviews: { reason: string; evidence: string }[]
  expected_reviews: string[]
  expected_total: number
  actual_total: number
  precision: number | null
  recall: number | null
  quantities_match: boolean
  total_matches: boolean
  forbidden_hit: boolean
  review_outcomes: ReviewOutcome[]
  reviews_all_raised: boolean
  is_perfect: boolean
  error: string | null
  misses: EvalMiss[]
  judge_verdicts: JudgeLineVerdict[]
  judge_review_verdicts: JudgeReviewVerdict[]
  duration_ms: number | null
}

export type RunResult = {
  position: number
  outcome: EvalOutcome
  classification: EvalClassification | null
  inbox_status: EvalInboxStatus
  note: string | null
  triaged_at: string | null
  case: CaseResult
}

export type RunSummary = {
  id: string
  kind: EvalRunKind
  kind_label: string
  status: EvalRunStatus
  label: string | null
  model: string
  prompt_version: string | null
  judge_version: string | null
  code_version: string | null
  fee_table_version: number | null
  mapping_fingerprint: string | null
  case_count: number
  completed: number
  passed: number
  failed: number
  errored: number
  metrics: Record<string, number | null>
  error: string | null
  created_at: string
  finished_at: string | null
  duration_ms: number | null
}
export type RunDetail = RunSummary & { results: RunResult[]; pending_cases: string[] }

export type MetricFormat = "percent" | "count" | "cents" | "ms" | "ratio"
export type MetricDefinition = {
  key: string
  label: string
  applies_to: EvalRunKind[]
  format: MetricFormat
  better: "higher" | "lower" | "neutral"
  definition: string
  formula: string
  headline: boolean
}

export type EvalOverview = { inbox_open: number; running_runs: string[] }

export type InboxItem = {
  run_id: string
  run_kind: EvalRunKind
  run_kind_label: string
  run_model: string
  run_label: string | null
  run_created_at: string
  result: RunResult
}

export type TriageChange = {
  classification?: EvalClassification | null
  inbox_status?: "open" | "resolved"
  note?: string
}

export type SampleFeeTableResult = {
  version: number
  rows: FeeTableRow[]
  mapping_approved: boolean
}

export type LineEdits = {
  change?: { line_id: string; quantity: number }[]
  remove?: string[]
  add?: { code: string; quantity: number }[]
  expected_revision?: number
}

const BASE = "/api"

async function fetchApi(
  method: string,
  path: string,
  { body, apiKey }: { body?: unknown; apiKey?: string } = {},
): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" }
  if (body !== undefined) headers["Content-Type"] = "application/json"
  if (apiKey) headers.Authorization = `Bearer ${apiKey}`

  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, "unreachable", "Cannot reach the T2P API. Is it running on port 8000?")
  }
  if (response.status === 502 || response.status === 504) {
    throw new ApiError(response.status, "unreachable", "The T2P API is not responding.")
  }
  return response
}

async function request<T>(
  method: string,
  path: string,
  init: { body?: unknown; apiKey?: string } = {},
): Promise<T> {
  const response = await fetchApi(method, path, init)
  const text = await response.text()
  const data: unknown = text ? safeJson(text) : null
  if (response.ok) return data as T

  const problem = (data ?? {}) as Partial<{ code: string; detail: string; errors: FieldProblem[] }>
  throw new ApiError(
    response.status,
    problem.code ?? "error",
    problem.detail ?? `Request failed (${response.status})`,
    problem.errors ?? [],
  )
}

// Multipart upload (a .zip or many files). The browser sets the multipart boundary itself.
async function upload<T>(path: string, apiKey: string, form: FormData): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { Accept: "application/json", Authorization: `Bearer ${apiKey}` },
      body: form,
    })
  } catch {
    throw new ApiError(0, "unreachable", "Cannot reach the T2P API. Is it running on port 8000?")
  }
  const text = await response.text()
  const data: unknown = text ? safeJson(text) : null
  if (response.ok) return data as T
  const problem = (data ?? {}) as Partial<{ code: string; detail: string; errors: FieldProblem[] }>
  throw new ApiError(
    response.status,
    problem.code ?? "error",
    problem.detail ?? `Upload failed (${response.status})`,
    problem.errors ?? [],
  )
}

// Like request(), but also reports the HTTP status on success: POST /proposals returns 200
// for "this transcript is already a proposal" and 201 for a newly created one.
async function requestWithStatus<T>(
  method: string,
  path: string,
  init: { body?: unknown; apiKey?: string } = {},
): Promise<{ data: T; status: number }> {
  const response = await fetchApi(method, path, init)
  const text = await response.text()
  const data: unknown = text ? safeJson(text) : null
  if (response.ok) return { data: data as T, status: response.status }

  const problem = (data ?? {}) as Partial<{
    code: string
    detail: string
    errors: FieldProblem[]
    failure_kind?: string
  }>
  throw new ApiError(
    response.status,
    problem.code ?? "error",
    problem.detail ?? `Request failed (${response.status})`,
    problem.errors ?? [],
  )
}

async function requestText(
  method: string,
  path: string,
  init: { apiKey?: string } = {},
): Promise<string> {
  const response = await fetchApi(method, path, init)
  const text = await response.text()
  if (response.ok) return text
  throw new ApiError(response.status, "error", `Request failed (${response.status})`)
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export const api = {
  health: () => request<{ status: string }>("GET", "/healthz"),

  signUp: (name: string, contactEmail: string) =>
    request<SignUpResult>("POST", "/firms", { body: { name, contact_email: contactEmail } }),

  getFirm: (apiKey: string) => request<Firm>("GET", "/firm", { apiKey }),

  getFeeTable: (apiKey: string, version?: number) =>
    request<FeeTable>("GET", version ? `/fee-table?version=${version}` : "/fee-table", { apiKey }),

  replaceFeeTable: (apiKey: string, rows: unknown) =>
    request<ReplaceFeeTableResult>("PUT", "/fee-table", { apiKey, body: rows }),

  // created: false means this transcript was already a proposal (the API returned it, 200).
  createProposal: async (apiKey: string, transcript: string) => {
    const { data, status } = await requestWithStatus<Proposal>("POST", "/proposals", {
      apiKey,
      body: { transcript },
    })
    return { proposal: data, created: status === 201 }
  },

  listProposals: (
    apiKey: string,
    params: { status?: ProposalStatus; cursor?: string; limit?: number } = {},
  ) => {
    const query = new URLSearchParams()
    if (params.status) query.set("status", params.status)
    if (params.cursor) query.set("cursor", params.cursor)
    query.set("limit", String(params.limit ?? 20))
    return request<ProposalPage>("GET", `/proposals?${query}`, { apiKey })
  },

  getProposal: (apiKey: string, id: string) => request<Proposal>("GET", `/proposals/${id}`, { apiKey }),

  editLines: (apiKey: string, id: string, edits: LineEdits) =>
    request<Proposal>("PATCH", `/proposals/${id}/line_items`, { apiKey, body: edits }),

  resolveReviewItem: (
    apiKey: string,
    proposalId: string,
    itemId: string,
    note: string,
    expectedRevision?: number,
  ) =>
    request<Proposal>("POST", `/proposals/${proposalId}/review_items/${itemId}/resolve`, {
      apiKey,
      body: { note, expected_revision: expectedRevision },
    }),

  createImport: (
    apiKey: string,
    label: string,
    transcripts: { transcript: string; reference?: string }[],
  ) => request<ImportBatch>("POST", "/imports", { apiKey, body: { label, transcripts } }),

  uploadImport: (apiKey: string, label: string, files: { file: Blob; name: string }[]) => {
    const form = new FormData()
    if (label.trim()) form.append("label", label.trim())
    for (const { file, name } of files) form.append("files", file, name)
    return upload<ImportBatch>("/imports", apiKey, form)
  },

  reportSummary: (apiKey: string) => request<SummaryReport>("GET", "/reports/summary", { apiKey }),

  // ---- evaluations
  getMapping: (apiKey: string) => request<MappingView>("GET", "/evals/mapping", { apiKey }),
  saveMapping: (apiKey: string, entries: { service: string; code: string | null }[]) =>
    request<MappingView>("PUT", "/evals/mapping", { apiKey, body: { entries } }),
  suggestMapping: (apiKey: string) =>
    request<MappingView>("POST", "/evals/mapping/suggest", { apiKey }),
  addEvalServices: (
    apiKey: string,
    rows: { code: string; label?: string; unit?: string; key?: string }[],
  ) => request<MappingView>("POST", "/evals/services", { apiKey, body: { rows } }),
  removeEvalService: (apiKey: string, key: string) =>
    request<MappingView>("POST", "/evals/services/remove", { apiKey, body: { key } }),

  listEvalCases: (apiKey: string) => request<ResolvedCase[]>("GET", "/evals/cases", { apiKey }),
  putEvalCase: (
    apiKey: string,
    body: {
      name: string
      definition: CaseDefinition
      tag?: EvalTag
      description?: string | null
      transcript?: string
    },
  ) => request<ResolvedCase>("PUT", "/evals/cases", { apiKey, body }),
  createEvalCase: (
    apiKey: string,
    body: {
      name: string
      tag: EvalTag
      description?: string | null
      transcript: string
      definition: CaseDefinition
    },
  ) => request<ResolvedCase>("POST", "/evals/cases", { apiKey, body }),
  // A golden case goes back to the shared version; a case of your own is deleted (null).
  revertEvalCase: (apiKey: string, name: string) =>
    request<ResolvedCase | null>("POST", "/evals/cases/revert", { apiKey, body: { name } }),
  generateEvalCases: (apiKey: string, body: { count: number; tags: EvalTag[]; guidance?: string }) =>
    request<ResolvedCase[]>("POST", "/evals/cases/generate", { apiKey, body }),

  listEvalMetrics: (apiKey: string) =>
    request<MetricDefinition[]>("GET", "/evals/metrics", { apiKey }),
  getEvalOverview: (apiKey: string) =>
    request<EvalOverview>("GET", "/evals/overview", { apiKey }),

  startEvalRun: (
    apiKey: string,
    body: {
      kind: EvalRunKind
      cases?: string[] | null
      tags?: EvalTag[] | null
      label?: string | null
    },
  ) => request<RunSummary>("POST", "/evals/runs", { apiKey, body }),
  listEvalRuns: (apiKey: string, params: { kind?: EvalRunKind; limit?: number } = {}) => {
    const query = new URLSearchParams()
    if (params.kind) query.set("kind", params.kind)
    query.set("limit", String(params.limit ?? 100))
    return request<RunSummary[]>("GET", `/evals/runs?${query}`, { apiKey })
  },
  getEvalRun: (apiKey: string, id: string) =>
    request<RunDetail>("GET", `/evals/runs/${id}`, { apiKey }),
  deleteEvalRun: (apiKey: string, id: string) =>
    request<null>("DELETE", `/evals/runs/${id}`, { apiKey }),
  resumeEvalRun: (apiKey: string, id: string) =>
    request<RunSummary>("POST", `/evals/runs/${id}/resume`, { apiKey }),
  // Returns a NEW run holding just that case.
  rerunEvalCase: (apiKey: string, runId: string, position: number) =>
    request<RunSummary>("POST", `/evals/runs/${runId}/cases/${position}/rerun`, { apiKey }),
  triageEvalCase: (apiKey: string, runId: string, position: number, change: TriageChange) =>
    request<RunDetail>("POST", `/evals/runs/${runId}/cases/${position}/classify`, {
      apiKey,
      body: change,
    }),
  getEvalInbox: (apiKey: string, status: "open" | "resolved" | "all" = "open") =>
    request<InboxItem[]>("GET", `/evals/inbox?status=${status}`, { apiKey }),

  sampleFeeTable: (apiKey: string) =>
    request<SampleFeeTableResult>("POST", "/evals/sample-fee-table", { apiKey }),

  listImports: (apiKey: string) =>
    request<{ items: ImportBatch[] }>("GET", "/imports?limit=50", { apiKey }),

  getImport: (apiKey: string, id: string) => request<ImportBatch>("GET", `/imports/${id}`, { apiKey }),

  retryImportItem: (apiKey: string, batchId: string, itemId: string, force: boolean) =>
    request<ImportItem>("POST", `/imports/${batchId}/items/${itemId}/retry`, {
      apiKey,
      body: { force },
    }),

  getDocument: (apiKey: string, id: string, format: "markdown" | "html" = "markdown") =>
    requestText("GET", `/proposals/${id}/document?format=${format}`, { apiKey }),
}
