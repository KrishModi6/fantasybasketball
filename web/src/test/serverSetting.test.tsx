import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthPage } from "../pages/AuthPage";
import { serverUrl, setServerUrl } from "../lib/api";

vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: null, signIn: vi.fn(), register: vi.fn() }) }));

afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); setServerUrl(null); });

it("keeps a server change in this session when storage is unavailable", () => {
    localStorage.setItem("cs.server", "https://old.example");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("unavailable"); });
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => { throw new Error("unavailable"); });
    render(<MemoryRouter><AuthPage /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Use a different server" }));
    fireEvent.change(screen.getByLabelText("Server address"), { target: { value: "https://new.example/" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(serverUrl()).toBe("https://new.example");
    expect(screen.getByText(/Currently https:\/\/new\.example/)).toBeInTheDocument();
    expect(screen.getByText(/for this session only/)).toBeInTheDocument();
});