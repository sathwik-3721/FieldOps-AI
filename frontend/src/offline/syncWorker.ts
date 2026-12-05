/** Sends queued offline visits when there is signal: upload each photo (its own stable idempotency key),
 *  then POST every ready visit to /api/sync/batch. The server runs the same idempotent visit path as
 *  POST /api/visits, so retries and replays can never create a second work order or reserve twice.
 *  Triggers: going online, the Simulate-offline switch, saving a visit, and a 15 s timer. */
import { useSyncExternalStore } from "react";
import { api, ApiError, newId } from "../lib/api";
import type { PartStatus, SyncBatchResponse, SyncItemResult, VisitResult } from "../lib/types";
import { allVisits, deleteVisit, putVisit, type QueuedFields, type QueuedVisit } from "./db";
import { isOnline, onNetChange } from "./net";

const RETRY_MS = 15_000;
const BATCH_MAX = 50; // server limit (SyncBatchRequest)

interface Snapshot {
  visits: QueuedVisit[];
  syncing: number; // visits in the batch being sent right now
}

let snap: Snapshot = { visits: [], syncing: 0 };
const listeners = new Set<() => void>();

function set(next: Partial<Snapshot>) {
  snap = { ...snap, ...next };
  listeners.forEach((l) => l());
}

const reload = async () => set({ visits: await allVisits() });

export function useQueue(): Snapshot {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => snap,
  );
}

export async function enqueue(visit_id: string, fields: QueuedFields, photo: string | null): Promise<void> {
  await putVisit({
    visit_id,
    idempotency_key: `offline-visit:${visit_id}`,
    created_at: Date.now(),
    fields,
    photo,
    photo_key: `offline-photo:${visit_id}`,
    photo_id: null,
    status: "queued",
    attempts: 0,
    last_error: null,
    outcome: null,
    result: null,
    resend: null,
  });
  await reload();
  void syncNow();
}

export async function discard(visit_id: string): Promise<void> {
  await deleteVisit(visit_id);
  await reload();
}

function batchItem(v: QueuedVisit) {
  const f = v.fields;
  return {
    idempotency_key: v.idempotency_key,
    visit: {
      visit_id: v.visit_id,
      site_id: f.site_id,
      asset_id: f.asset_id,
      fault_summary: f.fault_summary,
      work_performed: f.work_performed,
      part: f.part ? { item_id: f.part.item_id, quantity: f.part.quantity } : null,
    },
    photo_id: v.photo_id,
    spoken_asset: f.asset_name,
    spoken_fault: f.fault_summary,
    spoken_part: f.part?.name ?? null,
  };
}

const detailOf = (body: Record<string, unknown>) =>
  typeof body.detail === "string" ? body.detail : "The server did not accept this visit.";

function apply(v: QueuedVisit, r: SyncItemResult): QueuedVisit {
  switch (r.outcome) {
    case "created":
    case "replayed":
      return { ...v, status: "synced", outcome: r.outcome, result: r.body as unknown as VisitResult, last_error: null };
    case "conflict":
    case "invalid":
      return { ...v, status: "failed", outcome: r.outcome, last_error: detailOf(r.body) };
    default: // "error": e.g. the photo check is unavailable; keep it queued and retry
      return { ...v, attempts: v.attempts + 1, last_error: detailOf(r.body) };
  }
}

/** Upload a queued photo once. Returns false if the visit can't be sent yet. */
async function uploadPhoto(v: QueuedVisit): Promise<QueuedVisit | null> {
  if (!v.photo || v.photo_id) return v;
  try {
    const r = await api<{ photo_id: string }>("technician", "/api/photos", {
      body: { visit_id: v.visit_id, image_base64: v.photo, mime_type: "image/jpeg" },
      idempotencyKey: v.photo_key,
    });
    const next = { ...v, photo_id: r.photo_id };
    await putVisit(next);
    return next;
  } catch (e) {
    if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
      await putVisit({ ...v, status: "failed", last_error: `Photo was rejected: ${e.message}` });
    }
    return null; // offline or server trouble: try again later
  }
}

let running = false;

export async function syncNow(): Promise<void> {
  if (running || !isOnline()) return;
  running = true;
  try {
    const queued = (await allVisits()).filter((v) => v.status === "queued").slice(0, BATCH_MAX);
    if (queued.length === 0) return;
    set({ syncing: queued.length });

    const ready: QueuedVisit[] = [];
    for (const v of queued) {
      const up = await uploadPhoto(v);
      if (up) ready.push(up);
    }
    if (ready.length > 0) {
      try {
        const res = await api<SyncBatchResponse>("technician", "/api/sync/batch", {
          body: { items: ready.map(batchItem) },
          idempotencyKey: newId(),
        });
        const byKey = new Map(res.results.map((r) => [r.idempotency_key, r]));
        for (const v of ready) {
          const r = byKey.get(v.idempotency_key);
          if (r) await putVisit(apply(v, r));
        }
      } catch (e) {
        // Lost signal mid-request: everything stays queued. If the server did save some of them,
        // the next attempt gets "replayed" back with the original result.
        const msg = e instanceof ApiError ? e.message : "Sync failed";
        for (const v of ready) await putVisit({ ...v, attempts: v.attempts + 1, last_error: msg });
      }
    }
  } finally {
    running = false;
    set({ syncing: 0 });
    await reload();
  }
}

/** Record a supervisor decision made after sync, so the card shows it (and stops polling) from now on. */
export async function updatePartStatus(visit_id: string, status: PartStatus): Promise<void> {
  const v = (await allVisits()).find((x) => x.visit_id === visit_id);
  if (!v?.result?.part_request || v.result.part_request.status === status) return;
  await putVisit({ ...v, result: { ...v.result, part_request: { ...v.result.part_request, status } } });
  await reload();
}

/** Demo/F8: send an already-synced visit again with the same key. Expected outcome: "replayed". */
export async function resend(visit_id: string): Promise<void> {
  const v = (await allVisits()).find((x) => x.visit_id === visit_id);
  if (!v || v.status !== "synced") return;
  const res = await api<SyncBatchResponse>("technician", "/api/sync/batch", {
    body: { items: [batchItem(v)] },
    idempotencyKey: newId(),
  });
  const r = res.results[0];
  await putVisit({ ...v, resend: { at: Date.now(), outcome: r.outcome, status_code: r.status_code } });
  await reload();
}

export function startSyncWorker(): () => void {
  void reload().then(syncNow);
  const off = onNetChange(() => void syncNow());
  const timer = window.setInterval(() => void syncNow(), RETRY_MS);
  return () => {
    off();
    window.clearInterval(timer);
  };
}
