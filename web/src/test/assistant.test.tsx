import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../lib/api";
import AssistantPage from "../pages/AssistantPage";

const request = vi.hoisted(() => vi.fn());
vi.mock("../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/api")>(),
  api: request,
}));
vi.mock("../lib/queries", () => ({
  useAiStatus: () => ({ data: { enabled: true, mode: "proxy", shared: true, presets: [] } }),
}));
vi.mock("../components/Layout", () => ({
  useLeagueCtx: () => ({ league: { id: "assistant-test" }, myTeamId: 1, teamName: () => "My Team" }),
}));

const target = { kind: "target", team_id: 2, partner_id: 3, players: ["17"], counts: [2] };
const shop = { kind: "shop", team_id: 2, partner_id: null, players: ["9"], counts: [1, 3] };
const answer = (text: string, id = "resp_1") => ({ answer: text, response_id: id, tools_used: [], seconds: 1 });

function show() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[{ pathname: "/assistant", search: "?ask=Explain+this+target", state: { tradeContext: target } }]}>
        <Link to="/assistant?ask=Explain+this+shop" state={{ tradeContext: shop }}>Next trade search</Link>
        <AssistantPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  sessionStorage.clear();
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
