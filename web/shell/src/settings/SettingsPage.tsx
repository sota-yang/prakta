import type { ComponentType } from "react";
import { Page } from "../frame/Page";
import { go } from "../frame/route";
import { intoView } from "../ui/intoView";
import { AboutPart } from "./AboutPart";
import { LookPart } from "./LookPart";
import { MachinesPart } from "./MachinesPart";
import { ModelsPart } from "./ModelsPart";
import { NoticesPart } from "./NoticesPart";
import { OwnerPart } from "./OwnerPart";
import { UsagePart } from "./UsagePart";

const PARTS: ReadonlyArray<readonly [string, string, ComponentType]> = [
  ["me", "个人资料", OwnerPart],
  ["look", "外观", LookPart],
  ["model", "模型", ModelsPart],
  ["note", "通知", NoticesPart],
  ["machine", "机器", MachinesPart],
  ["usage", "用量", UsagePart],
  ["about", "更新与备份", AboutPart],
];

/** `#/set/<part>` */
export function SettingsPage({ part }: { part?: string }) {
  const [id, title, Part] = PARTS.find(([key]) => key === part) ?? PARTS[0]!;
  return (
    <Page>
      <div className="page setp">
        <nav aria-label="设置分类">
          {PARTS.map(([key, label]) => (
            <button
              key={key}
              ref={key === id ? intoView : undefined}
              type="button"
              aria-current={key === id ? "page" : undefined}
              onClick={() => go(`set/${key}`)}
            >
              {label}
            </button>
          ))}
        </nav>
        <div className="x">
          <h1>{title}</h1>
          <Part />
        </div>
      </div>
    </Page>
  );
}
