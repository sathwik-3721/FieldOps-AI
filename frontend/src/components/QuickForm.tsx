import { useMemo, useState } from "react";
import { Camera, CircleAlert, CloudUpload, Minus, Plus, X } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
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
      <Alert>
        <CircleAlert aria-hidden />
        <AlertDescription className="text-ink-soft">
          The offline form needs the list of sites and parts, and this phone hasn't downloaded it yet. Open the app
          once with signal, then it works offline.
        </AlertDescription>
      </Alert>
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

  // Write-in lines on the tag rather than boxed fields.
  const line =
    "h-auto w-full rounded-none border-0 border-b-2 border-ink/40 bg-transparent px-0 py-1.5 text-base shadow-none focus-visible:border-ink focus-visible:ring-0 md:text-base";
  const fieldLabel = "text-sm font-normal text-ink-soft";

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
          <div className="space-y-0.5">
            <Label htmlFor="qf-site" className={fieldLabel}>
              Site
            </Label>
            <Select
              value={siteId}
              onValueChange={(v) => {
                setSiteId(v);
                setAssetId("");
              }}
            >
              <SelectTrigger id="qf-site" className={line}>
                <SelectValue placeholder="Choose a site" />
              </SelectTrigger>
              <SelectContent>
                {ref.sites.map((s) => (
                  <SelectItem key={s.site_id} value={s.site_id}>
                    {s.site_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-0.5">
            <Label htmlFor="qf-asset" className={fieldLabel}>
              Machine
            </Label>
            <Select value={assetId} onValueChange={setAssetId} disabled={!site}>
              <SelectTrigger id="qf-asset" className={line}>
                <SelectValue placeholder={site ? "Choose a machine" : "Choose a site first"} />
              </SelectTrigger>
              <SelectContent>
                {site?.assets.map((a) => (
                  <SelectItem key={a.asset_id} value={a.asset_id}>
                    {a.asset_name} ({a.asset_code})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-0.5">
            <Label htmlFor="qf-fault" className={fieldLabel}>
              What's wrong
            </Label>
            <Textarea
              id="qf-fault"
              rows={2}
              className={`${line} min-h-0 resize-none`}
              value={fault}
              maxLength={2000}
              onChange={(e) => setFault(e.target.value)}
              placeholder="Bearing noisy and running hot"
            />
          </div>

          <div className="space-y-0.5">
            <Label htmlFor="qf-work" className={fieldLabel}>
              Work done (optional)
            </Label>
            <Input id="qf-work" className={line} value={work} maxLength={2000} onChange={(e) => setWork(e.target.value)} />
          </div>

          <div className="grid grid-cols-[1fr_auto] items-end gap-4">
            <div className="min-w-0 space-y-0.5">
              <Label htmlFor="qf-part" className={fieldLabel}>
                Part
              </Label>
              <Select value={itemId || "__NO_PART__"} onValueChange={(v) => setItemId(v === "__NO_PART__" ? "" : v)}>
                <SelectTrigger id="qf-part" className={line}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__NO_PART__">No part needed</SelectItem>
                  {ref.inventory.map((i) => (
                    <SelectItem key={i.item_id} value={i.item_id}>
                      {i.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className={item ? "" : "invisible"} role="group" aria-label="Quantity">
              <span className="block text-sm text-ink-soft">How many</span>
              <div className="flex items-center">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setQty((q) => Math.max(1, q - 1))}
                  aria-label="One fewer"
                  className="size-12 rounded-r-none border-2 border-ink bg-transparent"
                >
                  <Minus className="size-5" />
                </Button>
                <output className="tabular grid h-12 w-12 place-items-center border-y-2 border-ink bg-white/60 font-sign text-2xl font-bold">
                  {qty}
                </output>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setQty((q) => Math.min(1000, q + 1))}
                  aria-label="One more"
                  className="size-12 rounded-l-none border-2 border-ink bg-transparent"
                >
                  <Plus className="size-5" />
                </Button>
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
            <Button asChild variant="outline" className="h-11 cursor-pointer border-2 border-ink bg-transparent font-bold focus-within:ring-[3px] focus-within:ring-ring/50">
              <label>
                <Camera aria-hidden />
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
            </Button>
            {photo && (
              <Button type="button" variant="ghost" onClick={() => setPhoto(null)} className="font-bold text-act">
                <X aria-hidden />
                Remove
              </Button>
            )}
          </div>
        </div>
      </form>
      {error && (
        <Alert variant="destructive" role="alert">
          <CircleAlert aria-hidden />
          <AlertDescription className="font-bold">{error}</AlertDescription>
        </Alert>
      )}
      <Button
        onClick={save}
        disabled={!ready || saving}
        className="h-16 w-full rounded-lg font-sign text-2xl font-bold hover:bg-act-deep [&_svg:not([class*='size-'])]:size-6"
      >
        <CloudUpload aria-hidden />
        {saving ? "Saving…" : "Save to send later"}
      </Button>
      {!ready && <p className="text-center text-sm text-ink-soft">Choose the site and machine, and say what's wrong.</p>}
    </section>
  );
}
