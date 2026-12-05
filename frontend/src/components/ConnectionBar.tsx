import { RefreshCw, Wifi, WifiOff } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { setSimulatedOffline, useNet } from "../offline/net";
import { useQueue } from "../offline/syncWorker";

/** Connection pill plus the demo switch that cuts this tab off from the server. */
export function ConnectionBar() {
  const { online, simulated } = useNet();
  const { visits, syncing } = useQueue();
  const waiting = visits.filter((v) => v.status === "queued").length;

  const pill =
    syncing > 0
      ? { label: `Sending ${syncing}`, cls: "bg-act", Icon: RefreshCw, spin: true }
      : online
        ? { label: "Online", cls: "bg-go", Icon: Wifi, spin: false }
        : { label: waiting > 0 ? `Offline, ${waiting} saved` : "Offline", cls: "bg-stop", Icon: WifiOff, spin: false };

  return (
    <div className="flex items-center justify-between gap-3 px-4 pb-1 text-sm">
      <Badge role="status" className={`rounded-full px-2.5 py-0.5 text-sm font-bold text-white ${pill.cls}`}>
        <pill.Icon aria-hidden className={pill.spin ? "animate-spin motion-reduce:animate-none" : ""} />
        {pill.label}
      </Badge>
      <div className="flex items-center gap-2">
        <Label htmlFor="simulate-offline" className="font-normal text-ink-soft">
          Simulate offline
        </Label>
        <Switch
          id="simulate-offline"
          checked={simulated}
          onCheckedChange={setSimulatedOffline}
          className="data-[state=checked]:bg-stop"
        />
      </div>
    </div>
  );
}
