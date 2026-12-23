// Live updates after the API was away, with a small fake in place of the real connection.
import { cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";
import { useClaimEvents } from "./hooks";

class FakeEventSource extends EventTarget {
  readonly CLOSED = 2;
  static opened: FakeEventSource[] = [];
  readyState = 1;
  constructor() {
    super();
    FakeEventSource.opened.push(this);
  }
  close() {
    this.readyState = 2;
  }
  // What an EventSource does on an answer that is not 200: it gives up.
  refuse() {
    this.readyState = 2;
    this.dispatchEvent(new Event("error"));
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeEventSource.opened = [];
  vi.spyOn(api, "openEvents").mockImplementation(() => new FakeEventSource() as never);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("opens a new stream once the API answers again, and refreshes on its events", async () => {
  const getClaim = vi.spyOn(api, "getClaim");
  getClaim.mockRejectedValueOnce(new ApiError(502, "Bad Gateway")).mockResolvedValue({} as never);
  const onChange = vi.fn();
  renderHook(() => useClaimEvents("c1", onChange));
  FakeEventSource.opened[0].refuse();
  await vi.advanceTimersByTimeAsync(3000); // still away
  expect(FakeEventSource.opened).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(3000); // back
  expect(FakeEventSource.opened).toHaveLength(2);
  FakeEventSource.opened[1].dispatchEvent(new Event("status"));
  await vi.advanceTimersByTimeAsync(500);
  expect(onChange).toHaveBeenCalledTimes(1);
});

it("stops asking when the claim is not there for this person", async () => {
  const getClaim = vi.spyOn(api, "getClaim").mockRejectedValue(new ApiError(404, "not found"));
  renderHook(() => useClaimEvents("c1", vi.fn()));
  FakeEventSource.opened[0].refuse();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(getClaim).toHaveBeenCalledTimes(1);
  expect(FakeEventSource.opened).toHaveLength(1);
});

it("leaves the stream to the EventSource when only the connection was lost", async () => {
  const getClaim = vi.spyOn(api, "getClaim");
  renderHook(() => useClaimEvents("c1", vi.fn()));
  FakeEventSource.opened[0].dispatchEvent(new Event("error")); // readyState: still open
  await vi.advanceTimersByTimeAsync(60_000);
  expect(getClaim).not.toHaveBeenCalled();
});
