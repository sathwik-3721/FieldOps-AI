/** IndexedDB queue of visits recorded offline. One record per visit, keyed by visit_id. */
import type { SyncOutcome, VisitResult } from "../lib/types";

export interface QueuedFields {
  site_id: string;
  site_name: string;
  asset_id: string;
  asset_name: string;
  fault_summary: string;
  work_performed: string;
  part: { item_id: string; name: string; quantity: number } | null;
}

export interface QueuedVisit {
  visit_id: string;
  /** Sent with every sync of this visit, so a retry or replay can never create a second work order. */
  idempotency_key: string;
  created_at: number;
  fields: QueuedFields;
  /** Compressed JPEG, base64. Uploaded once (with its own stable key) before the visit itself. */
  photo: string | null;
  photo_key: string;
  photo_id: string | null;
  status: "queued" | "synced" | "failed";
  attempts: number;
  last_error: string | null;
  outcome: SyncOutcome | null;
  result: VisitResult | null;
  /** Outcome of the latest manual "send again" (F8 check). */
  resend: { at: number; outcome: SyncOutcome; status_code: number } | null;
}

const DB_NAME = "fieldops";
const STORE = "visits";

let dbp: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  dbp ??= new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "visit_id" });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  return dbp;
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode);
    const req = fn(t.objectStore(STORE));
    t.oncomplete = () => resolve(req.result);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error);
  });
}

export const putVisit = (v: QueuedVisit) => tx("readwrite", (s) => s.put(v)).then(() => undefined);
export const deleteVisit = (id: string) => tx("readwrite", (s) => s.delete(id)).then(() => undefined);
export const allVisits = () =>
  tx<QueuedVisit[]>("readonly", (s) => s.getAll()).then((xs) => xs.sort((a, b) => a.created_at - b.created_at));
