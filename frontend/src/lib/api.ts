import { isOnline } from "../offline/net";
import type { Role } from "./types";

/** Demo identities, matching the seeded users table. */
export const USERS: Record<Role, { id: string; name: string }> = {
  technician: { id: "tech-01", name: "Sathwik" },
  supervisor: { id: "sup-01", name: "Anita Rao" },
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    detail: string,
  ) {
    super(detail);
  }
}

export const newId = () => crypto.randomUUID();

export async function api<T>(
  role: Role,
  path: string,
  opts: { method?: "GET" | "POST"; body?: unknown; idempotencyKey?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    "X-User-Id": USERS[role].id,
    "X-User-Role": role,
  };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;

  if (!isOnline()) {
    throw new ApiError(0, "offline", "You're offline. This will work again when you have signal.");
  }
  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "network", "Can't reach the server. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`;
    throw new ApiError(res.status, data.code ?? "error", detail);
  }
  return data as T;
}
