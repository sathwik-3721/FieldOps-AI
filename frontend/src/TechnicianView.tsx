import { useEffect, useRef, useState } from "react";
import {
  Camera,
  CircleAlert,
  CircleCheck,
  Hand,
  Headphones,
  Keyboard,
  LoaderCircle,
  Mic,
  Plus,
  SendHorizontal,
  Square,
  TriangleAlert,
  X,
} from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError, newId } from "./lib/api";
import { Recorder } from "./lib/audio";
import { compressPhoto } from "./lib/photo";
import type { AgentState, AgentTurn, PartStatus, ToolEvent, VisitStatus } from "./lib/types";
import { usePoll } from "./lib/usePoll";
import { useLiveVoice } from "./lib/useLiveVoice";
import { Field, StatusStamp, Tag, Verdict } from "./components/Tag";
import { ConnectionBar } from "./components/ConnectionBar";
import { OfflineQueue } from "./components/OfflineQueue";
import { QuickForm } from "./components/QuickForm";
import { useNet } from "./offline/net";
import { useRefData } from "./offline/refdata";

type Line =
  | { id: string; who: "tech"; text?: string; seconds?: number; photoUrl?: string }
  | { id: string; who: "agent"; text: string; steps: string[] }
  | { id: string; who: "note"; text: string };

const STEP: Record<string, string> = {
  resolve_site_and_asset: "Looked up the machine",
  check_inventory: "Checked stock",
  verify_attached_photo: "Checked the photo",
  propose_visit: "Prepared the read-back",
  submit_visit: "Submitted",
  get_visit_status: "Checked status",
};

function stepLabel(name: string, result: unknown): string {
  const r = result as { blocked?: boolean } | string | undefined;
  const blocked = typeof r === "string" ? r.includes("'blocked': True") : r?.blocked;
  if (name === "submit_visit" && blocked) return "Held until you confirm";
  return STEP[name] ?? name;
}

function steps(events: ToolEvent[]): string[] {
  return events.filter((e) => e.type === "result").map((e) => stepLabel(e.name, e.result));
}

export default function TechnicianView() {
  const [visitId, setVisitId] = useState(newId);
  const [sessionId, setSessionId] = useState(newId);
  const [lines, setLines] = useState<Line[]>([]);
  const [state, setState] = useState<AgentState | null>(null);
  const [photo, setPhoto] = useState<{ id: string; url: string } | null>(null);
  const [busy, setBusy] = useState<null | "thinking" | "photo">(null);
  const [recording, setRecording] = useState(false);
  const [typing, setTyping] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  // Keep the offline form's sites/machines/parts cached while online, so it works the first time the
  // signal drops (the form itself only mounts once we're already offline).
  useRefData();

  const recorder = useRef(new Recorder());
  const pendingSteps = useRef<string[]>([]);
  const agentLine = useRef<string | null>(null); // id of the agent line being spoken right now

  const voice = useLiveVoice({
    onTranscript(role, text, final) {
      if (role === "user") {
        agentLine.current = null;
        push({ id: newId(), who: "tech", text });
        return;
      }
      const id = agentLine.current;
      if (!id) {
        const lineId = newId();
        agentLine.current = final ? null : lineId;
        const taken = pendingSteps.current;
        pendingSteps.current = [];
        push({ id: lineId, who: "agent", text: text.trim(), steps: taken });
        return;
      }
      setLines((xs) =>
        xs.map((l) => (l.id === id && l.who === "agent" ? { ...l, text: final ? text.trim() : l.text + text } : l)),
      );
      if (final) agentLine.current = null;
    },
    onTool(name, result) {
      pendingSteps.current.push(stepLabel(name, result));
    },
    onState: setState,
    onError: setError,
  });
  const live = voice.status !== "off";
  const { online } = useNet();
  const [formKey, setFormKey] = useState(0);
  const [savedNote, setSavedNote] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // No signal means no Gemini: drop the voice session; the quick form takes over until we're back.
  useEffect(() => {
    if (!online) {
      voice.stop();
      setRecording(false);
      recorder.current.cancel();
    } else {
      setSavedNote(false);
    }
  }, [online]); // eslint-disable-line react-hooks/exhaustive-deps
  const bottom = useRef<HTMLDivElement>(null);

  const submitted = state?.visit_result ?? null;
  const visitPoll = usePoll<VisitStatus>(
    submitted ? () => api<VisitStatus>("technician", `/api/visits/${visitId}`) : null,
  );

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [lines, state, busy]);

  const push = (l: Line) => setLines((xs) => [...xs, l]);

  async function send(turn: { message?: string; audio?: string; seconds?: number; confirm?: boolean }) {
    setError(null);
    if (live) {
      push({ id: newId(), who: "tech", text: turn.message ?? "Confirmed" });
      voice.send(turn.confirm ? { type: "confirm" } : { type: "text", text: turn.message });
      return;
    }
    push({
      id: newId(),
      who: "tech",
      text: turn.message ?? (turn.confirm ? "Confirmed" : undefined),
      seconds: turn.seconds,
      photoUrl: photo?.url,
    });
    const photoId = photo?.id;
    setPhoto(null);
    setBusy("thinking");
    try {
      const out = await api<AgentTurn>("technician", "/api/agent/turn", {
        body: {
          session_id: sessionId,
          visit_id: visitId,
          message: turn.message || undefined,
          audio_base64: turn.audio,
          audio_mime_type: turn.audio ? "audio/wav" : undefined,
          photo_id: photoId,
          confirm: turn.confirm ?? false,
        },
      });
      setState(out.state);
      push({ id: newId(), who: "agent", text: out.reply || "Done.", steps: steps(out.tool_events) });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function startTalk() {
    if (recording || busy) return;
    setError(null);
    try {
      await recorder.current.start();
      setRecording(true);
    } catch {
      setError("Microphone is blocked. Allow microphone access in your browser settings.");
    }
  }

  async function stopTalk() {
    if (!recording) return;
    setRecording(false);
    try {
      const clip = await recorder.current.stop();
      if (clip.seconds < 0.6) {
        setError("Too short. Hold the button the whole time you're speaking.");
        return;
      }
      await send({ audio: clip.base64, seconds: clip.seconds });
    } catch {
      setError("Couldn't process that recording. Try again, or type your report.");
    }
  }

  async function attach(file: File) {
    setError(null);
    setBusy("photo");
    try {
      const c = await compressPhoto(file);
      const r = await api<{ photo_id: string }>("technician", "/api/photos", {
        body: { visit_id: visitId, image_base64: c.base64, mime_type: "image/jpeg" },
        idempotencyKey: newId(),
      });
      if (live) {
        push({ id: newId(), who: "tech", photoUrl: c.dataUrl });
        voice.send({ type: "photo", photo_id: r.photo_id });
      } else {
        setPhoto({ id: r.photo_id, url: c.dataUrl });
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't attach that photo. Try another one.");
    } finally {
      setBusy(null);
    }
  }

  function newVisit() {
    voice.stop();
    recorder.current.cancel();
    setVisitId(newId());
    setSessionId(newId());
    setLines([]);
    setState(null);
    setPhoto(null);
    setError(null);
    setRecording(false);
  }

  const liveStatus = (visitPoll.data?.part_requests?.[0]?.status ?? submitted?.part_request?.status) as
    | PartStatus
    | undefined;

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-3.5rem)] max-w-xl flex-col">
      <div className="flex items-center justify-between px-4 py-3 text-sm text-ink-soft">
        <span>
          Visit <span className="font-sign text-base font-semibold text-ink">{visitId.slice(0, 8)}</span>
        </span>
        <Button variant="ghost" size="sm" onClick={newVisit} className="font-bold text-act">
          <Plus aria-hidden />
          Start new visit
        </Button>
      </div>
      <ConnectionBar />

      {!online ? (
        <main className="flex-1 space-y-5 px-4 pb-10 pt-3">
          <div className="space-y-2">
            <h2 className="font-sign text-3xl font-bold leading-tight">No signal. Fill in the tag instead.</h2>
            <p className="max-w-prose text-ink-soft">
              Voice needs a connection. Pick the machine and part from the lists and add a photo if you can. Each
              visit is kept on this phone and sent automatically when you're back online, where the photo is checked
              and the supervisor rules still apply.
            </p>
          </div>
          {savedNote && (
            <Alert role="status" className="border-go bg-go text-white">
              <CircleCheck aria-hidden />
              <AlertDescription className="font-bold text-white">
                Saved on this phone. It will be sent when you're back online.
              </AlertDescription>
            </Alert>
          )}
          <QuickForm
            key={formKey}
            onSaved={() => {
              setFormKey((k) => k + 1);
              setSavedNote(true);
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
          />
          <OfflineQueue />
        </main>
      ) : (
      <>
      <main className="flex-1 space-y-4 px-4 pb-44" aria-live="polite">
        {lines.length === 0 && (
          <div className="mt-8 space-y-3">
            <h2 className="font-sign text-3xl font-bold leading-tight">What's wrong, and where?</h2>
            <p className="max-w-prose text-ink-soft">
              Say the site, the machine, the fault and any parts you need. Hold the blue bar for each message,
              or switch on hands-free and just talk. Add a photo of the fault if you can. Nothing is saved
              until you confirm.
            </p>
            <p className="max-w-prose rounded border border-concrete-deep bg-white/50 p-3 text-ink-soft">
              “Plant A, conveyor motor, the bearing is noisy and running hot. I need two bearings.”
            </p>
          </div>
        )}
        {lines.length === 0 && <OfflineQueue />}

        {lines.map((l) =>
          l.who === "tech" ? (
            <div key={l.id} className="ml-10 flex flex-col items-end gap-2">
              {l.photoUrl && <img src={l.photoUrl} alt="Attached fault photo" className="max-h-40 rounded" />}
              {(l.text || l.seconds) && (
                <p className="rounded-lg bg-ink px-3 py-2 text-white">
                  {l.text ?? <span className="tabular">Voice note, {l.seconds!.toFixed(1)} s</span>}
                </p>
              )}
            </div>
          ) : l.who === "agent" ? (
            <div key={l.id} className="mr-6 space-y-1.5">
              {l.steps.length > 0 && (
                <ul className="flex flex-wrap gap-1.5">
                  {l.steps.map((s, i) => (
                    <li
                      key={i}
                      className="inline-flex items-center gap-1 rounded-full border border-ink-soft/40 px-2 py-0.5 text-xs text-ink-soft"
                    >
                      <CircleCheck aria-hidden className="size-3" />
                      {s}
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-lg leading-snug">{l.text}</p>
            </div>
          ) : (
            <p key={l.id} className="text-sm text-ink-soft">
              {l.text}
            </p>
          ),
        )}

        {busy === "thinking" && (
          <p className="flex items-center gap-2 text-ink-soft">
            <LoaderCircle aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
            Checking…
          </p>
        )}

        {state?.proposal && !submitted && (
          <section className="space-y-3 pt-2">
            <Tag asset={state.proposal.asset_name} site={state.proposal.site_name}>
              <dl>
                <Field label="Fault">{state.proposal.fault_summary}</Field>
                {state.proposal.work_performed && <Field label="Work done">{state.proposal.work_performed}</Field>}
                <Field label="Part">
                  {state.proposal.part ? (
                    <span className="font-sign text-xl font-semibold tabular">
                      {state.proposal.part.quantity} × {state.proposal.part.name}
                    </span>
                  ) : (
                    "None"
                  )}
                </Field>
                {state.verification && (
                  <Field label="Photo">
                    <Verdict match={state.verification.voice_visual_match} />
                  </Field>
                )}
                <Field label="Approval">
                  {state.proposal.approval_expected ? "A supervisor must approve this" : "Parts are reserved right away"}
                </Field>
              </dl>
            </Tag>
            {state.verification?.voice_visual_match === "MISMATCH" && (
              <Alert role="alert" className="border-stop bg-stop text-white">
                <TriangleAlert aria-hidden />
                <AlertDescription className="font-bold text-white">
                  The photo doesn't match what you described, so a supervisor will review this request.
                </AlertDescription>
              </Alert>
            )}
            <Button
              onClick={() => send({ confirm: true })}
              disabled={!!busy}
              className="h-16 w-full rounded-lg font-sign text-2xl font-bold hover:bg-act-deep [&_svg:not([class*='size-'])]:size-6"
            >
              <CircleCheck aria-hidden />
              Confirm and submit
            </Button>
            <p className="text-center text-sm text-ink-soft">Something wrong? Hold to talk and say what to change.</p>
          </section>
        )}

        {submitted && (
          <section className="pt-2">
            <Tag
              asset={state!.proposal?.asset_name ?? submitted.work_order_id}
              site={state!.proposal?.site_name ?? ""}
              stamp={liveStatus && <StatusStamp status={liveStatus} />}
            >
              <dl>
                <Field label="Work order">
                  <span className="font-sign text-xl font-semibold">{submitted.work_order_id}</span>
                </Field>
                {submitted.part_request && (
                  <Field label="Part">
                    <span className="tabular">
                      {submitted.part_request.quantity} × {submitted.part_request.item_name}
                    </span>
                  </Field>
                )}
                {submitted.part_request?.escalation_reason && (
                  <Field label="Why review">{submitted.part_request.escalation_reason}</Field>
                )}
                {visitPoll.data?.part_requests?.[0]?.decision_note && (
                  <Field label="Supervisor note">{visitPoll.data.part_requests[0].decision_note}</Field>
                )}
                <Field label="Audit ref">{submitted.audit_ref}</Field>
              </dl>
            </Tag>
            {liveStatus === "PENDING_APPROVAL" && (
              <p className="mt-2 text-sm text-ink-soft">This updates by itself when the supervisor decides.</p>
            )}
          </section>
        )}
        <div ref={bottom} />
      </main>

      <div className="fixed inset-x-0 bottom-0 border-t border-concrete-deep bg-concrete/95 pb-[env(safe-area-inset-bottom)] backdrop-blur">
        <div className="mx-auto max-w-xl space-y-2 px-4 py-3">
          {error && (
            <Alert variant="destructive" role="alert" className="py-2">
              <CircleAlert aria-hidden />
              <AlertDescription className="font-bold">{error}</AlertDescription>
            </Alert>
          )}
          {photo && (
            <div className="flex items-center gap-3 text-sm">
              <img src={photo.url} alt="" className="h-10 w-10 rounded object-cover" />
              <span className="flex-1">Photo ready. It goes with your next message.</span>
              <Button variant="ghost" size="sm" onClick={() => setPhoto(null)} className="font-bold text-act">
                <X aria-hidden />
                Remove
              </Button>
            </div>
          )}
          {typing && (
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (!draft.trim() || busy) return;
                send({ message: draft.trim() });
                setDraft("");
              }}
            >
              <Input
                autoFocus
                aria-label="Type your report"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Type your report"
                className="h-12 min-w-0 flex-1 rounded-lg bg-white text-base md:text-base"
              />
              <Button
                type="submit"
                variant="secondary"
                disabled={!!busy || !draft.trim()}
                className="h-12 rounded-lg px-4 font-bold"
              >
                <SendHorizontal aria-hidden />
                Send
              </Button>
            </form>
          )}
          <div className="flex justify-center" role="group" aria-label="Voice mode">
            <div className="flex rounded-lg border-2 border-ink p-0.5 text-sm font-bold">
              <Button
                size="sm"
                variant={!live ? "secondary" : "ghost"}
                onClick={() => voice.stop()}
                aria-pressed={!live}
                className="h-8 rounded-md px-3 font-bold"
              >
                <Hand aria-hidden />
                Hold to talk
              </Button>
              <Button
                size="sm"
                variant={live ? "secondary" : "ghost"}
                onClick={() => !live && voice.start(sessionId, visitId)}
                disabled={!!submitted || busy === "thinking" || recording}
                aria-pressed={live}
                className="h-8 rounded-md px-3 font-bold"
              >
                <Headphones aria-hidden />
                Hands-free
              </Button>
            </div>
          </div>
          <div className="flex items-stretch gap-2">
            <input
              ref={fileInput}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) attach(f);
                e.target.value = "";
              }}
            />
            <Button
              variant="outline"
              onClick={() => fileInput.current?.click()}
              disabled={!!busy || !!submitted}
              className="h-16 w-20 flex-col gap-0.5 rounded-lg border-2 border-ink bg-transparent font-bold"
            >
              {busy === "photo" ? (
                <LoaderCircle aria-hidden className="size-5 animate-spin motion-reduce:animate-none" />
              ) : (
                <Camera aria-hidden className="size-5" />
              )}
              Photo
            </Button>
            {live ? (
              <Button
                onClick={() => voice.stop()}
                className={`h-16 flex-1 rounded-lg font-sign text-2xl font-bold text-white [&_svg:not([class*='size-'])]:size-6 ${
                  voice.status === "on" ? "recording bg-stop hover:bg-stop/90" : "bg-ink-soft hover:bg-ink-soft/90"
                }`}
              >
                {voice.status === "on" ? (
                  <Square aria-hidden />
                ) : (
                  <LoaderCircle aria-hidden className="animate-spin motion-reduce:animate-none" />
                )}
                {voice.status === "on" ? "Listening. Tap to stop" : "Connecting…"}
              </Button>
            ) : (
            <Button
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                startTalk();
              }}
              onPointerUp={stopTalk}
              onPointerCancel={stopTalk}
              onKeyDown={(e) => {
                if ((e.key === " " || e.key === "Enter") && !e.repeat) {
                  e.preventDefault();
                  startTalk();
                }
              }}
              onKeyUp={(e) => {
                if (e.key === " " || e.key === "Enter") stopTalk();
              }}
              onContextMenu={(e) => e.preventDefault()}
              disabled={(!!busy && !recording) || !!submitted}
              className={`h-16 flex-1 touch-none select-none rounded-lg font-sign text-2xl font-bold text-white disabled:opacity-40 [&_svg:not([class*='size-'])]:size-6 ${
                recording ? "recording bg-stop hover:bg-stop" : "hover:bg-act-deep"
              }`}
            >
              <Mic aria-hidden />
              {recording ? "Listening. Release to send" : busy === "thinking" ? "Checking…" : "Hold to talk"}
            </Button>
            )}
            <Button
              variant={typing ? "secondary" : "outline"}
              onClick={() => setTyping((t) => !t)}
              aria-pressed={typing}
              className={`h-16 w-20 flex-col gap-0.5 rounded-lg border-2 border-ink font-bold ${typing ? "" : "bg-transparent"}`}
            >
              <Keyboard aria-hidden className="size-5" />
              Type
            </Button>
          </div>
        </div>
      </div>
      </>
      )}
    </div>
  );
}
