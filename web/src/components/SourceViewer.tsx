import { useEffect, useRef } from "react";
import { api } from "../api";
import { usePicture } from "../hooks";
import type { Box, Source } from "../types";

const percent = (part: number) => `${(part * 100).toFixed(2)}%`;

// The box a little larger than the text, so that its edges do not cross the letters.
const MARGIN = 0.004;
export const place = ([left, top, right, bottom]: Box) => ({
  left: percent(left - MARGIN),
  top: percent(top - MARGIN),
  width: percent(right - left + 2 * MARGIN),
  height: percent(bottom - top + 2 * MARGIN),
});

// A page of a document, or a photo, with the place where something was read marked on it. The
// worker draws the pages, so the browser never has to understand a stranger's PDF.
export function SourceViewer({
  claimId,
  source,
  title,
  onClose,
}: {
  claimId: string;
  source: Source;
  title: string;
  onClose: () => void;
}) {
  const { url, error } = usePicture(
    () => api.getPage(claimId, source.file_id, source.page),
    `${claimId}/${source.file_id}/${source.page}`,
  );
  const close = useRef<HTMLButtonElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Keyboard and screen reader users land in the viewer, and get back to where they were.
    const before = document.activeElement as HTMLElement | null;
    close.current?.focus();
    return () => before?.focus();
  }, []);

  return (
    <div
      className="viewer"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
        if (e.key === "Tab") e.preventDefault(); // the close button is the only control
      }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="viewer-box">
        <div className="row">
          <h2>{title}</h2>
          <button type="button" className="secondary" ref={close} onClick={onClose}>
            Close
          </button>
        </div>
        {error && <p className="error">The page can't be shown: {error}</p>}
        {!url && !error && <p>Loading...</p>}
        {url && (
          <div className="page">
            <img
              src={url}
              alt={title}
              onLoad={() => mark.current?.scrollIntoView?.({ block: "center" })}
            />
            {source.box && (
              <div className="mark" ref={mark} data-testid="mark" style={place(source.box)} />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
