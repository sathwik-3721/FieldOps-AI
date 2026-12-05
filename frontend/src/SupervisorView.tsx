import { useRef, useState } from "react";
import { Ban, Check, CircleAlert, ClipboardList, History, Inbox, ReceiptText } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, ApiError, newId } from "./lib/api";
import type { AuditEntry, Economics, QueueItem, WorkOrder } from "./lib/types";
import { usePoll } from "./lib/usePoll";
import { Field, Tag, Verdict } from "./components/Tag";

const WO_STATUS: Record<string, { text: string; cls: string }> = {
  OPEN: { text: "Open", cls: "border-ink-soft/50 text-ink-soft" },
  AWAITING_APPROVAL: { text: "Awaiting approval", cls: "border-ink text-ink" },
  PARTS_RESERVED: { text: "Parts reserved", cls: "border-go bg-go text-white" },
  REJECTED: { text: "Rejected", cls: "border-stop bg-stop text-white" },
};

const ACTION: Record<string, string> = {
  PHOTO_UPLOADED: "Photo attached",
  VISUAL_FAULT_VERIFIED: "Photo checked",
  WORK_ORDER_CREATED: "Work order created",
  PART_RESERVED: "Part reserved",
  PART_REQUEST_PENDING_APPROVAL: "Part request sent for approval",
  VISUAL_MISMATCH_ESCALATED: "Escalated: photo didn't match",
  PART_REQUEST_APPROVED: "Approved",
  PART_REQUEST_REJECTED: "Rejected",
};

const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export default function SupervisorView() {
  const queue = usePoll(() => api<QueueItem[]>("supervisor", "/api/part-requests?status=PENDING_APPROVAL"));
  const orders = usePoll(() => api<WorkOrder[]>("supervisor", "/api/work-orders?limit=20"));
  const audit = usePoll(() => api<AuditEntry[]>("supervisor", "/api/audit-logs?limit=25"));
  const [costsOpen, setCostsOpen] = useState(false);

  const refreshAll = () => {
    queue.refresh();
    orders.refresh();
    audit.refresh();
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-6">
      <div className="mb-6 flex items-end justify-between gap-4">
        <h2 className="font-sign text-3xl font-bold">Part requests</h2>
        <Button variant="outline" onClick={() => setCostsOpen(true)} className="border-2 border-ink bg-transparent font-bold">
          <ReceiptText aria-hidden />
          AI usage and cost
        </Button>
      </div>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,27rem)_1fr]">
        <section aria-labelledby="queue-h">
          <h3 id="queue-h" className="mb-3 flex items-center gap-2 text-ink-soft">
            <Inbox aria-hidden className="size-4" />
            {queue.data === undefined
              ? "Loading…"
              : queue.data.length === 0
                ? "Nothing waiting for you."
                : `${queue.data.length} waiting for your decision`}
          </h3>
          {queue.data?.length === 0 && (
            <p className="max-w-prose text-ink-soft">
              Requests for controlled parts, large quantities, or photos that don't match the report show up here.
            </p>
          )}
          <div className="space-y-5">
            {queue.data?.map((item) => <DecisionCard key={item.part_request_id} item={item} onDone={refreshAll} />)}
          </div>
        </section>

        <div className="space-y-8">
          <section aria-labelledby="wo-h">
            <h3 id="wo-h" className="mb-2 flex items-center gap-2 font-sign text-xl font-bold">
              <ClipboardList aria-hidden className="size-5" />
              Work orders
            </h3>
            <Card className="gap-0 overflow-x-auto rounded border-concrete-deep bg-white/60 py-0 shadow-none">
              <table className="w-full text-left text-sm">
                <thead className="text-ink-soft">
                  <tr className="border-b border-concrete-deep">
                    <th className="px-3 py-2 font-normal">Work order</th>
                    <th className="px-3 py-2 font-normal">Machine</th>
                    <th className="px-3 py-2 font-normal">Part</th>
                    <th className="px-3 py-2 font-normal">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.data?.map((wo) => {
                    const pr = wo.part_requests[0];
                    const s = WO_STATUS[wo.status] ?? { text: wo.status, cls: "" };
                    return (
                      <tr key={wo.work_order_id} className="border-b border-concrete-deep/60 last:border-0 align-top">
                        <td className="px-3 py-2">
                          <span className="font-sign text-base font-semibold">{wo.work_order_id}</span>
                          <div className="text-ink-soft">
                            {wo.technician.name}, {time(wo.created_at)}
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          {wo.asset.asset_name}
                          <div className="text-ink-soft">{wo.site.site_name}</div>
                        </td>
                        <td className="tabular px-3 py-2">{pr ? `${pr.quantity} × ${pr.item_name}` : "None"}</td>
                        <td className="px-3 py-2">
                          <Badge variant="outline" className={`font-bold ${s.cls}`}>
                            {s.text}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                  {orders.data?.length === 0 && (
                    <tr>
                      <td colSpan={4} className="px-3 py-4 text-ink-soft">
                        No work orders yet. They appear when a technician confirms a visit.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Card>
          </section>

          <section aria-labelledby="audit-h">
            <h3 id="audit-h" className="mb-2 flex items-center gap-2 font-sign text-xl font-bold">
              <History aria-hidden className="size-5" />
              Activity
            </h3>
            <ol className="text-sm">
              {audit.data?.map((a) => (
                <li key={a.audit_id} className="grid grid-cols-[3.5rem_1fr_auto] gap-3 border-b border-concrete-deep/70 py-1.5">
                  <span className="tabular text-ink-soft">{time(a.created_at)}</span>
                  <span>
                    {ACTION[a.action] ?? a.action}
                    <span className="text-ink-soft">
                      {" "}
                      {a.entity_id} by {a.actor_id}
                    </span>
                  </span>
                  <span className="text-ink-soft">{a.audit_id}</span>
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>

      <Sheet open={costsOpen} onOpenChange={setCostsOpen}>
        <SheetContent className="w-full overflow-y-auto bg-concrete sm:max-w-sm">{costsOpen && <CostsDrawer />}</SheetContent>
      </Sheet>
    </div>
  );
}

function DecisionCard({ item, onDone }: { item: QueueItem; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const keys = useRef({ APPROVE: newId(), REJECT: newId() });
  const v = item.verification;
  const short = item.available_qty < item.quantity;

  async function decide(decision: "APPROVE" | "REJECT") {
    setBusy(true);
    setError(null);
    try {
      await api("supervisor", `/api/approvals/${item.part_request_id}/decision`, {
        body: { decision, note },
        idempotencyKey: keys.current[decision],
      });
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The decision didn't go through. Try again.");
      setBusy(false);
    }
  }

  return (
    <Tag asset={item.asset.asset_name} site={`${item.site.site_name}, from ${item.technician.name}`}>
      <dl>
        <Field label="Part">
          <span className="font-sign text-xl font-semibold tabular">
            {item.quantity} × {item.item_name}
          </span>
          <span className={`ml-2 text-sm tabular ${short ? "font-bold text-stop" : "text-ink-soft"}`}>
            {item.available_qty} available
          </span>
        </Field>
        <Field label="Fault">{item.fault_summary}</Field>
        {v && (
          <Field label="Photo">
            <div className="space-y-2">
              {v.photo_data_url && (
                <img src={v.photo_data_url} alt="Technician's fault photo" className="max-h-56 w-full rounded object-cover" />
              )}
              <Verdict match={v.voice_visual_match} confidence={v.confidence} />
              <p className="text-sm">{v.visual_observation}</p>
            </div>
          </Field>
        )}
        {item.escalation_reason && (
          <Field label="Why you">
            <span className="font-bold text-stop">{item.escalation_reason}</span>
          </Field>
        )}
      </dl>
      <div className="mt-3 space-y-1">
        <Label htmlFor={`note-${item.part_request_id}`} className="font-normal text-ink-soft">
          Note for the technician (optional)
        </Label>
        <Input
          id={`note-${item.part_request_id}`}
          value={note}
          onChange={(e) => {
            setNote(e.target.value);
            keys.current = { APPROVE: newId(), REJECT: newId() }; // new payload, new key
          }}
          className="h-11 rounded border-tag-edge bg-white/70 text-base md:text-base"
        />
      </div>
      {error && (
        <Alert variant="destructive" role="alert" className="mt-2 py-2">
          <CircleAlert aria-hidden />
          <AlertDescription className="font-bold">{error}</AlertDescription>
        </Alert>
      )}
      <div className="mt-3 flex gap-2">
        <Button
          onClick={() => decide("APPROVE")}
          disabled={busy || short}
          className="h-12 flex-1 rounded-lg font-sign text-xl font-bold hover:bg-act-deep [&_svg:not([class*='size-'])]:size-5"
        >
          <Check aria-hidden />
          Approve and reserve
        </Button>
        <Button
          variant="outline"
          onClick={() => decide("REJECT")}
          disabled={busy}
          className="h-12 rounded-lg border-2 border-stop bg-transparent px-4 font-sign text-xl font-bold text-stop hover:bg-stop/10 hover:text-stop [&_svg:not([class*='size-'])]:size-5"
        >
          <Ban aria-hidden />
          Reject
        </Button>
      </div>
    </Tag>
  );
}

function CostsDrawer() {
  const econ = usePoll(() => api<Economics>("supervisor", "/api/metrics/economics"), 5000);
  const e = econ.data;
  const usd = (n: number, d = 4) => `$${n.toFixed(d)}`;
  return (
    <>
      <SheetHeader className="p-6 pb-0">
        <SheetTitle className="font-sign text-2xl font-bold">AI usage and cost</SheetTitle>
        <SheetDescription className="text-ink-soft">Updates every few seconds.</SheetDescription>
      </SheetHeader>
      <div className="px-6 pb-6">
        {!e ? (
          <p className="mt-2 text-ink-soft">Loading…</p>
        ) : (
          <dl className="mt-2 space-y-4">
            <Stat label="Cost per conversation" value={usd(e.avg_cost_per_session_usd)} />
            <Stat label="Total cost so far" value={usd(e.total_cost_usd)} />
            <Stat label="Conversations" value={String(e.sessions)} />
            <Stat label="Work orders created" value={String(e.visits_submitted)} />
            <Stat label="Technician time saved" value={`${e.estimated_minutes_saved} min`} />
            <Stat label="Value of time saved" value={usd(e.estimated_labor_value_saved_usd, 2)} />
            <div className="border-t border-concrete-deep pt-3 text-sm text-ink-soft">
              <p className="tabular">
                Tokens: {e.tokens.audio_input.toLocaleString()} audio, {e.tokens.text_image_input.toLocaleString()} text
                and image, {e.tokens.output.toLocaleString()} output.
              </p>
              <p className="mt-2">
                Model {e.assumptions.model}. {e.assumptions.note}
              </p>
            </div>
          </dl>
        )}
      </div>
    </>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-sm text-ink-soft">{label}</dt>
      <dd className="font-sign text-3xl font-bold tabular">{value}</dd>
    </div>
  );
}
