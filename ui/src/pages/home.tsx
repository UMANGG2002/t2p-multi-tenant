import { useFirms } from "@/lib/firms"
import { OverviewPage } from "@/pages/overview"
import { WelcomePage } from "@/pages/welcome"

export function HomePage() {
  const { active } = useFirms()
  // key: a different firm gets a fresh page, never the previous firm's state.
  return active ? <OverviewPage key={active.id} /> : <WelcomePage />
}
