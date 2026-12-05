import type { ReactNode } from "react";
import { CircleCheck, CircleHelp, CircleX, type LucideIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { Match, PartStatus } from "../lib/types";

/** The inspection tag: shared by the technician read-back and the supervisor queue. */
export function Tag({
  asset,
  site,
  stamp,
  children,
}: {
  asset: string;
  site: string;
  stamp?: ReactNode;
  children: ReactNode;
}) {
  return (
    <article className="tag px-5 pb-5 pt-11">
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-sign text-2xl font-bold leading-tight">{asset}</h3>
          <p className="text-ink-soft">{site}</p>
        </div>
        {stamp}
      </header>
      <div className="mt-4">{children}</div>
    </article>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-3 border-t border-tag-edge/60 py-2">
      <dt className="text-sm text-ink-soft">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

const STATUS: Record<PartStatus, { text: string; cls: string }> = {
  PENDING_APPROVAL: { text: "Awaiting supervisor", cls: "text-ink" },
  RESERVED: { text: "Reserved", cls: "text-go" },
  REJECTED: { text: "Rejected", cls: "text-stop" },
};

export function StatusStamp({ status }: { status: PartStatus }) {
  const s = STATUS[status];
  return (
    <span key={status} className={`stamp stamp-in shrink-0 text-lg ${s.cls}`}>
      {s.text}
    </span>
  );
}

const VERDICT: Record<Match, { text: string; cls: string; Icon: LucideIcon }> = {
  MATCH: { text: "Photo matches the report", cls: "bg-go text-white", Icon: CircleCheck },
  MISMATCH: { text: "Photo doesn't match the report", cls: "bg-stop text-white", Icon: CircleX },
  INCONCLUSIVE: { text: "Photo is unclear", cls: "bg-ink-soft text-white", Icon: CircleHelp },
};

export function Verdict({ match, confidence }: { match: Match; confidence?: number }) {
  const v = VERDICT[match];
  return (
    <Badge className={`rounded px-2 py-0.5 text-sm font-bold ${v.cls}`}>
      <v.Icon aria-hidden />
      {v.text}
      {confidence !== undefined && <span className="tabular font-normal opacity-85">{Math.round(confidence * 100)}%</span>}
    </Badge>
  );
}
