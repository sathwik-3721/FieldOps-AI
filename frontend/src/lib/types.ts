export type Role = "technician" | "supervisor";
export type Match = "MATCH" | "MISMATCH" | "INCONCLUSIVE";
export type PartStatus = "PENDING_APPROVAL" | "RESERVED" | "REJECTED";

export interface Verification {
  verification_id: string;
  photo_id: string;
  voice_visual_match: Match;
  severity: string;
  confidence: number;
  visual_observation: string;
  spoken_claim?: string;
  escalate_approval: boolean;
  photo_data_url?: string | null;
}

export interface Proposal {
  site_id: string;
  site_name: string;
  asset_id: string;
  asset_name: string;
  fault_summary: string;
  work_performed: string;
  part: { item_id: string; name: string; quantity: number } | null;
  visual_verdict: Match | null;
  approval_expected: boolean;
}

export interface VisitResult {
  visit_id: string;
  work_order_id: string;
  work_order_status: string;
  verification: Verification | null;
  part_request: {
    part_request_id: string;
    item_name: string;
    quantity: number;
    status: PartStatus;
    approval_reasons: string[];
    escalation_reason: string | null;
  } | null;
  audit_ref: string;
}

export interface AgentState {
  visit_id: string;
  photo_id: string | null;
  resolved: { site_name: string; asset_name: string; asset_code: string } | null;
  inventory: { name: string; requested_qty: number; available_qty: number; in_stock: boolean } | null;
  verification: Verification | null;
  proposal: Proposal | null;
  awaiting_confirmation: boolean;
  visit_result: VisitResult | null;
}

export interface ToolEvent {
  type: "call" | "result";
  name: string;
  args?: Record<string, unknown>;
  result?: unknown;
}

export interface AgentTurn {
  session_id: string;
  reply: string;
  tool_events: ToolEvent[];
  state: AgentState;
  usage: { audio: number; text_image: number; output: number };
}

export interface PartRequestView {
  part_request_id: string;
  work_order_id: string;
  item_id: string;
  item_name: string;
  quantity: number;
  available_qty: number;
  status: PartStatus;
  escalation_reason: string | null;
  decision_by: string | null;
  decision_note: string | null;
  created_at: string;
}

export interface QueueItem extends PartRequestView {
  technician: { user_id: string; name: string };
  site: { site_id: string; site_name: string };
  asset: { asset_id: string; asset_code: string; asset_name: string };
  fault_summary: string;
  verification: Verification | null;
}

export interface WorkOrder {
  work_order_id: string;
  visit_id: string;
  status: string;
  site: { site_name: string };
  asset: { asset_code: string; asset_name: string };
  technician: { name: string };
  fault_summary: string;
  verification: Verification | null;
  part_requests: PartRequestView[];
  created_at: string;
}

export interface VisitStatus extends Partial<WorkOrder> {
  submitted: boolean;
}

export interface AuditEntry {
  audit_id: string;
  actor_id: string;
  action: string;
  entity_id: string;
  status: string | null;
  created_at: string;
}

export interface Economics {
  sessions: number;
  visits_submitted: number;
  tokens: { audio_input: number; text_image_input: number; output: number; total: number };
  total_cost_usd: number;
  avg_cost_per_session_usd: number;
  estimated_minutes_saved: number;
  estimated_labor_value_saved_usd: number;
  assumptions: { model: string; note: string };
}

export type SyncOutcome = "created" | "replayed" | "conflict" | "invalid" | "error";

export interface SyncItemResult {
  idempotency_key: string;
  visit_id: string;
  outcome: SyncOutcome;
  status_code: number;
  body: Record<string, unknown>;
}

export interface SyncBatchResponse {
  results: SyncItemResult[];
  summary: Partial<Record<SyncOutcome, number>>;
}
