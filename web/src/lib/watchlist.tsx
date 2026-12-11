import { createContext, useContext, useState, type ReactNode } from "react";

export interface Scout {
  id: string;
  name: string;
  note: string;
}

export function readScouts(key: string): Scout[] {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "[]");
    if (Array.isArray(saved)) return saved.filter(p => p && typeof p.id === "string"
      && typeof p.name === "string" && typeof p.note === "string");
  } catch { /* Empty in private mode. */ }
  return [];
}

type Watchlist = {
  saved: Scout[];
  temporary: boolean;
  update: (player: Scout) => void;
  remove: (id: string) => void;
};
const Watch = createContext<Watchlist | null>(null);
export const useWatchlist = () => useContext(Watch);

// Key the provider by server, user and league so switching any one resets in-memory state.
export function WatchProvider({ storageKey, children }: { storageKey: string; children: ReactNode }) {
  const [saved, setSaved] = useState(() => readScouts(storageKey));
  const [temporary, setTemporary] = useState(false);
  function save(list: Scout[]) {
    setSaved(list);
    try {
      localStorage.setItem(storageKey, JSON.stringify(list));
      setTemporary(false);
    } catch { setTemporary(true); }
  }
  const update = (player: Scout) => save(saved.some(p => p.id === player.id)
    ? saved.map(p => p.id === player.id ? player : p) : [player, ...saved]);
  const remove = (id: string) => save(saved.filter(p => p.id !== id));
  return <Watch.Provider value={{ saved, temporary, update, remove }}>{children}</Watch.Provider>;
}
