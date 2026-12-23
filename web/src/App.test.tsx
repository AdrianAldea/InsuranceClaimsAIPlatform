// What the app shows while Keycloak and the API answer. auth.ts is replaced: its real work is
// tested with a real Keycloak in e2e/test_sign_in.py.
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { ApiError, api } from "./api";
import * as auth from "./auth";

vi.mock("./auth");

const adrian = { name: "adrian", full_name: "Adrian Pop", role: "handler", policies: [] } as const;

beforeEach(() => {
  vi.spyOn(api, "listClaims").mockResolvedValue([]);
  vi.spyOn(api, "me").mockResolvedValue({ ...adrian, policies: [] });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("offers to sign in when nobody is signed in", async () => {
  vi.mocked(auth.restoreSession).mockResolvedValue(false);
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Sign in" }));
  expect(auth.signIn).toHaveBeenCalled();
  expect(api.me).not.toHaveBeenCalled();
});

it("shows who the API says is signed in, until the session ends", async () => {
  vi.mocked(auth.restoreSession).mockResolvedValue(true);
  render(<App />);
  expect(await screen.findByText(/Adrian Pop \(claims handler\)/)).toBeInTheDocument();
  const [onSignedOut] = vi.mocked(auth.restoreSession).mock.calls.at(-1)!;
  act(() => onSignedOut());
  expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
});

it("lets an account without a role choose another one", async () => {
  vi.mocked(auth.restoreSession).mockResolvedValue(true);
  vi.mocked(api.me).mockRejectedValue(new ApiError(403, "your account has no role"));
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("your account has no role");
  await userEvent.click(screen.getByRole("button", { name: "Use another account" }));
  expect(auth.signOut).toHaveBeenCalled();
});
