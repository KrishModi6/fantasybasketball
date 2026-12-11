import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { AppMenuButton, BackButton, BrandMark, FetchLine, ThemeToggle } from "../components/Layout";
import { Empty, ErrorBox, LoadingBlock, Panel, SubTabs, Tag } from "../components/ui";
import { VersionBadge } from "../components/VersionBadge";
import { api, isLocalApp, serverUrl } from "../lib/api";
import { useAuth } from "../lib/auth";
import { sourceLabel, syncLabel } from "../lib/format";
import { canGoBack } from "../lib/nav";
import { useLeagues } from "../lib/queries";
import type { League } from "../lib/types";

type Mode = "espn" | "file" | "join" | "demo" | "flaim";

export function LeaguesPage() {
  const { user, signOut } = useAuth();
  const { data, isLoading, error } = useLeagues();
  const nav = useNavigate();
  const [picked, setMode] = useState<Mode | null>(null);
  // Most people opening a fresh copy of the desktop app were sent an invite code by their league owner.
  const mode = picked ?? (isLocalApp() && data?.length === 0 ? "join" : "espn");
  return (
    <div className="standalone">
      <FetchLine />
      <header className="topbar">
        <AppMenuButton />
        {canGoBack() && <BackButton />}
        <span className="brand"><BrandMark /> Courtside</span>
        <span className="small muted">Leagues</span>
        <span className="spacer" />
        <VersionBadge />
        <ThemeToggle />
        {!isLocalApp() && (
          <>
            <span className="small muted hide-sm">{user?.display_name}</span>
            <button className="btn ghost icon" onClick={signOut} aria-label="Sign out" title="Sign out"><LogOut /></button>
          </>
        )}
      </header>
      <main className="page-narrow">
        <header className="page-head"><h1>League management</h1></header>
        <Panel title="Your leagues" flush>
          {isLoading && <div style={{ padding: 10 }}><LoadingBlock rows={3} /></div>}
          {error && <div style={{ padding: 10 }}><ErrorBox error={error} /></div>}
          {data && data.length === 0 && (
            <Empty title="No leagues yet">
              Pick the option below that fits you. You can add or delete leagues at any time.
            </Empty>
          )}
          {data && data.length > 0 && (
            <div className="table-wrap">
              <table className="data">
                <thead>
                  {/* Desktop copies never see league mates join, so count teams there instead of members. */}
                  <tr><th>League</th><th>Source</th><th>Season</th><th>Role</th><th className="n">{isLocalApp() ? "Teams" : "Members"}</th><th>Data</th></tr>
                </thead>
                <tbody>
                  {data.map((l) => (
                    <tr key={l.id} className="clickable" onClick={() => nav(`/l/${l.id}`)}>
                      <td><button className="linkbtn strong" onClick={() => nav(`/l/${l.id}`)}>{l.name}</button></td>
                      <td>{sourceLabel[l.source]}</td>
                      <td>{l.season - 1}–{String(l.season).slice(2)}</td>
                      <td>{l.role === "owner" ? "Owner" : "Member"}</td>
                      <td className="n">{isLocalApp() ? (l.team_count ?? "–") : l.member_count}</td>
                      <td className={l.sync_status !== "error" ? "muted" : l.retry_at ? "warn" : "down"}>
                        {syncLabel(l.sync_status, l.last_synced_at, l.retry_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <section className="stack" aria-label="Add a league">
          <Panel title="Which option should I pick?">
            <ul className="list small">
              <li><strong>Someone in your league sent you an invite:</strong> Join with invite. This is the easiest way in.</li>
              <li><strong>Your ESPN league isn't set up in Courtside yet:</strong> Connect ESPN.</li>
              <li><strong>Your league is somewhere else</strong> (Yahoo, Sleeper, a spreadsheet): Import file.</li>
              <li><strong>You just want to look around:</strong> Demo league. You don't need a fantasy team.</li>
            </ul>
          </Panel>
          <SubTabs label="Add a league" value={mode} onChange={setMode} tabs={[
            { value: "espn", label: "Connect ESPN" },
            { value: "file", label: "Import file" },
            { value: "join", label: "Join with invite" },
            { value: "demo", label: "Demo league" },
            { value: "flaim", label: "Flaim (not working)" },
          ]} />
          <div className="panel">
            {mode === "espn" && <EspnForm />}
            {mode === "file" && <FileForm />}
            {mode === "join" && <JoinForm />}
            {mode === "demo" && <DemoForm />}
            {mode === "flaim" && <FlaimForm />}
          </div>
        </section>
      </main>
    </div>
  );
}

function useCreate() {
  const qc = useQueryClient();
  const nav = useNavigate();
  return useMutation({
    mutationFn: (body: unknown) => api<League>("/api/leagues", { body }),
    onSuccess: (lg) => {
      qc.invalidateQueries({ queryKey: ["leagues"] });
      nav(`/l/${lg.id}`);
    },
  });
}

function EspnForm() {
  const create = useCreate();
  const [leagueId, setLeagueId] = useState("");
  const [season, setSeason] = useState(2027);
  const [s2, setS2] = useState("");
  const [swid, setSwid] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const id = leagueId.match(/leagueId=(\d+)/)?.[1] ?? leagueId.replace(/\D/g, "");
    create.mutate({ source: "espn", season, espn: { league_id: id, espn_s2: s2 || null, swid: swid || null } });
  };
  return (
    <form className="form" onSubmit={submit}>
      <p className="small muted">Courtside copies your league's teams, rosters, scoring and schedule from ESPN and keeps them up to date. It never changes anything on ESPN.</p>
      <ol className="steps">
        <li>Open your league on <a href="https://fantasy.espn.com/basketball/" target="_blank" rel="noreferrer">ESPN Fantasy Basketball</a> in a web browser on a computer.</li>
        <li>Copy the whole address from the top of the browser and paste it into the first box below. It should contain <span className="mono">leagueId=</span> followed by a number.</li>
        <li>Choose the season, leave the espn_s2 and SWID boxes empty and press <strong>Connect league</strong>.</li>
        <li>If ESPN refuses access, your league is private. Follow the cookie steps below, then press <strong>Connect league</strong> again.</li>
      </ol>
      <div className="form-grid">
        <div className="field" style={{ gridColumn: "span 2" }}>
          <label htmlFor="lid">League ID or league URL</label>
          <input id="lid" className="input" required value={leagueId} onChange={(e) => setLeagueId(e.target.value)} placeholder="https://fantasy.espn.com/basketball/league?leagueId=123456" />
        </div>
        <div className="field">
          <label htmlFor="season">Season</label>
          <select id="season" className="select" value={season} onChange={(e) => setSeason(Number(e.target.value))}>
            <option value={2027}>2026–27</option>
            <option value={2026}>2025–26</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="s2">espn_s2 (private leagues)</label>
          <input id="s2" className="input mono" value={s2} onChange={(e) => setS2(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
        <div className="field">
          <label htmlFor="swid">SWID (private leagues)</label>
          <input id="swid" className="input mono" value={swid} onChange={(e) => setSwid(e.target.value)} placeholder="{XXXXXXXX-…}" autoComplete="off" spellCheck={false} />
        </div>
      </div>
      <details className="small">
        <summary>Private league? How to find espn_s2 and SWID</summary>
        <div className="stack">
          <p className="muted">These are two cookies: small values your browser saves to keep you signed in to ESPN. Courtside needs them to read a private league.</p>
          <ol className="steps">
            <li>On a computer, sign in at fantasy.espn.com and open your league.</li>
            <li>Open developer tools: press <strong>F12</strong>, or Cmd+Option+I on a Mac (in Safari, first turn on developer features in Settings &gt; Advanced).</li>
            <li>In Chrome or Edge, open the <strong>Application</strong> tab (it may be hidden behind <strong>»</strong>). In Firefox or Safari, open <strong>Storage</strong>.</li>
            <li>Open <strong>Cookies</strong> and select the espn.com entry.</li>
            <li>Find <span className="mono">espn_s2</span>, double-click its value, copy it and paste it into the espn_s2 box.</li>
            <li>Do the same for <span className="mono">SWID</span>. Keep the curly brackets around it.</li>
          </ol>
          <p className="muted">
            Treat these like a password: anyone who has them could act as you on ESPN, so keep them out of chats and screenshots. Courtside stores them encrypted and uses them to read your league.
            If you later invite people to a private league, the invite code includes them.
          </p>
        </div>
      </details>
      {create.error && <ErrorBox error={create.error} />}
      <div><button className="btn primary" type="submit" disabled={create.isPending}>{create.isPending ? "Reading league…" : "Connect league"}</button></div>
    </form>
  );
}

function FileForm() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const upload = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      fd.append("file", file!);
      fd.append("name", name || file!.name.replace(/\.(csv|json)$/i, ""));
      return api<League>("/api/leagues/import", { form: fd });
    },
    onSuccess: (lg) => {
      qc.invalidateQueries({ queryKey: ["leagues"] });
      nav(`/l/${lg.id}`);
    },
  });
  return (
    <form className="form" onSubmit={(e) => { e.preventDefault(); if (file) upload.mutate(); }}>
      <p className="small muted">
        For leagues from any platform. You list who is on each team, and Courtside gets stats, injuries and the NBA schedule from ESPN.
      </p>
      <ol className="steps">
        <li>Download the <a href={`${serverUrl()}/api/import/example.csv`} target="_blank" rel="noreferrer">example CSV</a> and open it in Excel or Google Sheets.</li>
        <li>Replace the examples with your league: one row per player, with the team name and the player's full name. The <span className="mono">owner</span> and <span className="mono">slot</span> columns are optional.</li>
        <li>Save or download it as a CSV file, choose it below and press <strong>Import league</strong>.</li>
      </ol>
      <p className="tiny faint">
        Names Courtside can't match are listed in the league feed, so check there for typos. Rosters don't update on their own: after a trade or pickup, import a new file, which adds a new league. A JSON roster file also works.
      </p>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="f">File</label>
          <input id="f" type="file" accept=".csv,.json" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </div>
        <div className="field">
          <label htmlFor="fn">League name</label>
          <input id="fn" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="My league" />
        </div>
      </div>
      {upload.error && <ErrorBox error={upload.error} />}
      <div><button className="btn primary" disabled={!file || upload.isPending}>{upload.isPending ? "Importing…" : "Import league"}</button></div>
    </form>
  );
}

function JoinForm() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const join = useMutation({
    mutationFn: (code: string) => api<League>("/api/join-code", { body: { code } }),
    onSuccess: (lg) => {
      qc.invalidateQueries({ queryKey: ["leagues"] });
      nav(`/l/${lg.id}`);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    // A league code (CS1.…) may arrive inside the owner's whole invite message; it's always last.
    const at = text.indexOf("CS1.");
    if (at >= 0) return join.mutate(text.slice(at));
    const c = text.trim().split("/").pop();
    if (c) nav(`/join/${c.toUpperCase()}`);
  };
  return (
    <form className="form" onSubmit={submit}>
      <p className="small muted">
        You don't need to look up a league ID or ESPN cookies. The invite has what Courtside needs.
      </p>
      <ol className="steps">
        <li>Copy the invite your league owner sent you. Copying the whole message is fine.</li>
        <li>Paste it below and press <strong>Join league</strong>.</li>
        <li>If Courtside asks which team is yours, pick it. It remembers your choice.</li>
      </ol>
      <div className="field">
        <label htmlFor="code">Invite code or link</label>
        <textarea id="code" className="input mono code-box" rows={3} value={text} onChange={(e) => setText(e.target.value)}
          placeholder="CS1.… or 7KQ2MZ4P" required spellCheck={false} />
      </div>
      {join.error && <ErrorBox error={join.error} />}
      <div><button className="btn primary" type="submit" disabled={join.isPending}>{join.isPending ? "Connecting league…" : "Join league"}</button></div>
    </form>
  );
}

function DemoForm() {
  const create = useCreate();
  const [teams, setTeams] = useState(10);
  return (
    <div className="form">
      <p className="small muted">
        A practice league for trying Courtside, with no fantasy account needed. Real NBA players are drafted onto sample teams in the order people usually pick them, using the 2026–27 schedule and ESPN's default points scoring.
        Choose how many teams you want, then press <strong>Create demo league</strong>.
      </p>
      <div className="toolbar">
        <label className="field-inline" htmlFor="tc"><span className="label">Teams</span>
          <select id="tc" className="select" value={teams} onChange={(e) => setTeams(Number(e.target.value))}>
            {[8, 10, 12].map((n) => <option key={n}>{n}</option>)}
          </select>
        </label>
        <button className="btn primary" onClick={() => create.mutate({ source: "demo", team_count: teams, name: "Demo League" })} disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create demo league"}
        </button>
      </div>
      {create.error && <ErrorBox error={create.error} />}
    </div>
  );
}

function FlaimForm() {
  const create = useCreate();
  const [token, setToken] = useState("");
  const [platform, setPlatform] = useState("espn");
  const [leagueId, setLeagueId] = useState("");
  return (
    <form className="form" onSubmit={(e) => { e.preventDefault(); create.mutate({ source: "flaim", flaim: { flaim_token: token, platform, league_id: leagueId } }); }}>
      <p className="small muted">
        <Tag tone="warn">Not working</Tag>{" "}
        This experimental option can't connect a league right now. For an ESPN league, use <strong>Connect ESPN</strong>. For Yahoo or Sleeper, use <strong>Import file</strong>.
      </p>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="ft">Access token</label>
          <input id="ft" className="input mono" value={token} onChange={(e) => setToken(e.target.value)} required minLength={10} autoComplete="off" />
        </div>
        <div className="field">
          <label htmlFor="fp">Platform</label>
          <select id="fp" className="select" value={platform} onChange={(e) => setPlatform(e.target.value)}>
            <option value="espn">ESPN</option>
            <option value="yahoo">Yahoo</option>
            <option value="sleeper">Sleeper</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="fl">League ID</label>
          <input id="fl" className="input" value={leagueId} onChange={(e) => setLeagueId(e.target.value)} required />
        </div>
      </div>
      {create.error && <ErrorBox error={create.error} />}
      <div><button className="btn primary" disabled={create.isPending}>{create.isPending ? "Connecting…" : "Connect"}</button></div>
    </form>
  );
}
