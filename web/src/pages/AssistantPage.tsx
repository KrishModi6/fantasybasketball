import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowRight, ArrowUp, ArrowUpRight, AudioLines, ClipboardCheck, Copy, Crosshair, Flag, History, LayoutGrid, LoaderCircle, MessageCircle, Plus, RotateCcw, Settings2, ShieldCheck, Trash2, Trophy } from "lucide-react";
import { useLeagueCtx } from "../components/Layout";
import { Markdown } from "../components/Markdown";
import { Dialog, ErrorBox, Notice, Tag } from "../components/ui";
import { TOOL_LABELS } from "../lib/ai";
import { assistantFollowUps, assistantHistoryKey, loadAssistantHistory, newThreadId, saveAssistantHistory, updateAssistantThread } from "../lib/assistantHistory";
import type { AssistantHistory, AssistantQuestion, AssistantTurn } from "../lib/assistantHistory";
import { api, ApiError, isLocalApp } from "../lib/api";
import { useAuth } from "../lib/auth";
import { shortDate } from "../lib/format";
import { useAiStatus } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { AiAnswer, AiStatus, AssistantTradeContext } from "../lib/types";
import "./AssistantPage.css";

const PRESETS = [
  { key: "matchup", title: "Matchup game plan", desc: "Your win probability, the players who swing it, and moves that raise your odds.", icon: Crosshair, team: true, featured: true },
  { key: "waivers", title: "Waiver pickups", desc: "Best adds for the rest of the season and streams for this week, with who to drop.", icon: Plus, team: true, featured: true },
  { key: "trades", title: "Trade ideas", desc: "Get a send, counter, or hold decision based on both lineups.", icon: ArrowRight, team: true, featured: true },
  { key: "injuries", title: "Injury check", desc: "Who's hurt, expected games missed, and which waiver moves are worth making.", icon: Activity, team: true },
  { key: "outlook", title: "Season outlook", desc: "Playoff and title odds, strengths and weaknesses, and the single best move.", icon: Trophy, team: true },
  { key: "trade_review", title: "Review completed trades", desc: "Lineup impact, league votes and admin rulings from completed trades.", icon: ClipboardCheck },
  { key: "recap", title: "Power rankings blurbs", desc: "A line of friendly trash talk for every team, built on the rankings.", icon: MessageCircle },
  { key: "rankings_recap", title: "Rankings recap", desc: "A quick read on every team's record and playoff outlook.", icon: AudioLines },
];

// Public pages on GitHub, which open in the browser. Nothing from the answer goes in the link.
const REPORT_URL = "https://github.com/KrishModi6/fantasybasketball/issues/new?template=ai_answer.yml";
const PRIVACY_URL = "https://github.com/KrishModi6/fantasybasketball/blob/main/docs/PRIVACY.md";

const TRADE_ACTION = {
  send: "Consider sending",
  counter: "Revise the package",
  hold: "Hold your roster",
};

function PersonalKeySettings({ status }: { status: AiStatus }) {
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
      <div className="stack">
        <p>Using the key ending in <span className="mono">…{status.own_key_hint}</span>. OpenAI bills questions to your account.</p>
        <div><button className="btn" onClick={() => remove.mutate()} disabled={remove.isPending}>Remove key</button></div>
      </div>
    );
  }
  return (
    <form className="form" onSubmit={(e) => { e.preventDefault(); if (key.trim() && !save.isPending) save.mutate(); }}>
      <p className="muted">
        {status.shared ? "You can use a personal key to have OpenAI bill questions to your account." : "Connect a personal key to enable the assistant."}{" "}
        <a href="https://platform.openai.com/api-keys" target="_blank" rel="noreferrer">Create an OpenAI key <ArrowUpRight size={12} aria-hidden="true" /></a>
      </p>
      <div className="field">
        <label htmlFor="assistant-api-key">OpenAI API key</label>
        <input id="assistant-api-key" className="input mono" type="password" value={key} onChange={(e) => setKey(e.target.value)}
          placeholder="sk-…" autoComplete="off" spellCheck={false} />
        <span className="hint">Stored encrypted {isLocalApp() ? "on this computer" : "on the Courtside server"}.</span>
      </div>
      {save.error && <ErrorBox error={save.error} />}
      <div><button className="btn primary" type="submit" disabled={!key.trim() || save.isPending}>{save.isPending ? "Checking key…" : "Save key"}</button></div>
    </form>
  );
}

function Elapsed() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setS((v) => v + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return <span className="mono" aria-hidden="true">{s}s</span>;
}

function QuickQuestions({ presets, hasTeam, busy, compact = false, onAsk, onClose }: {
  presets: typeof PRESETS; hasTeam: boolean; busy: boolean; compact?: boolean;
  onAsk: (preset: string) => void; onClose?: () => void;
}) {
  const shortcuts = useRef<HTMLElement>(null);
  useEffect(() => {
    if (compact) shortcuts.current?.querySelector<HTMLButtonElement>("button:enabled")?.focus();
  }, [compact]);
  const renderQuestion = ({ key, title, desc, icon: Icon, team }: typeof PRESETS[number]) => (
    <button key={key} className="assistant-prompt" type="button" onClick={() => onAsk(key)}
      disabled={busy || (team && !hasTeam)} aria-label={title} aria-describedby={compact ? undefined : `assistant-prompt-${key}`}>
      <span className="assistant-prompt-icon"><Icon size={18} strokeWidth={1.8} aria-hidden="true" /></span>
      <span className="assistant-prompt-text">
        <strong>{title}</strong>
        {!compact && <span id={`assistant-prompt-${key}`}>{desc}</span>}
      </span>
      <ArrowUpRight className="assistant-prompt-arrow" size={16} aria-hidden="true" />
    </button>
  );
  const featured = presets.filter((p) => p.featured);
  const more = presets.filter((p) => !p.featured);
  return (
    <section className={`assistant-prompts${compact ? " assistant-prompts-compact" : ""}`} ref={shortcuts}
      id="assistant-quick-questions" aria-label="Quick questions" onKeyDown={(event) => {
        if (event.key === "Escape" && onClose) {
          event.preventDefault();
          onClose();
        }
      }}>
      {!compact && <h2 className="section">Quick questions</h2>}
      {compact ? <div className="assistant-prompt-grid">{presets.map(renderQuestion)}</div> : (
        <>
          {featured.length > 0 && <div className="assistant-prompt-grid assistant-prompt-featured">{featured.map(renderQuestion)}</div>}
          {more.length > 0 && <div className="assistant-prompt-grid">{more.map(renderQuestion)}</div>}
        </>
      )}
    </section>
  );
}

function ConversationHistory({ history, saved, onOpen, onRemove, onClose }: {
  history: AssistantHistory; saved: boolean; onOpen: (id: string) => void; onRemove: (id: string) => void; onClose: () => void;
}) {
  const [removing, setRemoving] = useState<string | null>(null);
  return (
    <Dialog title="Conversation history" onClose={onClose} className="assistant-history-dialog">
      {!saved && <Notice level="warn">History couldn’t be saved on this device.</Notice>}
      {saved && <p className="small muted">Your 20 most recent conversations for this league are kept on this device.</p>}
      {history.threads.length ? (
        <ul className="assistant-history-list">
          {history.threads.map((thread) => (
            <li key={thread.id}>
              <div className="assistant-history-row">
                <button type="button" className="btn assistant-history-chat" aria-current={thread.id === history.activeId}
                  onClick={() => onOpen(thread.id)}>
                  <span>{thread.title}</span>
                  <small>{shortDate(thread.updatedAt)}</small>
                </button>
                <button type="button" className="btn ghost icon" aria-label={`Delete conversation ${thread.title}`}
                  onClick={() => setRemoving(thread.id)}><Trash2 aria-hidden="true" /></button>
              </div>
              {removing === thread.id && (
                <div className="assistant-history-confirm">
                  <span>Remove this conversation from this device?</span>
                  <button type="button" className="btn" autoFocus onClick={() => setRemoving(null)}>Cancel</button>
                  <button type="button" className="btn danger" onClick={() => { onRemove(thread.id); setRemoving(null); }}>Delete</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : <p className="muted">No conversations yet.</p>}
      <div><button type="button" className="btn" onClick={onClose}>Done</button></div>
    </Dialog>
  );
}

export default function AssistantPage() {
  const { league } = useLeagueCtx();
  const { user } = useAuth();
  if (!user) return null;
  const scope = assistantHistoryKey(user.id, league.id);
  return <AssistantConversation key={scope} scope={scope} />;
}

function AssistantConversation({ scope }: { scope: string }) {
  const { league, myTeamId, teamName } = useLeagueCtx();
  const toast = useToast();
  const status = useAiStatus();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [history, setHistory] = useState(() => loadAssistantHistory(scope, isLocalApp() ? league.id : undefined));
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [quota, setQuota] = useState<AiAnswer["quota"]>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historySaved, setHistorySaved] = useState(true);
  const [promptsOpen, setPromptsOpen] = useState(false);
  const latestQuestion = useRef<HTMLParagraphElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const quickQuestionsToggle = useRef<HTMLButtonElement>(null);
  const autoAsked = useRef<string | null>(null);
  const inFlight = useRef(false);
  const storedHistory = useRef<AssistantHistory | null>(null);
  const nextId = useRef(Math.max(Date.now(), ...history.threads.flatMap((thread) => thread.turns.map((turn) => turn.id))));
  const closeSettings = useCallback(() => setSettingsOpen(false), []);
  const closeHistory = useCallback(() => setHistoryOpen(false), []);
  const turns = history.threads.find((t) => t.id === history.activeId)?.turns ?? [];

  useEffect(() => {
    const saved = saveAssistantHistory(scope, history, storedHistory.current);
    if (saved) storedHistory.current = history;
    setHistorySaved(saved);
  }, [scope, history]);
  useEffect(() => {
    latestQuestion.current?.scrollIntoView?.({ block: "nearest" });
  }, [turns.at(-1)?.id]);

  const enabled = status.data?.enabled ?? false;
  const previous = [...turns].reverse().find((t) => t.responseId)?.responseId;
  const empty = turns.length === 0;
  const last = turns.at(-1);
  const followUps = enabled && !busy && last ? assistantFollowUps(last) : [];
  const claimedTeam = myTeamId != null ? teamName(myTeamId) : null;
  const availablePresets = PRESETS.filter((p) => status.data?.presets.includes(p.key));

  const ask = useCallback(async (q: AssistantQuestion, { previousResponseId = null, retryId, fresh = false }: {
    previousResponseId?: string | null; retryId?: number; fresh?: boolean;
  } = {}) => {
    if (inFlight.current) return;
    inFlight.current = true;
    const label = q.preset ? PRESETS.find((p) => p.key === q.preset)?.title ?? q.preset : q.prompt ?? "";
    const threadId = (!fresh && history.activeId) || newThreadId();
    const id = ++nextId.current;
    const pending = { id, prompt: label, request: q, previousResponseId };
    setPromptsOpen(false);
    setBusy(true);
    setHistory((state) => updateAssistantThread(state, threadId, (ts) => [...ts.filter((t) => t.id !== retryId), pending], true));
    try {
      const r = await api<AiAnswer>(`/api/leagues/${league.id}/ai/ask`, {
        body: { ...q, previous_response_id: previousResponseId },
      });
      setHistory((state) => updateAssistantThread(state, threadId, (ts) => ts.map((t) => t.id === id ? {
        ...t, answer: r.answer, tradeAdvice: r.trade_advice, tools: r.tools_used, seconds: r.seconds, responseId: r.response_id,
      } : t)));
      if (r.quota) setQuota(r.quota);
    } catch (e) {
      setHistory((state) => updateAssistantThread(state, threadId, (ts) => ts.map((t) => t.id === id ? {
        ...t, error: e instanceof Error ? e.message : String(e), errorStatus: e instanceof ApiError ? e.status : undefined,
      } : t)));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }, [history.activeId, league.id]);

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
    void ask(prompt ? { prompt, trade_context: tradeContext } : { preset }, { fresh: true });
  }, [params, enabled, busy, ask, setParams, location.key, location.state]);

  const submit = () => {
    const prompt = draft.trim();
    if (!enabled || !prompt || busy) return;
    setDraft("");
    void ask({ prompt }, { previousResponseId: previous });
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const openThread = (id: string | null) => {
    setHistory((state) => ({ ...state, activeId: id }));
    setDraft("");
    setPromptsOpen(false);
    closeHistory();
  };
  const reset = () => {
    openThread(null);
    composer.current?.focus({ preventScroll: true });
  };
  const removeThread = (id: string) => {
    if (history.activeId === id) setDraft("");
    setHistory((state) => ({
      activeId: state.activeId === id ? null : state.activeId,
      threads: state.threads.filter((thread) => thread.id !== id),
    }));
  };
  const copyAnswer = async (turn: AssistantTurn) => {
    if (!turn.answer) return;
    const tradeAdvice = turn.tradeAdvice;
    const text = tradeAdvice ? `${TRADE_ACTION[tradeAdvice.action]}. ${tradeAdvice.reason}\n\n${turn.answer}` : turn.answer;
    try {
      await navigator.clipboard.writeText(text);
      toast("Answer copied.");
    } catch {
      toast("Couldn't copy the answer. Select the text to copy it.", "err");
    }
  };
  const connection = status.isLoading ? "Checking connection…" : status.error ? "Connection check failed"
    : !enabled ? "Setup required" : status.data?.own_key ? "Personal key"
      : status.data?.mode === "proxy" ? "Shared service" : "Server key";
  const via = status.data?.own_key ? "with your key" : status.data?.mode === "proxy" ? "through Courtside's AI service" : "with the server's key";
  const runPreset = (preset: string) => {
    composer.current?.focus({ preventScroll: true });
    void ask({ preset }, { fresh: true });
  };
  const closePrompts = () => {
    setPromptsOpen(false);
    quickQuestionsToggle.current?.focus();
  };

  return (
    <div className="assistant-screen">
      <header className="assistant-header">
        <div className="assistant-heading">
          <h1>Assistant</h1>
          {claimedTeam && <span className="assistant-team">{claimedTeam}</span>}
        </div>
        <div className="assistant-header-actions">
          {!empty && <button className="btn" onClick={reset} disabled={busy}><Plus aria-hidden="true" /> New conversation</button>}
          <button className="btn" aria-haspopup="dialog" onClick={() => setHistoryOpen(true)}>
            <History aria-hidden="true" /> History
          </button>
          <button className="btn assistant-settings-button" aria-haspopup="dialog" onClick={() => setSettingsOpen(true)}>
            <Settings2 aria-hidden="true" /> Settings
          </button>
        </div>
      </header>
      {status.error && (
        <div className="stack">
          <ErrorBox error={status.error} />
          <div><button className="btn" onClick={() => void status.refetch()} disabled={status.isFetching}>Retry connection</button></div>
        </div>
      )}
      {status.data && !enabled && !status.error && (
        <Notice level="warn">
          <div className="assistant-notice-row">
            <span>Connect an OpenAI key to use the assistant.</span>
            <button className="btn" onClick={() => setSettingsOpen(true)}>Set up assistant</button>
          </div>
        </Notice>
      )}
      {enabled && !claimedTeam && (
        <Notice level="warn">
          <Link to={`/l/${league.id}/team`}>Choose your team</Link> to get advice about your lineup and roster.
        </Notice>
      )}

      <div className={`assistant-workspace${empty ? " assistant-workspace-empty" : ""}`}>
        {empty ? (
          <div className="assistant-intro">
            <div className="assistant-court" aria-hidden="true">
              <span className="assistant-court-arc" />
              <span className="assistant-court-key" />
            </div>
            <div className="assistant-intro-copy">
              <h2>What’s your next move?</h2>
              <p>Get lineup, waiver, and trade advice based on your league’s numbers.</p>
            </div>
          </div>
        ) : (
          <section className="assistant-transcript" role="log" aria-label="Conversation">
            {turns.map((t, i) => (
              <article className="assistant-turn" key={t.id}>
                <p className="assistant-question" ref={i === turns.length - 1 ? latestQuestion : undefined}>
                  <span className="sr-only">You asked </span>{t.prompt}
                </p>
                <div className="assistant-answer">
                  <div className="assistant-answer-head">
                    <span className="assistant-answer-icon"><AudioLines size={17} aria-hidden="true" /></span>
                    <strong>Courtside</strong>
                    <Tag>AI</Tag>
                    {t.answer && (
                      <span className="assistant-answer-actions">
                        <button className="btn ghost icon" aria-label="Copy answer" title="Copy answer" onClick={() => void copyAnswer(t)}>
                          <Copy aria-hidden="true" />
                        </button>
                        <a className="btn ghost icon" href={REPORT_URL} target="_blank" rel="noreferrer"
                          aria-label="Report answer" title="Report a wrong or inappropriate answer">
                          <Flag aria-hidden="true" />
                        </a>
                      </span>
                    )}
                  </div>
                  {t.tradeAdvice && (
                    <div className={`assistant-decision assistant-decision-${t.tradeAdvice.action}`}>
                      <strong>{TRADE_ACTION[t.tradeAdvice.action]}.</strong> {t.tradeAdvice.reason}
                    </div>
                  )}
                  {t.answer && <Markdown text={t.answer} />}
                  {t.error && <Notice level="error">{t.error}</Notice>}
                  {t.error && t.request && (
                    <div>
                      <button className="btn" disabled={!enabled || busy}
                        onClick={() => void ask(t.request!, {
                          retryId: t.id, previousResponseId: t.errorStatus === 409 ? null
                            : t.previousResponseId ?? (t.followUp ? previous ?? null : null),
                        })}>
                        <RotateCcw aria-hidden="true" /> {t.errorStatus === 409 ? "Ask as a new question" : "Retry question"}
                      </button>
                    </div>
                  )}
                  {!t.answer && !t.error && (
                    <div className="assistant-wait"><LoaderCircle aria-hidden="true" /> <span>Checking your league’s numbers…</span> <Elapsed /></div>
                  )}
                  {t.tools && t.tools.length > 0 && (
                    <footer className="assistant-evidence">
                      <span>Calculations</span>
                      {[...new Map(t.tools.map((u) => [u.name, u])).values()].map((u) => (
                        <Tag key={u.name} tone={u.ok ? undefined : "warn"}>{TOOL_LABELS[u.name] ?? u.name}{!u.ok && " unavailable"}</Tag>
                      ))}
                      {t.seconds != null && <span className="assistant-runtime mono">{t.seconds.toFixed(1)}s</span>}
                    </footer>
                  )}
                  {i === turns.length - 1 && followUps.length > 0 && (
                    <div className="assistant-followups" role="group" aria-label="Follow-up questions">
                      {followUps.map((prompt) => (
                        <button type="button" className="btn" key={prompt}
                          onClick={() => void ask({ prompt }, { previousResponseId: t.responseId })}>
                          {prompt} <ArrowRight aria-hidden="true" />
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </article>
            ))}
          </section>
        )}
        <div className="assistant-dock">
          {!empty && promptsOpen && enabled && availablePresets.length > 0 && (
            <QuickQuestions presets={availablePresets} hasTeam={claimedTeam != null} busy={busy} compact onAsk={runPreset} onClose={closePrompts} />
          )}
          <form className="assistant-composer" onSubmit={(event) => { event.preventDefault(); submit(); }}>
            <textarea ref={composer} id="assistant-question" rows={empty ? 2 : 1} value={draft} maxLength={2000} disabled={!enabled}
              placeholder={status.isLoading ? "Checking the assistant connection…" : !enabled ? "Connect a key in Settings to ask a question"
                : previous ? "Ask a follow-up…" : "e.g. Who should I start in my last flex spot?"}
              onChange={(event) => setDraft(event.target.value)} onKeyDown={onKey} aria-label="Question" />
            <div className="assistant-composer-actions">
              <div className="assistant-composer-hints">
                {!empty && enabled && availablePresets.length > 0 && (
                  <button type="button" className="btn ghost" ref={quickQuestionsToggle}
                    aria-controls={promptsOpen ? "assistant-quick-questions" : undefined}
                    aria-expanded={promptsOpen} onClick={() => setPromptsOpen(!promptsOpen)} disabled={busy}>
                    <LayoutGrid aria-hidden="true" /> Quick questions
                  </button>
                )}
                {enabled && <span className="assistant-shortcut">Enter to send <span>·</span> Shift+Enter for a new line</span>}
              </div>
              {draft.length > 1800 && <span className="assistant-counter mono">{draft.length}/2000</span>}
              <button className="btn primary assistant-send" type="submit" disabled={!enabled || busy || !draft.trim()}>
                {busy ? <LoaderCircle className="assistant-spinner" aria-hidden="true" /> : <ArrowUp aria-hidden="true" />}
                {busy ? "Working…" : "Ask"}
              </button>
            </div>
          </form>
          <div className="assistant-connection">
            <span className={`assistant-status-dot${enabled && !status.error ? " is-connected" : ""}`} />
            <span>{connection}</span>
            {quota && status.data?.mode === "proxy" && <span className="assistant-quota">{quota.device_used} of {quota.device_limit} calls used today</span>}
          </div>
          <p className="assistant-ai-note">
            Answers are written by AI and can be wrong. Your question and league details go to OpenAI. <a href={PRIVACY_URL} target="_blank" rel="noreferrer">Privacy</a>
          </p>
        </div>
      </div>
      {empty && enabled && availablePresets.length > 0 && (
        <QuickQuestions presets={availablePresets} hasTeam={claimedTeam != null} busy={busy} onAsk={runPreset} />
      )}
      {historyOpen && (
        <ConversationHistory history={history} saved={historySaved} onOpen={openThread} onRemove={removeThread} onClose={closeHistory} />
      )}
      {settingsOpen && (
        <Dialog title="Assistant settings" onClose={closeSettings} className="assistant-settings-dialog">
          <div className="stack">
            <strong>{connection}</strong>
            {status.data && <PersonalKeySettings status={status.data} />}
            <p className="assistant-privacy"><ShieldCheck size={16} aria-hidden="true" /> <span>
              When you ask a question, its text and the league details used to answer it, including team and manager names, go to OpenAI
              {enabled ? ` ${via}` : ""}. Conversation history is stored on this device for your account and league.
            </span></p>
            <div><button className="btn" onClick={closeSettings}>Done</button></div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
