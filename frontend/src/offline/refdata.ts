/** Sites, machines and parts for the offline quick form. Refreshed whenever we're online, read from
 *  localStorage when we're not. Stock figures are a snapshot; the server re-checks everything on sync. */
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { isOnline, onNetChange } from "./net";

export interface RefSite {
  site_id: string;
  site_name: string;
  assets: { asset_id: string; asset_code: string; asset_name: string }[];
}

export interface RefItem {
  item_id: string;
  name: string;
  available_qty: number;
  requires_approval: boolean;
  approval_threshold: number;
}

export interface RefData {
  sites: RefSite[];
  inventory: RefItem[];
  fetched_at: number;
}

const KEY = "fieldops.refdata";

function cached(): RefData | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "null");
  } catch {
    return null;
  }
}

async function refresh(): Promise<RefData | null> {
  if (!isOnline()) return null;
  try {
    const [sites, inventory] = await Promise.all([
      api<RefSite[]>("technician", "/api/sites"),
      api<RefItem[]>("technician", "/api/inventory"),
    ]);
    const data = { sites, inventory, fetched_at: Date.now() };
    localStorage.setItem(KEY, JSON.stringify(data));
    return data;
  } catch {
    return null;
  }
}

export function useRefData(): RefData | null {
  const [data, setData] = useState<RefData | null>(cached);
  useEffect(() => {
    const go = () => refresh().then((d) => d && setData(d));
    go();
    return onNetChange(() => isOnline() && go());
  }, []);
  return data;
}
