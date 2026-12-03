import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLeagueCtx } from "../components/Layout";
import { Markdown } from "../components/Markdown";
import { Empty, ErrorBox, LoadingBlock, Notice, PageHead, Panel, Tag } from "../components/ui";
import { TOOL_LABELS } from "../lib/ai";
import { api, ApiError, isLocalApp } from "../lib/api";
import { useAiStatus } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { AiAnswer, AiStatus, AssistantTradeContext } from "../lib/types";

const PRESETS = [
  { key: "waivers", title: "Waiver pickups", desc: "Best adds for the rest of the season and streams for this week, with who to drop." },
  { key: "matchup", title: "Matchup game plan", desc: "Your win probability, the players who swing it, and moves that raise your odds." },
  { key: "trade_review", title: "Review completed trades", desc: "Lineup impact, league votes and admin rulings from completed trades." },
  { key: "trades", title: "Trade ideas", desc: "Deals that help you and that the other manager could accept, with a pitch to send." },
  { key: "injuries", title: "Injury check", desc: "Who's hurt, what it costs you per week, and who on waivers covers it." },
  { key: "outlook", title: "Season outlook", desc: "Playoff and title odds, strengths and weaknesses, and the single best move." },
  { key: "recap", title: "Power rankings blurbs", desc: "A line of friendly trash talk for every team, built on the rankings." },
];

interface Question {
  prompt?: string;
  preset?: string;
  trade_context?: AssistantTradeContext;
}

interface Turn {
  id: number;
  prompt: string;
  answer?: string;
  error?: string;
  errorStatus?: number;
  request?: Question;
  followUp?: boolean;
  tools?: AiAnswer["tools_used"];
  seconds?: number;
  responseId?: string;
}

const storeKey = (leagueId: string) => `cs.ai.${leagueId}`;
function loadTurns(leagueId: string): Turn[] {
  try {
    const raw = sessionStorage.getItem(storeKey(leagueId));
    return raw ? (JSON.parse(raw) as Turn[]).filter((t) => t.answer || t.error) : [];
  } catch {
    return [];
  }
}
function saveTurns(leagueId: string, turns: Turn[]) {
  try {
    sessionStorage.setItem(storeKey(leagueId), JSON.stringify(turns.slice(-20)));
  } catch {
    /* storage unavailable: the thread just won't survive a reload */
  }
}

/** The user's own OpenAI key: optional when the app has a shared AI service, required when it doesn't. */
function OwnKeyPanel({ status }: { status: AiStatus }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [key, setKey] = useState("");
  const update = (s: AiStatus) => {
    qc.setQueryData(["ai-status"], s);
    setKey("");
  };
  const save = useMutation({
    mutationFn: () => api<AiStatus>("/api/ai/key", { method: "PUT", body: { api_key: key.trim() } }),
    onSuccess: (s) => {
      update(s);
      toast("OpenAI key saved. The assistant now uses it.");
    },
  });
  const remove = useMutation({
    mutationFn: () => api<AiStatus>("/api/ai/key", { method: "DELETE" }),
    onSuccess: (s) => {
      update(s);
      toast("OpenAI key removed.");
    },
    onError: (e: Error) => toast(e.message, "err"),
  });
  if (status.own_key) {
    return (
      <Panel title="Your OpenAI key">
        <div className="form">
          <p className="small">
            The assistant uses your key ending in <span className="mono">…{status.own_key_hint}</span>. Questions go straight to OpenAI and are billed to your account.
          </p>
          <div><button className="btn" onClick={() => remove.mutate()} disabled={remove.isPending}>Remove key</button></div>
        </div>
      </Panel>
    );
  }
  return (
    <Panel title="Your OpenAI key">
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (key.trim()) save.mutate(); }}>
        <p className="small muted">
          {status.shared ? "Optional. Without one, the assistant uses Courtside's shared AI service, which has a daily limit. " : "Paste an OpenAI API key to turn the assistant on. "}
          Create one at <a href="https://platform.openai.com/api-keys" target="_blank" rel="noreferrer">platform.openai.com/api-keys</a>.
        </p>
        <div className="field">
          <label htmlFor="oak">API key</label>
          <input id="oak" className="input mono" type="password" value={key} onChange={(e) => setKey(e.target.value)}
            placeholder="sk-…" autoComplete="off" spellCheck={false} />
          <span className="hint">Stored encrypted {isLocalApp() ? "on this computer" : "on the Courtside server"} and used only for your questions.</span>
        </div>
        {save.error && <ErrorBox error={save.error} />}
        <div><button className="btn primary" type="submit" disabled={!key.trim() || save.isPending}>{save.isPending ? "Checking key…" : "Save key"}</button></div>
      </form>
    </Panel>
  );
}

function Elapsed() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setS((v) => v + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return <span className="mono">{s}s</span>;
}

export default function AssistantPage() {
  const { league } = useLeagueCtx();
  return <AssistantConversation key={league.id} />;
}

function AssistantConversation() {
  const { league, myTeamId, teamName } = useLeagueCtx();
  const status = useAiStatus();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [turns, setTurns] = useState<Turn[]>(() => loadTurns(league.id));
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [quota, setQuota] = useState<AiAnswer["quota"]>(null);
  const lastRef = useRef<HTMLElement>(null);
  const autoAsked = useRef<string | null>(null);
  const inFlight = useRef(false);
  const nextId = useRef(Date.now());

  useEffect(() => {
    saveTurns(league.id, turns);
  }, [league.id, turns]);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView, which React would take as a cleanup.
    lastRef.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [turns.length, busy]);

  const enabled = status.data?.enabled ?? false;
  const previous = [...turns].reverse().find((t) => t.responseId)?.responseId;

  const ask = useCallback(async (q: Question, followUp: boolean, retryId?: number) => {
    if (inFlight.current) return;
    inFlight.current = true;
    const label = q.preset ? PRESETS.find((p) => p.key === q.preset)?.title ?? q.preset : q.prompt ?? "";
    const id = ++nextId.current;
    const pending = { id, prompt: label, request: q, followUp };
    setBusy(true);
    setTurns((ts) => [...ts.filter((t) => t.id !== retryId), pending]);
    try {
      const r = await api<AiAnswer>(`/api/leagues/${league.id}/ai/ask`, {
        body: { ...q, previous_response_id: followUp ? previous ?? null : null },
      });
      setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, answer: r.answer, tools: r.tools_used, seconds: r.seconds, responseId: r.response_id } : t)));
      if (r.quota) setQuota(r.quota);
    } catch (e) {
      setTurns((ts) => ts.map((t) => (t.id === id ? {
        ...t, error: e instanceof Error ? e.message : String(e), errorStatus: e instanceof ApiError ? e.status : undefined,
      } : t)));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }, [league.id, previous]);

  // Links from other pages (?ask=… or ?preset=…) start a fresh question once.
  useEffect(() => {
    const prompt = params.get("ask")?.slice(0, 2000);
    const preset = params.get("preset") ?? undefined;
    if (autoAsked.current === location.key || !enabled || busy || (!prompt && !preset)) return;
    autoAsked.current = location.key;
    const next = new URLSearchParams(params);
    next.delete("ask");
    next.delete("preset");
    const tradeContext = (location.state as { tradeContext?: AssistantTradeContext } | null)?.tradeContext;
    setParams(next, { replace: true, state: null });
    void ask(prompt ? { prompt, trade_context: tradeContext } : { preset }, false);
  }, [params, enabled, busy, ask, setParams, location.key, location.state]);

  const submit = () => {
    const prompt = draft.trim();
    if (!prompt || busy) return;
    setDraft("");
    void ask({ prompt }, true);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };
  const reset = () => {
    setTurns([]);
    setDraft("");
  };

  const offMessage = isLocalApp()
    ? "The assistant needs an OpenAI key. Add yours under Your OpenAI key."
    : "The assistant isn't set up on this server yet. Add your own OpenAI key under Your OpenAI key, or the server owner can set one up for everyone (see docs/AI.md).";
  const via = status.data?.own_key ? "with your key" : status.data?.mode === "proxy" ? "through Courtside's AI service" : "with the server's key";

  return (
    <div className="stack">
      <PageHead title="Assistant"
        desc="Ask about your league or get an explanation of Courtside's projections, simulations and trade results."
        actions={turns.length > 0 && <button className="btn" onClick={reset} disabled={busy}>New conversation</button>} />
      {status.data && !enabled && <Notice level="warn">{offMessage}</Notice>}
      {status.error && <div className="stack">
        <ErrorBox error={status.error} />
        <div><button className="btn" onClick={() => void status.refetch()} disabled={status.isFetching}>Check assistant status again</button></div>
      </div>}
      {enabled && myTeamId == null && (
        <Notice level="warn">
          You haven't claimed a team in this league, so answers can't be about your roster. <Link to={`/l/${league.id}/team`}>Pick your team</Link> once and Courtside remembers it.
        </Notice>
      )}

      <div className="grid cols-main">
        <Panel title={myTeamId != null ? `Conversation · ${teamName(myTeamId)}` : "Conversation"} className="assistant">
          {status.isLoading && <LoadingBlock rows={3} />}
          {turns.length === 0 && !status.isLoading && (
            <Empty title="Ask about your league">
Pick a quick question or type your own, like "Who should I stream on Thursday?" or "Analyze this trade: my Player A for their Player B."
            </Empty>
          )}
          <div className="transcript" aria-live="polite">
            {turns.map((t, i) => (
              <article key={t.id} className="turn" ref={i === turns.length - 1 ? lastRef : undefined}>
                <div className="turn-q"><span className="who">You</span><span>{t.prompt}</span></div>
                {t.answer && <Markdown text={t.answer} />}
                {t.error && <Notice level="error">{t.error}</Notice>}
                {t.error && t.request && (
                  <div><button className="btn" disabled={!enabled || busy}
                    onClick={() => void ask(t.request!, t.errorStatus !== 409 && !!t.followUp, t.id)}>
                    {t.errorStatus === 409 ? "Ask as a new question" : "Retry question"}
                  </button></div>
                )}
                {t.error && status.data?.mode === "proxy" && (
                  <p className="small muted">You can also add your own OpenAI key (Your OpenAI key panel) to skip the shared service.</p>
                )}
                {!t.answer && !t.error && (
                  <div className="turn-wait">
                    <span className="small muted">Running Courtside's numbers… <Elapsed /></span>
                    <LoadingBlock rows={3} />
                  </div>
                )}
                {t.tools && (
                  <div className="turn-foot">
                    <span className="faint">Ran</span>
                    {t.tools.length === 0 && <span className="faint">no tools</span>}
                    {[...new Map(t.tools.map((u) => [u.name, u])).values()].map((u) => (
                      <Tag key={u.name} tone={u.ok ? undefined : "warn"}>{TOOL_LABELS[u.name] ?? u.name}</Tag>
                    ))}
                    {t.seconds != null && <span className="faint mono">{t.seconds.toFixed(1)}s</span>}
                  </div>
                )}
              </article>
            ))}
          </div>
          <div className="composer">
            <textarea className="input" rows={3} value={draft} maxLength={2000} disabled={!enabled}
              placeholder={previous ? "Ask a follow-up, or start a new conversation" : "Ask anything about your team, matchups, waivers or trades"}
              onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} aria-label="Question" />
            <div className="row between">
              <span className="small faint">
                {quota ? `${quota.device_used} of ${quota.device_limit} AI calls used today on this computer` : "Enter to send, Shift+Enter for a new line"}
              </span>
              <button className="btn primary" onClick={submit} disabled={!enabled || busy || !draft.trim()}>{busy ? "Working…" : "Ask"}</button>
            </div>
          </div>
        </Panel>

        <div className="stack">
          {status.data && !enabled && <OwnKeyPanel status={status.data} />}
          <Panel title="Quick questions" flush>
            <ul className="list presets">
              {PRESETS.filter((p) => !status.data || status.data.presets.includes(p.key)).map((p) => (
                <li key={p.key}>
                  <button className="preset" disabled={!enabled || busy} onClick={() => void ask({ preset: p.key }, false)}>
                    <strong>{p.title}</strong>
                    <span className="small muted">{p.desc}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="What it can look up">
            <ul className="steps">
              <li>Standings, power scores and playoff odds</li>
              <li>Any roster, its weak spots and upcoming schedule</li>
              <li>Free agents by rest-of-season value or games this week</li>
              <li>Waiver moves simulated against your real lineup</li>
              <li>Trade evaluation and the trade finder</li>
              <li>The league's trades, the league vote and the admin's rulings</li>
              <li>Matchup simulations, including benching players</li>
              <li>Recent news and injuries (context only)</li>
            </ul>
            <p className="panel-foot">Your question and the tool results needed to answer it are sent to OpenAI {via}. Nothing else from your league leaves the app.</p>
          </Panel>
          {status.data && enabled && <OwnKeyPanel status={status.data} />}
        </div>
      </div>
    </div>
  );
}
