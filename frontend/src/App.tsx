import { useEffect, useState } from "react";

type Health = { status: string; db: string; gemini_mode: string };

// Phase 0 placeholder: proves the frontend can reach the backend.
export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch((e) => setError(String(e)));
  }, []);

  return (
    <main className="min-h-screen bg-slate-900 text-slate-100 p-6">
      <h1 className="text-2xl font-semibold">FieldOps AI</h1>
      <p className="mt-2 text-slate-400">Scaffold: technician and supervisor views arrive in Phase 3.</p>
      <pre className="mt-6 rounded bg-slate-800 p-4 text-sm">
        {error ?? (health ? JSON.stringify(health, null, 2) : "Checking backend…")}
      </pre>
    </main>
  );
}
