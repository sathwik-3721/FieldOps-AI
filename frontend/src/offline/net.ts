/** Connectivity: the browser's own online flag, plus a per-tab "Simulate offline" switch for demos. */
import { useSyncExternalStore } from "react";

const KEY = "fieldops.simulateOffline";
let simulated = sessionStorage.getItem(KEY) === "1";
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

window.addEventListener("online", emit);
window.addEventListener("offline", emit);

export const isOnline = () => navigator.onLine && !simulated;
export const isSimulatedOffline = () => simulated;

export function setSimulatedOffline(on: boolean) {
  simulated = on;
  sessionStorage.setItem(KEY, on ? "1" : "0");
  emit();
}

export function onNetChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useNet(): { online: boolean; simulated: boolean } {
  const online = useSyncExternalStore(onNetChange, isOnline);
  const sim = useSyncExternalStore(onNetChange, isSimulatedOffline);
  return { online, simulated: sim };
}
