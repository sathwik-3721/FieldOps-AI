import { useMemo, useState } from "react";
import { newId } from "../lib/api";
import { compressPhoto } from "../lib/photo";
import { useRefData } from "../offline/refdata";
import { enqueue } from "../offline/syncWorker";

/** Offline mode: no Gemini, so the technician fills in a blank tag by hand. It's saved on the phone and
 *  sent to /api/sync/batch when there's signal; the photo check runs on the server during sync. */
export function QuickForm({ onSaved }: { onSaved: () => void }) {
  const [visitId] = useState(newId); // its own visit: never one the voice session already used
  const ref = useRefData();
  const [siteId, setSiteId] = useState("");
  const [assetId, setAssetId] = useState("");
  const [fault, setFault] = useState("");
  const [work, setWork] = useState("");
  const [itemId, setItemId] = useState("");
  const [qty, setQty] = useState(1);
  const [photo, setPhoto] = useState<{ base64: string; url: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const site = ref?.sites.find((s) => s.site_id === siteId);
  const asset = site?.assets.find((a) => a.asset_id === assetId);
  const item = ref?.inventory.find((i) => i.item_id === itemId);
  const ready = !!site && !!asset && fault.trim().length >= 3 && (!item || qty >= 1);

  const approvalLikely = useMemo(
    () => !!item && (item.requires_approval || qty > item.approval_threshold),
    [item, qty],
  );

  if (!ref) {
    return (
      <p className="rounded border border-concrete-deep bg-white/50 p-3 text-ink-soft">
        The offline form needs the list of sites and parts, and this phone hasn't downloaded it yet. Open the app
        once with signal, then it works offline.
      </p>
    );
  }

  async function pick(file: File) {
    setError(null);
    try {
      const c = await compressPhoto(file);
      setPhoto({ base64: c.base64, url: c.dataUrl });
    } catch {
      setError("Couldn't read that photo. Try another one.");
    }
  }

  async function save() {
    if (!ready || saving || !site || !asset) return;
    setSaving(true);
    setError(null);
    try {
      await enqueue(
        visitId,
        {
          site_id: site.site_id,
          site_name: site.site_name,
          asset_id: asset.asset_id,
          asset_name: asset.asset_name,
          fault_summary: fault.trim(),
          work_performed: work.trim(),
          part: item ? { item_id: item.item_id, name: item.name, quantity: qty } : null,
        },
        photo?.base64 ?? null,
      );
      onSaved();
    } catch {
      setError("Couldn't save on this phone. Check that the browser has storage space.");
      setSaving(false);
    }
  }

  const input = "w-full border-0 border-b-2 border-ink/40 bg-transparent px-0 py-1.5 focus:border-ink focus:ring-0";

  return (
    <section className="space-y-3">
      <form
        className="tag px-5 pb-5 pt-11"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <h3 className="font-sign text-2xl font-bold leading-tight">Fill in the tag</h3>
        <p className="text-ink-soft">Saved on this phone, sent when you have signal.</p>

        <div className="mt-4 space-y-4">
          <label className="block">
            <span className="text-sm text-ink-soft">Site</span>
            <select
              className={input}
              value={siteId}
              onChange={(e) => {
                setSiteId(e.target.value);
                setAssetId("");
              }}
            >
              <option value="">Choose a site</option>
              {ref.sites.map((s) => (
                <option key={s.site_id} value={s.site_id}>
                  {s.site_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block">
            <span className="text-sm text-ink-soft">Machine</span>
            <select className={input} value={assetId} disabled={!site} onChange={(e) => setAssetId(e.target.value)}>
              <option value="">{site ? "Choose a machine" : "Choose a site first"}</option>
              {site?.assets.map((a) => (
                <option key={a.asset_id} value={a.asset_id}>
                  {a.asset_name} ({a.asset_code})
                </option>
              ))}
            </select>
          </label>

          <label className="block">
            <span className="text-sm text-ink-soft">What's wrong</span>
            <textarea
              rows={2}
              className={`${input} resize-none`}
              value={fault}
              maxLength={2000}
              onChange={(e) => setFault(e.target.value)}
              placeholder="Bearing noisy and running hot"
            />
          </label>

          <label className="block">
            <span className="text-sm text-ink-soft">Work done (optional)</span>
            <input className={input} value={work} maxLength={2000} onChange={(e) => setWork(e.target.value)} />
          </label>

          <div className="grid grid-cols-[1fr_auto] items-end gap-4">
            <label className="block min-w-0">
              <span className="text-sm text-ink-soft">Part</span>
              <select className={input} value={itemId} onChange={(e) => setItemId(e.target.value)}>
                <option value="">No part needed</option>
                {ref.inventory.map((i) => (
                  <option key={i.item_id} value={i.item_id}>
                    {i.name}
                  </option>
                ))}
              </select>
            </label>
            <div className={item ? "" : "invisible"} role="group" aria-label="Quantity">
              <span className="block text-sm text-ink-soft">How many</span>
              <div className="flex items-center">
                <button
                  type="button"
                  onClick={() => setQty((q) => Math.max(1, q - 1))}
                  aria-label="One fewer"
                  className="h-12 w-12 rounded-l-lg border-2 border-ink text-2xl font-bold"
                >
                  −
                </button>
                <output className="tabular grid h-12 w-12 place-items-center border-y-2 border-ink bg-white/60 font-sign text-2xl font-bold">
                  {qty}
                </output>
                <button
                  type="button"
                  onClick={() => setQty((q) => Math.min(1000, q + 1))}
                  aria-label="One more"
                  className="h-12 w-12 rounded-r-lg border-2 border-ink text-2xl font-bold"
                >
                  +
                </button>
              </div>
            </div>
          </div>
          {item && (
            <p className="text-sm text-ink-soft">
              <span className="tabular">{item.available_qty}</span> in stock when this phone last had signal.{" "}
              {approvalLikely ? "A supervisor will need to approve this." : ""}
            </p>
          )}

          <div className="flex items-center gap-3">
            {photo && <img src={photo.url} alt="Fault photo to send" className="h-14 w-14 rounded object-cover" />}
            <label className="cursor-pointer rounded-lg border-2 border-ink px-3 py-2 font-bold focus-within:outline focus-within:outline-3 focus-within:outline-act">
              {photo ? "Retake photo" : "Add photo"}
              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="sr-only"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) pick(f);
                  e.target.value = "";
                }}
              />
            </label>
            {photo && (
              <button type="button" onClick={() => setPhoto(null)} className="font-bold text-act">
                Remove
              </button>
            )}
          </div>
        </div>
      </form>
      {error && (
        <p className="rounded bg-stop/10 px-3 py-2 text-sm font-bold text-stop" role="alert">
          {error}
        </p>
      )}
      <button
        onClick={save}
        disabled={!ready || saving}
        className="h-16 w-full rounded-lg bg-act font-sign text-2xl font-bold text-white hover:bg-act-deep disabled:opacity-40"
      >
        {saving ? "Saving…" : "Save to send later"}
      </button>
      {!ready && <p className="text-center text-sm text-ink-soft">Choose the site and machine, and say what's wrong.</p>}
    </section>
  );
}
