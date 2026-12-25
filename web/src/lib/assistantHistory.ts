import type { AiAnswer, AssistantTradeContext } from "./types";

export interface AssistantQuestion {
  prompt?: string;
  preset?: string;
  trade_context?: AssistantTradeContext;
}

export interface AssistantTurn {
  id: number;
  prompt: string;
  answer?: string;
  tradeAdvice?: AiAnswer["trade_advice"];
  error?: string;
  errorStatus?: number;
  request?: AssistantQuestion;
  followUp?: boolean;
  previousResponseId?: string | null;
  tools?: AiAnswer["tools_used"];
  seconds?: number;
  responseId?: string;
}

export interface AssistantThread {
  id: string;
  title: string;
  updatedAt: string;
  turns: AssistantTurn[];
}

export interface AssistantHistory {
  activeId: string | null;
  threads: AssistantThread[];
}

const MAX_THREADS = 20;
const MAX_TURNS = 20;
const readJson = <T>(raw: string | null) => raw ? JSON.parse(raw) as T : null;
const threadPrefix = (key: string) => `${key}:thread:`;
export const assistantHistoryKey = (userId: string, leagueId: string) => `cs.assistant:${JSON.stringify([userId, leagueId])}`;

export function newThreadId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

export function loadAssistantHistory(key: string, legacyLeagueId?: string): AssistantHistory {
  try {
    const prefix = threadPrefix(key);
    const threads = Object.keys(localStorage)
      .filter((item) => item.startsWith(prefix))
      .flatMap((item) => {
        try {
          const thread = readJson<AssistantThread>(localStorage.getItem(item));
          if (!thread || thread.id !== item.slice(prefix.length) || typeof thread.title !== "string"
            || Number.isNaN(Date.parse(thread.updatedAt)) || !Array.isArray(thread.turns)) return [];
          const turns = thread.turns.flatMap((turn) => {
            if (!turn || typeof turn.id !== "number" || typeof turn.prompt !== "string") return [];
            if (turn.answer || turn.error) return [turn];
            return turn.request ? [{ ...turn, error: "The request was interrupted. You can retry it." }] : [];
          });
          return turns.length ? [{ ...thread, turns }] : [];
        } catch {
          return [];
        }
      })
      .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    const selected = localStorage.getItem(`${key}:active`);
    if (threads.length || selected !== null) {
      const active = selected === "" ? null : threads.find((t) => t.id === selected) ?? threads[0];
      const retained = threads.slice(0, MAX_THREADS);
      if (active && !retained.includes(active)) retained[MAX_THREADS - 1] = active;
      return { activeId: active?.id ?? null, threads: retained };
    }
  } catch {
    // The current conversation still works when local storage is unavailable.
  }
  try {
    if (legacyLeagueId) {
      const turns = readJson<AssistantTurn[]>(sessionStorage.getItem(`cs.ai.${legacyLeagueId}`))
        ?.filter((t) => t && (t.answer || t.error));
      if (turns?.length) {
        const id = newThreadId();
        return { activeId: id, threads: [{ id, title: turns[0]!.prompt, updatedAt: new Date().toISOString(), turns }] };
      }
    }
  } catch {
    // Ignore inaccessible or invalid legacy data.
  }
  return { activeId: null, threads: [] };
}

export function saveAssistantHistory(key: string, history: AssistantHistory, previous: AssistantHistory | null): boolean {
  try {
    const prefix = threadPrefix(key);
    for (const thread of history.threads) {
      if (!previous?.threads.includes(thread)) {
        localStorage.setItem(prefix + thread.id, JSON.stringify(thread));
      }
    }
    for (const thread of previous?.threads ?? []) {
      if (!history.threads.some((t) => t.id === thread.id)) localStorage.removeItem(prefix + thread.id);
    }
    if (previous?.activeId !== history.activeId) localStorage.setItem(`${key}:active`, history.activeId ?? "");
    return true;
  } catch {
    return false;
  }
}

/** Deletes a league's conversations, once the league itself is gone and nothing else can reach them. */
export function deleteAssistantHistory(userId: string, leagueId: string) {
  const key = assistantHistoryKey(userId, leagueId);
  try {
    for (const item of Object.keys(localStorage)) if (item.startsWith(`${key}:`)) localStorage.removeItem(item);
    sessionStorage.removeItem(`cs.ai.${leagueId}`);
  } catch {
    // Storage that can't be reached holds no conversations.
  }
}

export function updateAssistantThread(
  history: AssistantHistory,
  id: string,
  update: (turns: AssistantTurn[]) => AssistantTurn[],
  activate = false,
): AssistantHistory {
  const existing = history.threads.find((t) => t.id === id);
  if (!existing && !activate) return history;
  const turns = update(existing?.turns ?? []);
  const thread = { id, title: existing?.title ?? turns[0]!.prompt, turns: turns.slice(-MAX_TURNS), updatedAt: new Date().toISOString() };
  return {
    activeId: activate ? id : history.activeId,
    threads: [thread, ...history.threads.filter((t) => t.id !== id)].slice(0, MAX_THREADS),
  };
}

export function assistantFollowUps(turn: AssistantTurn): string[] {
  if (!turn.responseId || !turn.answer) return [];
  if (turn.tradeAdvice?.action === "hold") return ["What would make this trade worth it?", "Find a better alternative for my roster"];
  if (turn.tradeAdvice?.action === "counter") return ["What would a fair counteroffer look like?", "Which player should I keep out of the deal?"];
  if (turn.tradeAdvice?.action === "send") return ["Draft a message to the other manager", "What’s the biggest risk before I send it?"];

  const tools = new Set(turn.tools?.filter((tool) => tool.ok).map((tool) => tool.name));
  if (tools.has("simulate_matchup") || tools.has("lineup_choices")) {
    return ["Which start-or-sit decision matters most?", "What changes if my highest-risk starter sits?"];
  }
  if (tools.has("waiver_recommendations")) return ["Which add helps me most long term?", "What’s the lowest-cost stream this week?"];
  if (tools.has("league_overview")) return ["What’s my biggest edge?", "What change could improve my playoff outlook?"];
  return [];
}
