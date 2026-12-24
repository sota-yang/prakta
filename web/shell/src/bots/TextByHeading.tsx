import { SavedTextArea, type SaveText } from "../ui/SavedText";
import { ownWords, readSections, writeSections } from "./soulSections";

/** A Markdown text shown by its headings, each part corrected where it stands. A heading without words is left out. */
export function TextByHeading({
  text,
  onSave,
  label,
  placeholder,
  except,
}: {
  text: string;
  onSave: SaveText;
  /** What the text is, for a part without a heading. */
  label: string;
  placeholder: string;
  /** A heading that is shown somewhere else. */
  except?: string;
}) {
  const sections = readSections(text);
  if (!sections.some((s) => s.text && s.title !== except)) {
    return <SavedTextArea className="pt" label={label} rows={4} placeholder={placeholder} value="" onSave={(typed) => onSave(writeSections([{ title: "", text: typed.trim() }, ...sections.filter((s) => s.title === except)]))} />;
  }
  return sections.map((s, i) =>
    s.title === except || !s.text ? null : (
      <section key={`${i}-${s.title}`}>
        {s.title ? <h3>{s.title}</h3> : null}
        <SavedTextArea
          className="pt"
          label={s.title || label}
          rows={2}
          value={s.text}
          onSave={async (typed) => {
            const saved = await onSave(writeSections(sections.map((x, n) => (n === i ? { ...x, text: typed } : x))));
            return saved !== false && ownWords(typed);
          }}
        />
      </section>
    ),
  );
}
