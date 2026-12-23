import { api } from "../api";
import { words } from "../helpers";
import { usePicture } from "../hooks";
import type { FileInfo, Source } from "../types";

// The photos with what the photo agent saw. The number is the one that the open points use.
export function Photos({
  claimId,
  files,
  onShow,
}: {
  claimId: string;
  files: FileInfo[];
  onShow: (photo: Source, title: string) => void;
}) {
  const photos = files.filter((f) => f.kind === "photos");
  if (photos.length === 0) return null;
  return (
    <section className="card">
      <h2>Photos</h2>
      <p className="muted">
        A model describes each photo. It can miss damage or see damage that is not there, so look
        at the photo yourself.
      </p>
      <ul className="photos">
        {photos.map((photo, i) => (
          <Photo
            key={photo.id}
            claimId={claimId}
            photo={photo}
            number={i + 1}
            onShow={() => onShow({ file_id: photo.id, page: 1, box: null }, `Photo ${i + 1}`)}
          />
        ))}
      </ul>
    </section>
  );
}

function Photo({
  claimId,
  photo,
  number,
  onShow,
}: {
  claimId: string;
  photo: FileInfo;
  number: number;
  onShow: () => void;
}) {
  // Until the worker has made its smaller copy, the picture is the uploaded file itself.
  const ready = photo.read_status !== "waiting";
  const { url, error } = usePicture(
    () => (ready ? api.getPage(claimId, photo.id, 1) : api.getFile(claimId, photo.id)),
    `${claimId}/${photo.id}/${ready}`,
  );
  const found = photo.photo;
  return (
    <li>
      <button
        type="button"
        className="thumb"
        aria-label={`Show photo ${number} larger`}
        disabled={!ready}
        onClick={onShow}
      >
        {url ? <img src={url} alt={`${number}: ${photo.file_name}`} /> : error || "Loading..."}
      </button>
      <div>
        <strong>Photo {number}</strong>{" "}
        {photo.taken_at && (
          <span className="muted">taken {new Date(photo.taken_at).toLocaleString()}</span>
        )}
        {found && (
          <>
            <p>
              Damage seen:{" "}
              {found.damaged_parts.length > 0 ? found.damaged_parts.map(words).join(", ") : "none"}
            </p>
            <p className="muted">{found.description}</p>
          </>
        )}
        {photo.read_status === "waiting" && <p className="muted">Not described yet.</p>}
        {photo.read_status === "failed" && (
          <p className="hint">Not described: {photo.read_note}.</p>
        )}
      </div>
    </li>
  );
}
