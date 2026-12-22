import { useEffect, useRef } from "react";
import { Annotation, Compartment, EditorState } from "@codemirror/state";
import { EditorView, keymap, lineNumbers, highlightActiveLine, drawSelection } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { bracketMatching, indentOnInput, syntaxHighlighting, HighlightStyle } from "@codemirror/language";
import { searchKeymap } from "@codemirror/search";
import { tags as t } from "@lezer/highlight";
import { go } from "@codemirror/lang-go";
import { python } from "@codemirror/lang-python";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { yaml, yamlFrontmatter } from "@codemirror/lang-yaml";
import { html } from "@codemirror/lang-html";
import { css } from "@codemirror/lang-css";
import { rust } from "@codemirror/lang-rust";
import { sql } from "@codemirror/lang-sql";
import { xml } from "@codemirror/lang-xml";
import { StreamLanguage } from "@codemirror/language";
import { shell } from "@codemirror/legacy-modes/mode/shell";
import { dockerFile } from "@codemirror/legacy-modes/mode/dockerfile";
import { toml } from "@codemirror/legacy-modes/mode/toml";

/** Marks the doc swaps that come from `value`, so they are not reported as edits. */
const External = Annotation.define<boolean>();

/** Map the server's language id (+ file extension) to a CodeMirror language. */
function languageExtension(language: string | null | undefined, path: string) {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  const base = path.split("/").pop()?.toLowerCase() ?? "";
  if (language === "dockerfile" || base === "dockerfile" || base.startsWith("dockerfile."))
    return StreamLanguage.define(dockerFile);
  if (base === "makefile" || base === "gnumakefile") return StreamLanguage.define(shell);
  if (language === "go" || ext === "go" || base === "go.mod" || base === "go.sum") return go();
  if (language === "python" || ext === "py") return python();
  if (language === "typescript" || ["ts", "tsx", "mts", "cts"].includes(ext))
    return javascript({ typescript: true, jsx: ext === "tsx" });
  if (language === "javascript" || ["js", "jsx", "mjs", "cjs"].includes(ext))
    return javascript({ jsx: ext === "jsx" });
  if (language === "json" || ext === "json") return json();
  // A leading `---` block is YAML (SOUL.md, SKILL.md), not a setext heading.
  if (language === "markdown" || ["md", "markdown"].includes(ext)) return yamlFrontmatter({ content: markdown() });
  if (language === "yaml" || ["yaml", "yml"].includes(ext)) return yaml();
  if (language === "html" || ["html", "htm"].includes(ext)) return html();
  if (language === "css" || ext === "css") return css();
  if (language === "rust" || ext === "rs") return rust();
  if (language === "sql" || ext === "sql") return sql();
  if (language === "xml" || ["xml", "svg"].includes(ext)) return xml();
  if (language === "shell" || ["sh", "bash", "zsh"].includes(ext)) return StreamLanguage.define(shell);
  if (language === "toml" || ext === "toml" || base === "go.mod") return StreamLanguage.define(toml);
  return [];
}

const highlight = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.moduleKeyword, t.operatorKeyword], color: "var(--hl-kw)" },
  { tag: [t.string, t.special(t.string), t.docString, t.attributeValue], color: "var(--hl-str)" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "var(--hl-num)" },
  { tag: [t.comment, t.blockComment, t.lineComment], color: "var(--hl-com)", fontStyle: "italic" },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.definition(t.variableName)], color: "var(--hl-title)" },
  { tag: [t.typeName, t.className, t.definition(t.typeName), t.tagName], color: "var(--hl-title)" },
  { tag: [t.propertyName, t.attributeName], color: "var(--fg2)" },
  { tag: [t.operator, t.punctuation, t.separator], color: "var(--fg2)" },
  { tag: [t.heading, t.strong], color: "var(--fg)", fontWeight: "600" },
  { tag: [t.link, t.url], color: "var(--hl-title)" },
]);

const editorTheme = EditorView.theme({
  "&": { backgroundColor: "transparent", height: "100%" },
  ".cm-scroller": { fontFamily: "var(--mono)", fontSize: "12.5px", lineHeight: "1.7", overflow: "auto" },
  ".cm-content": { padding: "10px 0", caretColor: "var(--fg)" },
  ".cm-line": { padding: "0 16px" },
  ".cm-gutters": {
    backgroundColor: "transparent",
    color: "var(--fg3)",
    border: "none",
    paddingLeft: "6px",
    fontFamily: "var(--mono)",
    fontSize: "12px",
  },
  ".cm-activeLine": { backgroundColor: "var(--hover)" },
  ".cm-activeLineGutter": { backgroundColor: "transparent", color: "var(--fg2)" },
  ".cm-cursor": { borderLeftColor: "var(--fg)" },
  ".cm-selectionBackground, &.cm-focused .cm-selectionBackground": { backgroundColor: "var(--active)" },
  ".cm-focused": { outline: "none" },
  ".cm-foldGutter span": { color: "var(--fg3)" },
});

export interface CodeEditorProps {
  value: string;
  language?: string | null;
  path?: string;
  readOnly?: boolean;
  ariaLabel?: string;
  onChange?: (value: string) => void;
  onSave?: () => void;
  /** Test seam: receive the EditorView once created. */
  onView?: (view: EditorView) => void;
}

/** Lazy-safe CodeMirror 6 surface: highlighting, line numbers, editing, Ctrl/Cmd+S. */
export function CodeEditor({
  value,
  language,
  path = "",
  readOnly = false,
  ariaLabel,
  onChange,
  onSave,
  onView,
}: CodeEditorProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const languageComp = useRef(new Compartment());
  const editableComp = useRef(new Compartment());
  const propsRef = useRef({ onChange, onSave, readOnly });
  useEffect(() => {
    propsRef.current = { onChange, onSave, readOnly };
  });

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const view = new EditorView({
      parent: host,
      state: EditorState.create({
        doc: value,
        extensions: [
          lineNumbers(),
          highlightActiveLine(),
          drawSelection(),
          history(),
          bracketMatching(),
          indentOnInput(),
          EditorState.allowMultipleSelections.of(true),
          syntaxHighlighting(highlight),
          editorTheme,
          languageComp.current.of(languageExtension(language, path)),
          EditorView.contentAttributes.of(ariaLabel ? { "aria-label": ariaLabel } : {}),
          keymap.of([
            ...defaultKeymap,
            ...historyKeymap,
            ...searchKeymap,
            indentWithTab,
            {
              key: "Mod-s",
              run: () => {
                propsRef.current.onSave?.();
                return true;
              },
            },
          ]),
          EditorView.updateListener.of((u) => {
            if (!u.docChanged || u.transactions.every((t) => t.annotation(External))) return;
            propsRef.current.onChange?.(u.state.doc.toString());
          }),
          editableComp.current.of([
            EditorState.readOnly.of(readOnly),
            EditorView.editable.of(!readOnly),
          ]),
        ],
      }),
    });
    viewRef.current = view;
    onView?.(view);
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // Mount once; language/readonly/value sync in the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Reconfigure language when the file changes.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: languageComp.current.reconfigure(languageExtension(language, path)) });
  }, [language, path]);

  // Read-only toggle.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({
      effects: editableComp.current.reconfigure([
        EditorState.readOnly.of(readOnly),
        EditorView.editable.of(!readOnly),
      ]),
    });
  }, [readOnly]);

  // External value changes (server refetch / reload after conflict) replace the doc.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (value !== current) {
      view.dispatch({ changes: { from: 0, to: current.length, insert: value }, annotations: External.of(true) });
    }
  }, [value]);

  return <div ref={hostRef} className="code-editor" data-testid="code-editor" />;
}
