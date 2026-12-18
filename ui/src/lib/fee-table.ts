// Turning fee table rows into editable form state and back, and reading the API's error paths.

import type { FeeTableRow, FieldProblem } from "@/lib/api"
import { centsToInput, parseDollars } from "@/lib/money"

// Rules the editor offers in its dropdown. The API is the authority: a rule it adds later
// still round-trips (it shows as-is, and the JSON tab edits anything).
export const KNOWN_RULES = ["per_unit", "per_unit_after_free"] as const

const CORE_FIELDS = new Set(["code", "name", "unit_price", "rule", "quantity_hint", "free_units"])

export type EditableRow = {
  key: string
  code: string
  name: string
  price: string // dollars as typed, e.g. "900.00"
  rule: string
  freeUnits: string
  hint: string
  extra: Record<string, unknown> // settings of rules this editor does not know
}

let nextKey = 0
const newKey = () => `row-${++nextKey}`

export function toEditable(row: FeeTableRow): EditableRow {
  const extra = Object.fromEntries(Object.entries(row).filter(([key]) => !CORE_FIELDS.has(key)))
  return {
    key: newKey(),
    code: row.code ?? "",
    name: row.name ?? "",
    price: typeof row.unit_price === "number" ? centsToInput(row.unit_price) : String(row.unit_price ?? ""),
    rule: row.rule ?? "per_unit",
    freeUnits: row.free_units === undefined ? "" : String(row.free_units),
    hint: row.quantity_hint ?? "",
    extra,
  }
}

export function blankRow(): EditableRow {
  return { key: newKey(), code: "", name: "", price: "", rule: "per_unit", freeUnits: "", hint: "", extra: {} }
}

export type LocalProblems = Record<string, string> // "index.field" -> message

// Shape checks only (so obviously wrong input never leaves the browser). Every real rule is
// enforced by the API, which reports anything else with an exact path.
export function toWire(rows: EditableRow[]): { wire: FeeTableRow[]; problems: LocalProblems } {
  const problems: LocalProblems = {}
  const wire = rows.map((row, index) => {
    const cents = parseDollars(row.price)
    if (cents === null) problems[`${index}.unit_price`] = "Enter an amount like 900 or 900.50"
    const result: FeeTableRow = {
      code: row.code,
      name: row.name,
      unit_price: cents ?? (row.price as unknown as number),
      rule: row.rule,
      ...row.extra,
    }
    if (row.rule === "per_unit_after_free") {
      if (!/^\d+$/.test(row.freeUnits.trim())) {
        problems[`${index}.free_units`] = "Enter a whole number, 0 or more"
      }
      result.free_units = Number(row.freeUnits)
    }
    if (row.hint.trim()) result.quantity_hint = row.hint
    return result
  })
  return { wire, problems }
}

// "rows[3].free_units" -> { index: 3, field: "free_units" }; table-level paths -> index null.
export function locate(problem: FieldProblem): { index: number | null; field: string } {
  const match = /^rows\[(\d+)\](?:\.(.+))?$/.exec(problem.path)
  if (!match) return { index: null, field: problem.path }
  return { index: Number(match[1]), field: match[2] ?? "row" }
}

// Accepts what people paste: a list of rows, {"rows": [...]}, or a firm file
// ({"name", "contact_email", "fee_table": [...]}, like data/firms/*.json).
export function extractRows(json: unknown): FeeTableRow[] | null {
  if (Array.isArray(json)) return json as FeeTableRow[]
  if (json && typeof json === "object") {
    const object = json as Record<string, unknown>
    if (Array.isArray(object.rows)) return object.rows as FeeTableRow[]
    if (Array.isArray(object.fee_table)) return object.fee_table as FeeTableRow[]
  }
  return null
}

export function describeRule(row: Pick<FeeTableRow, "rule" | "free_units">): string {
  if (row.rule === "per_unit") return "Per unit"
  if (row.rule === "per_unit_after_free") {
    return row.free_units ? `First ${row.free_units} free` : "Per unit"
  }
  return row.rule
}
