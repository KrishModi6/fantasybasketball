import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider, useAuth } from "../lib/auth";
import { getToken, setToken } from "../lib/api";

function Status() { const { user, loading } = useAuth(); return <div>{loading ? "loading" : user?.display_name ?? "signed out"}</div>; }
afterEach(() => { cleanup(); vi.unstubAllGlobals(); setToken(null); localStorage.clear(); });

it("keeps the session and retries after a network failure", async () => {
      setToken("valid-token");
      const fetchMock = vi.fn().mockRejectedValueOnce(new TypeError("offline")).mockResolvedValueOnce({ status: 200, ok: true, text: async () => JSON.stringify({ display_name: "Recovered" }) });
      vi.stubGlobal("fetch", fetchMock);
      render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Status /></AuthProvider></QueryClientProvider>);
      expect(await screen.findByRole("alert")).toHaveTextContent(/could not restore/i);
      expect(getToken()).toBe("valid-token");
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(await screen.findByText("Recovered")).toBeInTheDocument();
      expect(getToken()).toBe("valid-token");

});

it("clears an unauthorized session", async () => { setToken("expired-token"); vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ status: 401, ok: false, text: async () => "" })); render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Status /></AuthProvider></QueryClientProvider>); expect(await screen.findByText("signed out")).toBeInTheDocument(); expect(getToken()).toBeNull(); expect(screen.queryByRole("alert")).toBeNull(); });

it("renews an expired local session only once", async () => { vi.stubGlobal("courtside", { local: true }); setToken("expired"); const fetchMock = vi.fn().mockResolvedValueOnce({ status: 401, ok: false, text: async () => "" }).mockResolvedValue({ status: 200, ok: true, text: async () => JSON.stringify({ token: "renewed", user: { display_name: "Local" } }) }); vi.stubGlobal("fetch", fetchMock); render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Status /></AuthProvider></QueryClientProvider>); expect(await screen.findByText("Local")).toBeInTheDocument(); expect(fetchMock).toHaveBeenCalledTimes(2); });

it("retries a failed local renewal after sign-out", async () => { vi.stubGlobal("courtside", { local: true }); setToken("valid"); const fetchMock = vi.fn().mockResolvedValueOnce({ status: 200, ok: true, text: async () => JSON.stringify({ display_name: "Before" }) }).mockRejectedValueOnce(new TypeError("offline")).mockResolvedValueOnce({ status: 200, ok: true, text: async () => JSON.stringify({ token: "renewed", user: { display_name: "After" } }) }); vi.stubGlobal("fetch", fetchMock); render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Status /></AuthProvider></QueryClientProvider>); expect(await screen.findByText("Before")).toBeInTheDocument(); setToken(null); fireEvent(window, new Event("cs:signed-out")); expect(await screen.findByRole("alert")).toHaveTextContent(/could not restore/i); fireEvent.click(screen.getByRole("button", { name: "Retry" })); expect(await screen.findByText("After")).toBeInTheDocument(); expect(fetchMock).toHaveBeenCalledTimes(3); });

it("ignores a stale restore response after local renewal", async () => {
    vi.stubGlobal("courtside", { local: true });
    setToken("old-token");
    let finish!: (value: Response) => void;
    const fetchMock = vi.fn().mockImplementationOnce(() => new Promise<Response>((resolve) => { finish = resolve; })).mockResolvedValue({ status: 200, ok: true, text: async () => JSON.stringify({ token: "new-token", user: { display_name: "Renewed" } }) });
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Status /></AuthProvider></QueryClientProvider>);
    setToken(null);
    fireEvent(window, new Event("cs:signed-out"));
    expect(await screen.findByText("Renewed")).toBeInTheDocument();
    await act(async () => { finish({ status: 401, ok: false, text: async () => "" } as Response); });
    expect(getToken()).toBe("new-token");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    });