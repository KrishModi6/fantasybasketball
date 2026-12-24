import { useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search as SearchIcon } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { plainName } from "../lib/format";
import type { League, PlayerRow } from "../lib/types";
import { Injury } from "./ui";

const PLAYER_LIMIT = 8;
const PAUSE_MS = 150; // how long typing has to stop before the players are looked up
// "/" is typed into these, so it doesn't open the search there. A ticked checkbox isn't typing.
const TYPING = "input:not([type=checkbox]):not([type=radio]), textarea, select, [contenteditable=true]";

interface Hit {
  group: "Players" | "Teams" | "Pages";
  id: string; // unique across the groups
  label: string;
  note?: string;
  injury?: string;
  go: () => void;
}

/** The top bar's search: players, fantasy teams and pages. Opens with "/", Ctrl+K or Cmd+K. */
export function Search({ league, pages, openPlayer }: {
  league: League; pages: { to: string; label: string }[]; openPlayer: (id: string) => void;
}) {
  const nav = useNavigate();
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [asked, setAsked] = useState(""); // what the players were last looked up for
  const [picked, setPicked] = useState<string | null>(null); // the arrow keys' choice; the first result without one
  const q = plainName(text);

  useEffect(() => {
    const timer = setTimeout(() => setAsked(q), PAUSE_MS);
    return () => clearTimeout(timer);
  }, [q]);
  const { data, isLoading, isPlaceholderData, isError } = useQuery({
    queryKey: ["league", league.id, "search", asked],
    queryFn: () => api<{ players: PlayerRow[] }>(
      `/api/leagues/${league.id}/players?${new URLSearchParams({ status: "all", q: asked, limit: String(PLAYER_LIMIT) })}`),
    enabled: asked !== "" && Boolean(league.settings),
    placeholderData: (prev) => prev,
  });

  const owner = (p: PlayerRow) => league.teams.find((t) => t.id === p.fantasy_team_id)?.name ?? (p.on_waivers ? "Waivers" : "Free agent");
  // While an answer is on its way the last one stays up, so only the names that match what's typed now may show.
  const hits: Hit[] = !q ? [] : [
    ...(data?.players ?? []).filter((p) => plainName(p.name).includes(q)).map((p) => ({
      group: "Players" as const, id: `player:${p.id}`, label: p.name, injury: p.injury_status,
      note: `${p.pro_team} · ${p.positions.join(", ")} · ${owner(p)}`, go: () => openPlayer(p.id),
    })),
    ...league.teams.filter((t) => [t.name, t.abbrev, t.owner_name ?? ""].some((s) => plainName(s).includes(q))).map((t) => ({
      group: "Teams" as const, id: `team:${t.id}`, label: t.name, note: t.owner_name ?? undefined, go: () => nav(`/l/${league.id}/team/${t.id}`),
    })),
    ...pages.filter((p) => p.label.toLowerCase().startsWith(q)).map((p) => ({
      group: "Pages" as const, id: p.to, label: p.label, go: () => nav(p.to),
    })),
  ];
  const current = Math.max(0, hits.findIndex((h) => h.id === picked));
  const optionId = (i: number) => `${listId}-${i}`;
  const waiting = asked !== q || isLoading || isPlaceholderData;

  const close = () => {
    setOpen(false);
    setText("");
    setPicked(null);
    input.current?.blur();
  };
  const choose = (hit: Hit) => {
    close();
    hit.go();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const slash = e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey;
      const k = e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey;
      if ((!slash && !k) || e.defaultPrevented) return;
      const mine = e.target === input.current;
      if (mine ? slash : (e.target instanceof Element && e.target.matches(TYPING)) || document.querySelector("[aria-modal=true]")) return;
      e.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const outside = (e: PointerEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => {
    if (open) document.getElementById(`${listId}-${current}`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, listId, current]);

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === "Escape") close();
    else if (e.key === "Enter" && hits[current]) choose(hits[current]);
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && hits.length) {
      setPicked(hits[(current + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length]!.id);
    } else return;
    e.preventDefault();
  };
  const showing = open && q !== "";

  return (
    <div className={`search ${open ? "open" : ""}`} role="search" ref={box}
      onBlur={(e) => e.relatedTarget && !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <button type="button" className="btn ghost icon search-open" onClick={() => setOpen(true)} aria-label="Search" title="Search"><SearchIcon /></button>
      <input ref={input} className="input" type="text" value={text} placeholder="Search players, teams, pages" title="Search players, teams and pages (press / or Ctrl+K)"
        role="combobox" aria-label="Search players, teams and pages" aria-expanded={showing} aria-controls={listId} aria-autocomplete="list"
        aria-activedescendant={showing && hits.length ? optionId(current) : undefined} autoComplete="off" spellCheck={false}
        onChange={(e) => { setText(e.target.value); setPicked(null); }} onFocus={() => setOpen(true)} onKeyDown={onKeyDown} />
      <SearchIcon aria-hidden="true" />
      <kbd aria-hidden="true">/</kbd>
      {showing && (
        // Pressing the mouse here must not take the focus from the field before the click lands.
        <div className="search-pop" onMouseDown={(e) => e.preventDefault()}>
          <div role="listbox" id={listId} aria-label="Search results">
            {(["Players", "Teams", "Pages"] as const).map((group) => hits.some((h) => h.group === group) && (
              <div key={group} role="group" aria-label={group}>
                <span className="section" aria-hidden="true">{group}</span>
                {hits.map((h, i) => h.group === group && (
                  <div key={h.id} role="option" id={optionId(i)} aria-selected={i === current} onMouseMove={() => i !== current && setPicked(h.id)} onClick={() => choose(h)}>
                    <span>{h.label}{h.injury && <Injury status={h.injury} />}</span>
                    {h.note && <span className="muted small">{h.note}</span>}
                  </div>
                ))}
              </div>
            ))}
          </div>
          {!waiting && isError ? <p className="small muted" role="status">Couldn't look up players. Try again in a moment.</p>
            : hits.length === 0 && <p className="small muted" role="status">{waiting ? "Searching…" : `Nothing matches "${text.trim()}".`}</p>}
        </div>
      )}
    </div>
  );
}
