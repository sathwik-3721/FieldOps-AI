import { setSimulatedOffline, useNet } from "../offline/net";
import { useQueue } from "../offline/syncWorker";

/** Connection pill plus the demo switch that cuts this tab off from the server. */
export function ConnectionBar() {
  const { online, simulated } = useNet();
  const { visits, syncing } = useQueue();
  const waiting = visits.filter((v) => v.status === "queued").length;

  const [label, cls] =
    syncing > 0
      ? [`Sending ${syncing}`, "bg-act text-white"]
      : online
        ? ["Online", "bg-go text-white"]
        : [waiting > 0 ? `Offline, ${waiting} saved` : "Offline", "bg-stop text-white"];

  return (
    <div className="flex items-center justify-between gap-3 px-4 pb-1 text-sm">
      <span role="status" className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-bold ${cls}`}>
        <span aria-hidden className="h-2 w-2 rounded-full bg-current" />
        {label}
      </span>
      <label className="flex cursor-pointer items-center gap-2 text-ink-soft">
        Simulate offline
        <input
          type="checkbox"
          role="switch"
          checked={simulated}
          onChange={(e) => setSimulatedOffline(e.target.checked)}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className="relative h-6 w-11 rounded-full bg-concrete-deep transition-colors peer-checked:bg-stop peer-focus-visible:outline peer-focus-visible:outline-3 peer-focus-visible:outline-act after:absolute after:left-0.5 after:top-0.5 after:h-5 after:w-5 after:rounded-full after:bg-white after:transition-transform peer-checked:after:translate-x-5"
        />
      </label>
    </div>
  );
}
