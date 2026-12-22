import { useEffect, useRef } from "react";
import { api } from "./api";

// Live updates: the browser keeps one Server-Sent Events connection open and the API
// sends an event for every finished step and every status change.
//
// Two details matter (both found in review):
// * The first connection replays every old step, so refreshes are bundled: at most one
//   page reload per half second.
// * On a final status the API sends "end" and the stream is closed here; otherwise the
//   browser would reconnect for ever and reload the page each time.
export function useClaimEvents(claimId: string, onChange: () => void) {
  const callback = useRef(onChange);
  callback.current = onChange;
  useEffect(() => {
    const source = new EventSource(api.eventsUrl(claimId));
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = () => {
      if (timer === undefined) {
        timer = setTimeout(() => {
          timer = undefined;
          callback.current();
        }, 500);
      }
    };
    source.addEventListener("status", refresh);
    source.addEventListener("step", refresh);
    source.addEventListener("end", () => {
      source.close();
      refresh();
    });
    return () => {
      source.close();
      clearTimeout(timer);
    };
  }, [claimId]);
}
