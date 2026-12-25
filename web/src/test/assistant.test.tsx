import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../lib/api";
import { assistantHistoryKey, deleteAssistantHistory } from "../lib/assistantHistory";
import { reportUrl } from "../lib/support";
import AssistantPage from "../pages/AssistantPage";

const request = vi.hoisted(() => vi.fn());
const account = vi.hoisted(() => ({ id: "test-user" }));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: account }) }));
vi.mock("../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/api")>(),
  api: request,
}));
vi.mock("../lib/queries", () => ({
  useAiStatus: () => ({ data: { enabled: true, mode: "proxy", shared: true, presets: [
    "matchup", "waivers", "trades", "injuries", "outlook", "trade_review", "recap", "rankings_recap",
  ] } }),
}));
vi.mock("../components/Layout", () => ({
  useLeagueCtx: () => ({ league: { id: "assistant-test" }, myTeamId: 1, teamName: () => "My Team" }),
}));

const target = { kind: "target", team_id: 2, partner_id: 3, players: ["17"], counts: [2] };
const shop = { kind: "shop", team_id: 2, partner_id: null, players: ["9"], counts: [1, 3] };
const answer = (text: string, id = "resp_1") => ({ answer: text, response_id: id, tools_used: [], seconds: 1 });

function show(search = "?ask=Explain+this+target") {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[{ pathname: "/assistant", search, state: { tradeContext: target } }]}>
        <Link to="/assistant?ask=Explain+this+shop" state={{ tradeContext: shop }}>Next trade search</Link>
        <AssistantPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  delete window.courtside;
  account.id = "test-user";
  request.mockReset();
});

it("keeps each linked trade search's exact settings when a second link opens in the same assistant", async () => {
  request.mockResolvedValueOnce(answer("Target result")).mockResolvedValueOnce(answer("Shop result"));
  show();
  await screen.findByText("Target result");
  fireEvent.click(screen.getByRole("link", { name: "Next trade search" }));
  await screen.findByText("Shop result");
  expect(request.mock.calls.map(([, args]) => args.body.trade_context)).toEqual([target, shop]);
  expect(request.mock.calls.map(([, args]) => args.body.previous_response_id)).toEqual([null, null]);
});

it("says answers are AI's, and lets people report one without sending it anywhere", async () => {
  request.mockResolvedValueOnce(answer("Start Player A over Player B"));
  show();
  await screen.findByText("Start Player A over Player B");
  expect(screen.getByText(/written by AI and can be wrong/)).toHaveTextContent("go to OpenAI");
  const report = screen.getByRole("link", { name: "Report answer" });
  expect(report).toHaveAttribute("href", expect.stringMatching(/\/issues\/new\?template=ai_answer\.yml$/));
});

it("can retry an expired follow-up as a fresh question", async () => {
  request.mockResolvedValueOnce(answer("Target result"))
    .mockRejectedValueOnce(new ApiError(409, "That conversation expired."))
    .mockResolvedValueOnce(answer("Fresh answer", "resp_2"));
  show();
  await screen.findByText("Target result");
  fireEvent.change(screen.getByRole("textbox", { name: "Question" }), { target: { value: "Show me Team 2's guard depth" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  fireEvent.click(await screen.findByRole("button", { name: "Ask as a new question" }));
  await screen.findByText("Fresh answer");
  expect(request.mock.calls.slice(1).map(([, args]) => args.body.previous_response_id)).toEqual(["resp_1", null]);
});

it("places the engine's hold decision before the answer about a costly trade", async () => {
  request.mockResolvedValueOnce({
    ...answer("All the comparable packages cost you points."),
    trade_advice: { action: "hold", reason: "7 packages weakened your lineup." },
  });
  show();
  expect(await screen.findByText("Hold your roster.")).toBeInTheDocument();
  expect(screen.getByText(/7 packages weakened your lineup/)).toBeInTheDocument();
});

it("starts a quick question with fresh context and keeps the shortcuts available in a conversation", async () => {
  request.mockResolvedValueOnce(answer("Matchup plan")).mockResolvedValueOnce(answer("Waiver plan", "resp_2"));
  show("");
  fireEvent.click(screen.getByRole("button", { name: "Matchup game plan" }));
  await screen.findByText("Matchup plan");
  const toggle = screen.getByRole("button", { name: "Quick questions" });
  fireEvent.click(toggle);
  const matchup = screen.getByRole("button", { name: "Matchup game plan" });
  expect(matchup).toHaveFocus();
  fireEvent.keyDown(matchup, { key: "Escape" });
  expect(toggle).toHaveFocus();
  fireEvent.click(toggle);
  fireEvent.click(screen.getByRole("button", { name: "Waiver pickups" }));
  await screen.findByText("Waiver plan");
  expect(request.mock.calls.map(([, args]) => args.body)).toEqual([
    { preset: "matchup", previous_response_id: null },
    { preset: "waivers", previous_response_id: null },
  ]);
});

it("keeps the key form in the settings dialog and restores focus on close", () => {
  show("");
  expect(screen.queryByLabelText("OpenAI API key")).not.toBeInTheDocument();
  const settings = screen.getByRole("button", { name: "Settings" });
  settings.focus();
  fireEvent.click(settings);
  expect(screen.getByRole("dialog", { name: "Assistant settings" })).toBeVisible();
  expect(screen.getByLabelText("OpenAI API key")).toHaveFocus();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(settings).toHaveFocus();
});

it("exposes the original shortcuts and sends the two rankings options as distinct questions", async () => {
  request.mockResolvedValueOnce(answer("Friendly league banter")).mockResolvedValueOnce(answer("Factual rankings recap", "resp_2"));
  show("");
  for (const name of ["Waiver pickups", "Matchup game plan", "Review completed trades", "Trade ideas", "Injury check", "Season outlook"]) {
    expect(screen.getByRole("button", { name })).toBeVisible();
  }
  const blurbs = screen.getByRole("button", { name: "Power rankings blurbs" });
  expect(blurbs).toHaveAccessibleDescription(/friendly trash talk for every team/);
  fireEvent.click(blurbs);
  await screen.findByText("Friendly league banter");
  fireEvent.click(screen.getByRole("button", { name: "Quick questions" }));
  fireEvent.click(screen.getByRole("button", { name: "Rankings recap" }));
  await screen.findByText("Factual rankings recap");
  expect(request.mock.calls.map(([, args]) => args.body)).toEqual([
    { preset: "recap", previous_response_id: null },
    { preset: "rankings_recap", previous_response_id: null },
  ]);
});

it("saves conversations across reloads and resumes the selected chat's context", async () => {
  request.mockResolvedValueOnce(answer("Matchup answer", "resp_matchup"))
    .mockResolvedValueOnce(answer("Waiver answer", "resp_waivers"))
    .mockResolvedValueOnce(answer("Contextual answer", "resp_follow_up"));
  const first = show("");
  fireEvent.click(screen.getByRole("button", { name: "Matchup game plan" }));
  await screen.findByText("Matchup answer");
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  fireEvent.click(screen.getByRole("button", { name: "Waiver pickups" }));
  await screen.findByText("Waiver answer");
  first.unmount();

  show("");
  expect(screen.getByText("Waiver answer")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  fireEvent.click(screen.getByRole("button", { name: /^Matchup game plan/ }));
  expect(screen.getByText("Matchup answer")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Question" }), { target: { value: "Which starter matters most?" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  await screen.findByText("Contextual answer");
  expect(request.mock.calls[2]![1].body.previous_response_id).toBe("resp_matchup");
});

it("keeps history private to the signed-in account and supports deleting an individual chat", async () => {
  request.mockResolvedValueOnce(answer("First account answer"));
  const first = show("");
  fireEvent.click(screen.getByRole("button", { name: "Matchup game plan" }));
  await screen.findByText("First account answer");
  first.unmount();

  account.id = "other-account";
  const second = show("");
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  expect(screen.getByText("No conversations yet.")).toBeInTheDocument();
  expect(screen.queryByText("First account answer")).not.toBeInTheDocument();
  second.unmount();

  account.id = "test-user";
  const third = show("");
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete conversation Matchup game plan" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(screen.getByText("No conversations yet.")).toBeInTheDocument();
  third.unmount();
  show("");
  expect(screen.queryByText("First account answer")).not.toBeInTheDocument();
});

it("keeps the previous desktop conversation on first use", () => {
  window.courtside = { local: true };
  sessionStorage.setItem("cs.ai.assistant-test", JSON.stringify([
    { id: 1, prompt: "My trade question", answer: "Previous desktop answer", responseId: "resp_desktop" },
  ]));
  const migrated = show("");
  expect(screen.getByText("Previous desktop answer")).toBeInTheDocument();
  migrated.unmount();
  sessionStorage.clear();
  show("");
  expect(screen.getByText("Previous desktop answer")).toBeInTheDocument();
});

it("continues a trade answer with its own response ID when using a suggested follow-up", async () => {
  request.mockResolvedValueOnce({
    ...answer("Keep your roster.", "resp_trade"),
    trade_advice: { action: "hold", reason: "Every qualifying package weakens your team." },
  }).mockResolvedValueOnce(answer("A better trade needs a positive projection."));
  show();
  fireEvent.click(await screen.findByRole("button", { name: "What would make this trade worth it?" }));
  await screen.findByText("A better trade needs a positive projection.");
  expect(request.mock.calls[1]![1].body).toEqual({
    prompt: "What would make this trade worth it?", previous_response_id: "resp_trade",
  });
});

it("deletes a league's conversations with the league, and no other league's", () => {
  const mine = assistantHistoryKey("me", "gone");
  localStorage.setItem(`${mine}:thread:1`, "{}");
  localStorage.setItem(`${mine}:active`, "1");
  localStorage.setItem(`${assistantHistoryKey("me", "kept")}:thread:1`, "{}");
  deleteAssistantHistory("me", "gone");
  expect(Object.keys(localStorage)).toEqual([`${assistantHistoryKey("me", "kept")}:thread:1`]);
});

it("reports an answer by email once there's an address, in a link short enough for Windows", () => {
  const url = reportUrl("Who should I start?", "Start Dončić 🏀 ".repeat(400), "help@example.com");
  expect(url).toMatch(/^mailto:help@example\.com\?subject=/);
  expect(url.length).toBeLessThan(1900);
  expect(decodeURIComponent(url)).toContain("Question: Who should I start?");
  for (let pad = 0; pad < 45; pad++) expect(() => reportUrl("x".repeat(pad), "🏀".repeat(900), "help@example.com")).not.toThrow();
  expect(reportUrl("a", "b", null)).toMatch(/^https:\/\/github\.com\//);
});
