import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "./api";

// One API call started by a button or a form. While it runs, `busy` turns the button off, so
// a double click sends it once. When the API refuses it, `error` is the API's reason.
export function useAction(firstError = "") {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(firstError);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

// A picture that only the API can give: fetched with the token, then kept by the browser under
// a "blob:" address until the component goes away.
export function usePicture(load: () => Promise<Blob>, key: string) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const latest = useRef(load);
  latest.current = load;
  // `key` names the picture; `load` is a new function each time the component is drawn.
  useEffect(() => {
    let address = "";
    let gone = false;
    setUrl("");
    setError("");
    latest.current().then(
      (blob) => {
        if (gone) return;
        address = URL.createObjectURL(blob);
        setUrl(address);
      },
      (e: Error) => !gone && setError(e.message),
    );
    return () => {
      gone = true;
      if (address) URL.revokeObjectURL(address);
    };
  }, [key]);
  return { url, error };
}

// Live updates: the browser keeps one Server-Sent Events connection open and the API
// sends an event for every finished step and every status change.
//
// Three details matter (found in review and by the end-to-end tests):
// * The first connection replays every old step, so refreshes are bundled: at most one
//   page reload per half second.
// * On a final status the API sends "end" and the stream is closed here; otherwise the
//   browser would reconnect for ever and reload the page each time.
// * An EventSource reconnects by itself after a lost connection, but gives up for good on an
//   error answer, such as nginx's 502 while the API restarts. Then this hook asks for the
//   claim every 3 seconds and opens a new stream once the API answers; without it the page
//   would look fine and never change again. A 404 (not your claim, or deleted) is final.
export function useClaimEvents(claimId: string, onChange: () => void) {
  const callback = useRef(onChange);
  callback.current = onChange;
  useEffect(() => {
    let source: ReturnType<typeof api.openEvents>;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = () => {
      if (timer === undefined) {
        timer = setTimeout(() => {
          timer = undefined;
          callback.current();
        }, 500);
      }
    };
    const connect = () => {
      source = api.openEvents(claimId);
      source.addEventListener("status", refresh);
      source.addEventListener("step", refresh);
      source.addEventListener("end", () => {
        source.close();
        refresh();
      });
      source.addEventListener("error", () => {
        if (source.readyState === source.CLOSED) retry = setTimeout(reopen, 3000);
      });
    };
    const reopen = async () => {
      try {
        await api.getClaim(claimId);
        if (!stopped) connect();
      } catch (e) {
        const final = e instanceof ApiError && e.status < 500;
        if (!stopped && !final) retry = setTimeout(reopen, 3000);
      }
    };
    connect();
    return () => {
      stopped = true;
      source.close();
      clearTimeout(timer);
      clearTimeout(retry);
    };
  }, [claimId]);
}
