import { afterEach, expect, it, vi } from "vitest";
import { api, getToken, setToken, serverUrl, setServerUrl } from "../lib/api";

afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals(); setToken(null);
    localStorage.clear();
    setServerUrl(null);
});

it("uses a session server override when storage writes fail", () => {
    localStorage.setItem("cs.server", "https://old.example");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("unavailable"); });
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => { throw new Error("unavailable"); });
    setServerUrl(" https://new.example/ ");
    expect(serverUrl()).toBe("https://new.example");
    setServerUrl(null);
    expect(serverUrl()).toBe("");
});

it("returns to persistent storage after a failed write", () => {
    const failingWrite = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("unavailable"); });
    expect(setServerUrl("https://session.example")).toBe(false);
    expect(serverUrl()).toBe("https://session.example");
    failingWrite.mockRestore();
    expect(setServerUrl("https://saved.example/")).toBe(true);
    expect(localStorage.getItem("cs.server")).toBe("https://saved.example");
    expect(serverUrl()).toBe("https://saved.example");
    expect(setServerUrl(null)).toBe(true);
    expect(localStorage.getItem("cs.server")).toBeNull();
    expect(serverUrl()).toBe("");
    });

    it("does not clear a newer token on a stale 401", async () => { let finish!: (response: Response) => void; vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; }))); setToken("old-token"); const request = api("/test"); setToken("new-token"); finish({ status: 401, ok: false, text: async () => "" } as Response); await expect(request).rejects.toThrow(); expect(getToken()).toBe("new-token"); });