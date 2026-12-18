import { Building2, Check, ChevronsUpDown, KeyRound, LogOut, Plus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { ConnectFirmDialog, SignUpDialog } from "@/components/firm-dialogs"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { firmsStore, useFirms } from "@/lib/firms"

export function FirmSwitcher() {
  const { firms, active } = useFirms()
  const [signUpOpen, setSignUpOpen] = useState(false)
  const [connectOpen, setConnectOpen] = useState(false)

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" className="h-9 max-w-64 justify-between gap-2">
            <Building2 className="size-4 shrink-0 text-muted-foreground" />
            <span className="truncate">{active?.name ?? "No firm"}</span>
            <ChevronsUpDown className="size-4 shrink-0 opacity-50" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-64">
          {firms.length > 0 && (
            <>
              <DropdownMenuLabel className="text-xs text-muted-foreground">
                Firms in this browser
              </DropdownMenuLabel>
              {firms.map((firm) => (
                <DropdownMenuItem key={firm.id} onClick={() => firmsStore.activate(firm.id)}>
                  <span className="truncate">{firm.name}</span>
                  {firm.id === active?.id && <Check className="ml-auto size-4" />}
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
            </>
          )}
          <DropdownMenuItem onClick={() => setSignUpOpen(true)}>
            <Plus /> Sign up a firm
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => setConnectOpen(true)}>
            <KeyRound /> Connect with API key
          </DropdownMenuItem>
          {active && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onClick={() => {
                  firmsStore.logout()
                  toast(`Logged out of ${active.name}`)
                }}
              >
                <LogOut /> Log out
              </DropdownMenuItem>
              <DropdownMenuItem
                variant="destructive"
                onClick={() => {
                  firmsStore.remove(active.id)
                  toast(`Forgot ${active.name} in this browser`, {
                    description: "The firm still exists in the API.",
                  })
                }}
              >
                <KeyRound /> Forget {active.name}
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <SignUpDialog open={signUpOpen} onOpenChange={setSignUpOpen} />
      <ConnectFirmDialog open={connectOpen} onOpenChange={setConnectOpen} />
    </>
  )
}
