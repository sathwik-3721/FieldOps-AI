import { useCallback, useEffect, useRef, useState } from "react";
import { USERS } from "./api";
import type { AgentState } from "./types";

/**
 * Hands-free voice over WS /ws/voice/{session_id} (Gemini Live through the backend).
 * Mic: AudioWorklet at the device rate, downsampled here to 16 kHz PCM16 in 100 ms frames.
 * Speaker: 24 kHz PCM16 chunks scheduled back to back; cut immediately when the agent is interrupted.
 */
export type LiveStatus = "off" | "connecting" | "on";

export interface LiveHandlers {
  onTranscript: (role: "user" | "agent", text: string, final: boolean) => void;
  onTool: (name: string, result: unknown) => void;
  onState: (state: AgentState) => void;
  onError: (detail: string) => void;
}

const MIC_RATE = 16000;
const SPEAKER_RATE = 24000;
const FRAME = MIC_RATE / 10;

interface LiveRes {
  ws: WebSocket;
  stream: MediaStream;
  mic?: AudioContext;
  speaker: AudioContext;
  playHead: number;
  playing: Set<AudioBufferSourceNode>;
}

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor("fieldops-tap", Tap);
`;

export function useLiveVoice(handlers: LiveHandlers) {
  const [status, setStatus] = useState<LiveStatus>("off");
  const h = useRef(handlers);
  h.current = handlers;
  const res = useRef<LiveRes | null>(null);

  const stop = useCallback(() => {
    const r = res.current;
    res.current = null;
    if (!r) return;
    if (r.ws.readyState === WebSocket.OPEN) r.ws.send(JSON.stringify({ type: "stop" }));
    r.ws.close();
    r.stream.getTracks().forEach((t) => t.stop());
    r.mic?.close();
    r.speaker.close();
    setStatus("off");
  }, []);

  const start = useCallback(
    async (sessionId: string, visitId: string) => {
      if (res.current) return;
      setStatus("connecting");
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        });
      } catch {
        setStatus("off");
        h.current.onError("Microphone is blocked. Allow microphone access in your browser settings.");
        return;
      }

      const proto = location.protocol === "https:" ? "wss" : "ws";
      const q = new URLSearchParams({ visit_id: visitId, user_id: USERS.technician.id, role: "technician" });
      const ws = new WebSocket(`${proto}://${location.host}/ws/voice/${sessionId}?${q}`);
      ws.binaryType = "arraybuffer";
      const speaker = new AudioContext({ sampleRate: SPEAKER_RATE });
      const r: LiveRes = { ws, stream, speaker, playHead: 0, playing: new Set<AudioBufferSourceNode>() };
      res.current = r;

      ws.onmessage = (m) => {
        if (m.data instanceof ArrayBuffer) return play(r, m.data);
        const e = JSON.parse(m.data);
        switch (e.type) {
          case "ready":
            setStatus("on");
            h.current.onState(e.state);
            break;
          case "transcript":
            h.current.onTranscript(e.role, e.text, e.final);
            break;
          case "tool":
            if (e.phase === "result") h.current.onTool(e.name, e.result);
            break;
          case "state":
            h.current.onState(e.state);
            break;
          case "interrupted":
            r.playing.forEach((s) => s.stop());
            r.playing.clear();
            r.playHead = 0;
            break;
          case "error":
            h.current.onError(e.detail);
            break;
        }
      };
      ws.onclose = (e) => {
        if (res.current === r) {
          if (e.code >= 4000) h.current.onError(e.reason || "Voice session was refused.");
          stop();
        }
      };
      ws.onopen = async () => {
        try {
          r.mic = await startMic(stream, (pcm) => ws.readyState === WebSocket.OPEN && ws.send(pcm));
        } catch {
          h.current.onError("Couldn't start the microphone. Use hold to talk instead.");
          stop();
        }
      };
    },
    [stop],
  );

  const send = useCallback((cmd: Record<string, unknown>) => {
    const ws = res.current?.ws;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(cmd));
  }, []);

  useEffect(() => stop, [stop]);

  return { status, start, stop, send };
}

function play(r: LiveRes, data: ArrayBuffer) {
  const pcm = new Int16Array(data);
  const buf = r.speaker.createBuffer(1, pcm.length, SPEAKER_RATE);
  const ch = buf.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
  const src = r.speaker.createBufferSource();
  src.buffer = buf;
  src.connect(r.speaker.destination);
  const at = Math.max(r.speaker.currentTime + 0.02, r.playHead);
  src.start(at);
  r.playHead = at + buf.duration;
  r.playing.add(src);
  src.onended = () => r.playing.delete(src);
}

async function startMic(stream: MediaStream, onFrame: (pcm: ArrayBuffer) => void): Promise<AudioContext> {
  const ctx = new AudioContext();
  const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
  await ctx.audioWorklet.addModule(url);
  URL.revokeObjectURL(url);
  const node = new AudioWorkletNode(ctx, "fieldops-tap");
  ctx.createMediaStreamSource(stream).connect(node);

  const ratio = ctx.sampleRate / MIC_RATE;
  let carry = new Float32Array(0);
  let frac = 0; // fractional read position carried between chunks
  const out = new Int16Array(FRAME);
  let filled = 0;
  node.port.onmessage = (e: MessageEvent<Float32Array>) => {
    const input = new Float32Array(carry.length + e.data.length);
    input.set(carry);
    input.set(e.data, carry.length);
    // Linear-interpolation downsample to 16 kHz.
    let pos = frac;
    while (pos + 1 < input.length) {
      const i = Math.floor(pos);
      const s = input[i] + (input[i + 1] - input[i]) * (pos - i);
      out[filled++] = Math.max(-1, Math.min(1, s)) * 0x7fff;
      if (filled === FRAME) {
        onFrame(out.slice().buffer);
        filled = 0;
      }
      pos += ratio;
    }
    carry = input.slice(Math.floor(pos));
    frac = pos - Math.floor(pos);
  };
  return ctx;
}
