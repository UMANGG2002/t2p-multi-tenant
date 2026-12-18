// Money is integer US cents everywhere. These helpers never go through floating point,
// so "900.10" is exactly 90010 cents and back.

export function formatCents(cents: number): string {
  const negative = cents < 0
  const absolute = Math.abs(cents)
  const dollars = Math.floor(absolute / 100)
  const remainder = String(absolute % 100).padStart(2, "0")
  return `${negative ? "-" : ""}$${dollars.toLocaleString("en-US")}.${remainder}`
}

export function centsToInput(cents: number): string {
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`
}

// "900", "900.5", "900.50", "$1,200.00" -> cents. Returns null for anything else.
export function parseDollars(input: string): number | null {
  const cleaned = input.trim().replace(/^\$/, "").replaceAll(",", "")
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned)
  if (!match) return null
  const [, whole, fraction = ""] = match
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"))
}
