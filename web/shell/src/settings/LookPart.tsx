import { useShell, type Theme } from "../frame/shell";
import { Segmented, Switch } from "../ui/controls";
import { Card, Row } from "../ui/rows";

const THEMES: ReadonlyArray<readonly [Theme, string]> = [
  ["auto", "跟着系统"],
  ["light", "浅色"],
  ["dark", "深色"],
];

export function LookPart() {
  const shell = useShell();
  return (
    <Card>
      <Row title="颜色">
        <Segmented label="颜色" options={THEMES} value={shell.theme} onChange={shell.setTheme} />
      </Row>
      <Row title="动画" about="关掉以后页面直接变，不滑动">
        <Switch label="动画" on={shell.movement} onChange={shell.setMovement} />
      </Row>
    </Card>
  );
}
