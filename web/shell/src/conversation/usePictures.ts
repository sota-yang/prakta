import { useMemo } from "react";
import { sendPicture, type SentPicture } from "../api/pictures";
import { useShell } from "../frame/shell";
import { useDraft } from "./drafts";

export const PICTURE_TYPES = "image/png,image/jpeg,image/gif,image/webp";
const MAX_MB = 20;

let count = 0;

const isPicture = (file: File) => file.type.startsWith("image/");
/** What a browser calls a picture that never had a name. */
const named = (file: File) => (/^image\.\w+$/.test(file.name) ? new File([file], file.name.replace("image", "截图"), { type: file.type }) : file);

const read = <T,>(kept: string) => (kept ? (JSON.parse(kept) as T[]) : []);

/** What is sent: the words, and a line for each picture. */
export const withPictures = (text: string, pictures: readonly SentPicture[]) => [text, ...pictures.map((p) => p.mention)].filter(Boolean).join("\n");

/**
 * The pictures that go along with a draft, and those still on their way to the
 * server. Both wait where its words do, also while its box is not on screen.
 */
export function usePictures(draft: string, sessionId?: string) {
  const { drafts, toast, failed } = useShell();
  const [kept] = useDraft(drafts, `pictures:${draft}`);
  const [awaited] = useDraft(drafts, `uploads:${draft}`);
  const pictures = useMemo(() => read<SentPicture>(kept), [kept]);
  const coming = useMemo(() => read<string>(awaited), [awaited]);
  // Read at the moment of writing: several arrive at once, also after the box is gone.
  const edit = <T,>(key: string, next: (now: T[]) => T[]) => {
    const list = next(read<T>(drafts.get(key)));
    drafts.set(key, list.length ? JSON.stringify(list) : "");
  };
  const change = (next: (now: SentPicture[]) => SentPicture[]) => edit(`pictures:${draft}`, next);
  const cancel = (id: string) => edit<string>(`uploads:${draft}`, (now) => now.filter((other) => other !== id));
  const add = async (files: File[]) => {
    const good = files.filter((f) => PICTURE_TYPES.split(",").includes(f.type) && f.size <= MAX_MB << 20);
    if (good.length < files.length) toast(`只支持 ${MAX_MB} MB 以内的 PNG、JPEG、GIF 和 WebP 图片`);
    const uploads = good.map((file) => ({ file, id: `${++count}` }));
    edit<string>(`uploads:${draft}`, (now) => [...now, ...uploads.map((u) => u.id)]);
    await Promise.all(
      uploads.map(async ({ file, id }) => {
        const wanted = () => read<string>(drafts.get(`uploads:${draft}`)).includes(id);
        try {
          const sent = await sendPicture(named(file), sessionId);
          if (wanted()) change((now) => [...now.filter((p) => p.url !== sent.url), sent]);
        } catch (error) {
          if (wanted()) failed(error, "图片上传失败，请重试");
        } finally {
          cancel(id);
        }
      }),
    );
  };
  return { pictures, coming, add, change, cancel };
}

/** The pictures that are pasted; none where words come with a picture of themselves. */
export function picturesIn(data: DataTransfer): File[] {
  const files = [...data.files].filter(isPicture);
  // Files copied from a folder bring their names along as words.
  const names = data.getData("text/plain").split(/\r?\n/).filter((line) => line.trim());
  return names.every((name) => files.some((f) => name.endsWith(f.name))) ? files : [];
}
