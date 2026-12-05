import { useState } from "react";
import { ApiError } from "../lib/api";
import type { PartStatus } from "../lib/types";
import type { QueuedVisit } from "../offline/db";
import { useNet } from "../offline/net";
import { discard, resend, useQueue } from "../offline/syncWorker";
import { StatusStamp } from "./Tag";

/** Visits recorded offline: waiting, sent (with the server's ids), or refused by the server. */
export function OfflineQueue() {
  const { visits, syncing } = useQueue();
  if (visits.length === 0) return null;
  const waiting = visits.filter((v) => v.status === "queued").length;
  return (
    <section className="space-y-2" aria-label="Visits saved on this phone">
      <h2 className="font-sign text-xl font-bold">
        Saved on this phone
        <span className="ml-2 text-base font-normal text-ink-soft">
          {syncing > 0 ? `Sending ${syncing}…` : waiting > 0 ? `${waiting} waiting for signal` : "All sent"}
        </span>
      </h2>
      <ul className="space-y-2">
        {visits
          .slice()
          .reverse()
          .map((v) => (
            <QueuedTag key={v.visit_id} v={v} sending={syncing > 0 && v.status === "queued"} />
          ))}
      </ul>
    </section>
  );
}

function QueuedTag({ v, sending }: { v: QueuedVisit; sending: boolean }) {
  const { online } = useNet();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const status = v.result?.part_request?.status as PartStatus | undefined;

  async function again() {
    setBusy(true);
    setErr(null);
    try {
      await resend(v.visit_id);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't reach the server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-lg border border-concrete-deep bg-white/60 px-4 py-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-sign text-lg font-bold leading-tight">{v.fields.asset_name}</p>
          <p className="text-sm text-ink-soft">
            {v.fields.site_name}
            {v.fields.part && (
              <>
                , <span className="tabular">{v.fields.part.quantity}</span> × {v.fields.part.name}
              </>
            )}
            {v.photo && ", with photo"}
          </p>
          <p className="mt-1 truncate">{v.fields.fault_summary}</p>
        </div>
        {v.status === "synced" ? (
          status ? (
            <StatusStamp status={status} />
          ) : (
            <span className="stamp shrink-0 text-go">Sent</span>
          )
        ) : v.status === "failed" ? (
          <span className="stamp shrink-0 text-stop">Not accepted</span>
        ) : (
          <span className="stamp shrink-0 text-ink-soft" style={{ borderStyle: "dashed" }}>
            {sending ? "Sending" : "Waiting"}
          </span>
        )}
      </div>

      {v.status === "synced" && v.result && (
        <div className="mt-2 border-t border-concrete-deep pt-2 text-sm">
          <p>
            Work order <span className="font-sign text-base font-semibold">{v.result.work_order_id}</span>
            {v.result.part_request?.escalation_reason && (
              <span className="text-ink-soft">. {v.result.part_request.escalation_reason}</span>
            )}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ink-soft">
            <button onClick={again} disabled={busy || !online} className="font-bold text-act disabled:opacity-40">
              {busy ? "Sending again…" : "Send again"}
            </button>
            {v.resend && (
              <span role="status">
                {v.resend.outcome === "replayed"
                  ? "Server already had it. Nothing was saved or reserved twice."
                  : `Server answered ${v.resend.outcome} (${v.resend.status_code}).`}
              </span>
            )}
            {err && <span className="text-stop">{err}</span>}
          </div>
        </div>
      )}

      {v.status === "failed" && (
        <div className="mt-2 border-t border-concrete-deep pt-2 text-sm">
          <p className="text-stop">{v.last_error}</p>
          <button onClick={() => discard(v.visit_id)} className="mt-1 font-bold text-act">
            Remove from phone
          </button>
        </div>
      )}

      {v.status === "queued" && v.last_error && v.attempts > 0 && (
        <p className="mt-2 text-sm text-ink-soft">Last try didn't go through. Trying again automatically.</p>
      )}
    </li>
  );
}
