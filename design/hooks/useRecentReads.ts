import React from "react";
import { loadRecentReads, saveRecentReads } from "../utils";
import { importSpots, onSpotSaved, spotsOf } from "../data/readPosition";
import type { RecentRead } from "../types";

// A scroll moves the place all the time: the server hears of it this often, and once more when the app leaves the screen.
export const SPOT_PUSH_MS = 15_000;

export function useRecentReads() {
  const [recentReads, setRecentReads] = React.useState<RecentRead[]>(loadRecentReads);
  const latest = React.useRef(recentReads);
  latest.current = recentReads;

  // what the server sent (another device's places) before a reader asks for it
  React.useMemo(() => importSpots(recentReads), [recentReads]);

  React.useEffect(() => {
    const moved = new Set<string>();
    let timer: ReturnType<typeof setTimeout> | null = null;

    function push() {
      if (timer) clearTimeout(timer);
      timer = null;
      const now = new Date().toISOString();
      const next = latest.current.map(e => moved.has(e.book_id) ? { ...e, spots: spotsOf(e.book_id), last_read_at: now } : e);
      const changed = next.filter(e => moved.has(e.book_id));
      moved.clear();
      if (!changed.length) return;
      next.sort((a, b) => Date.parse(b.last_read_at || "") - Date.parse(a.last_read_at || ""));
      latest.current = next;
      saveRecentReads(next);
      setRecentReads(next);
      fetch("/reader/api/state", {
        method: "POST", keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ recentReads: changed }),
      }).catch(() => { /* offline: the places stay on this device and go with the next push */ });
    }

    const stop = onSpotSaved(bookId => {
      moved.add(bookId);
      if (!timer) timer = setTimeout(push, SPOT_PUSH_MS);
    });
    const leave = () => { if (document.visibilityState === "hidden") push(); };
    document.addEventListener("visibilitychange", leave);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", leave);
      if (timer) clearTimeout(timer);
    };
  }, []);

  return { recentReads, setRecentReads };
}
