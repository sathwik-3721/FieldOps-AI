import { useEffect, useState } from "react";
import { ClipboardCheck, HardHat } from "lucide-react";
import SupervisorView from "./SupervisorView";
import TechnicianView from "./TechnicianView";
import { USERS } from "./lib/api";
import { startSyncWorker } from "./offline/syncWorker";
import type { Role } from "./lib/types";

const roleFromHash = (): Role => (location.hash === "#/supervisor" ? "supervisor" : "technician");

export default function App() {
  const [role, setRole] = useState<Role>(roleFromHash);

  useEffect(startSyncWorker, []);

  useEffect(() => {
    const onHash = () => setRole(roleFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-10 bg-ink text-white">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4">
          <h1 className="font-sign text-2xl font-bold">FieldOps</h1>
          <nav className="flex rounded-lg bg-white/10 p-1 text-sm" aria-label="Switch view">
            {(["technician", "supervisor"] as const).map((r) => (
              <a
                key={r}
                href={r === "supervisor" ? "#/supervisor" : "#/"}
                aria-current={role === r ? "page" : undefined}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 font-bold ${role === r ? "bg-tag text-ink" : "text-white/80"}`}
              >
                {r === "technician" ? <HardHat aria-hidden className="size-4" /> : <ClipboardCheck aria-hidden className="size-4" />}
                {USERS[r].name}
                <span className="hidden font-normal sm:inline"> ({r === "technician" ? "Technician" : "Supervisor"})</span>
              </a>
            ))}
          </nav>
        </div>
      </header>
      {role === "technician" ? <TechnicianView /> : <SupervisorView />}
    </div>
  );
}
