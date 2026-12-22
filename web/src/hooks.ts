import { useEffect, useRef } from "react";
import { api } from "./api";

// Live updates: the browser keeps one Server-Sent Events connection open and the API
// sends an event for every finished step and every status change.
export function useClaimEvents(claimId: string, onChange: () => void) {
  const callback = useRef(onChange);
  callback.current = onChange;
  useEffect(() => {
    const source = new EventSource(api.eventsUrl(claimId));
    const refresh = () => callback.current();
    source.addEventListener("status", refresh);
    source.addEventListener("step", refresh);
    return () => source.close();
  }, [claimId]);
}
