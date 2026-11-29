import { useEffect, useState } from 'react';
import { PICTURE_PATH } from '../protocol/limits';

/**
 * The picture card of the current word (FR-TUT-17): the curated picture and nothing else, with no caption, because no text
 * may show the word before its question is resolved and the child cannot read yet anyway. The wire protocol gives an asset
 * id (`display`) and no address, so the picture is fetched from `/pictures/<id>` on the page's own origin, the only origin
 * that the page's policy allows; where that fails the card shows an empty frame. Where the pictures live is open
 * (TUT-Q3, specs/006-voice VOX-Q9).
 */
export function pictureUrl(assetId: string): string | null {
  if (/^\.+$/.test(assetId)) return null; // `.` and `..` would name the folder, not a picture
  return `${PICTURE_PATH}${encodeURIComponent(assetId)}`;
}

export function PictureCard({ assetId, label }: { assetId: string; label: string }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [assetId]);
  const url = pictureUrl(assetId);
  return (
    <figure className="picture-card" data-testid="picture-card" aria-label={label}>
      {url !== null && !failed ? (
        <img src={url} alt="" draggable={false} onError={() => setFailed(true)} />
      ) : (
        <div className="picture-empty" data-testid="picture-empty" />
      )}
    </figure>
  );
}
