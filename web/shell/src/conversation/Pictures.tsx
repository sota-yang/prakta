import { useState } from "react";
import type { Picture } from "../api/pictures";
import { IconButton } from "../ui/controls";
import { Dialog } from "../ui/Dialog";

/** Pictures of a message, small; one opens whole over the page. */
export function Pictures({
  pictures,
  onRemove,
  coming = [],
  onCancel,
}: {
  pictures: readonly Picture[];
  onRemove?: (picture: Picture) => void;
  /** Those still on their way to the server. */
  coming?: readonly string[];
  onCancel?: (id: string) => void;
}) {
  const [shown, setShown] = useState<Picture | null>(null);
  if (!pictures.length && !coming.length) return null;
  return (
    <div className="pics">
      {pictures.map((p) => (
        <span key={p.url}>
          <OnePicture picture={p} onOpen={() => setShown(p)} />
          {onRemove ? <IconButton small icon="close" label={`移除 ${p.name}`} onClick={() => onRemove(p)} /> : null}
        </span>
      ))}
      {coming.map((id) => (
        <span key={id} className="coming">
          <span className="spin" role="status" aria-label="图片上传中" />
          {onCancel ? <IconButton small icon="close" label="取消上传" onClick={() => onCancel(id)} /> : null}
        </span>
      ))}
      {shown ? (
        <Dialog label={shown.name} className="whole" onClose={() => setShown(null)}>
          <button type="button" aria-label="关闭图片" onClick={() => setShown(null)}>
            <img src={shown.url} alt={shown.name} />
          </button>
        </Dialog>
      ) : null}
    </div>
  );
}

function OnePicture({ picture, onOpen }: { picture: Picture; onOpen: () => void }) {
  // The oldest pictures of a long conversation are not kept.
  const [gone, setGone] = useState(false);
  if (gone) return <span className="gone">{picture.name}</span>;
  return (
    <button type="button" aria-label={`查看 ${picture.name}`} onClick={onOpen}>
      <img src={picture.url} alt="" onError={() => setGone(true)} />
    </button>
  );
}
