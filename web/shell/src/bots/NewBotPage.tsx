import { useCreateBot } from "../api/bots";
import { useAgents } from "../api/queries";
import { useSendSetup } from "../api/setup";
import { Composer } from "../conversation/Composer";
import { addExample } from "../conversation/drafts";
import { Page } from "../frame/Page";
import { go, stillHere } from "../frame/route";
import { useShell } from "../frame/shell";
import { BotModel } from "../models/SessionModel";
import { setupDraft, SpokenTo } from "../setup/SetupPane";
import { botPath } from "./BotFrame";

const DRAFT = "new-bot";
const EXAMPLES = ["回复用户群的问题，涉及退款先确认", "每天早上汇总行业资讯", "审查 PR，指出问题和风险"];

/** The first words of what a Bot is for: its name until the main Bot gives it one. */
export function nameFrom(wish: string): string {
  const clause = wish.trim().split(/[\n，。；：、！？,.;:!?]/)[0]!.trim();
  if (clause.length <= 12) return clause || "新 Bot";
  // A word of a language with spaces is not cut in two.
  const cut = clause.slice(0, 12);
  return (/\w$/.test(cut) && /^\w/.test(clause.slice(12)) ? cut.replace(/\s*\w+$/, "") : cut).trim() || "新 Bot";
}

/** Asks one thing, what the Bot is for; it exists from then on, and the main Bot writes the rest. */
export function NewBotPage() {
  const shell = useShell();
  const create = useCreateBot().mutateAsync;
  const send = useSendSetup().mutateAsync;
  const main = useAgents().data?.items.find((b) => b.is_owner_assistant);
  const make = async (wish: string) => {
    const here = stillHere();
    const { id } = await create({ name: nameFrom(wish) });
    if (here()) {
      go(botPath(id, "soul"));
      shell.pane.set(true);
    }
    try {
      await send({ kind: "bot", id, text: wish });
    } catch (error) {
      shell.drafts.set(setupDraft("bot", id), wish);
      shell.failed(error, "发送失败，请重试");
    }
  };
  return (
    <Page>
      <div className="page center">
        <h1>创建 Bot</h1>
        <Composer
          draft={DRAFT}
          picturesFor={null}
          label="描述职责，例如：回复用户群的问题"
          rows={2}
          autoFocus
          onSend={make}
          left={main ? <SpokenTo bot={main} /> : null}
          model={main ? <BotModel bot={main} /> : null}
        />
        <div className="tries">
          {EXAMPLES.map((text) => (
            <button key={text} type="button" onClick={() => addExample(shell.drafts, DRAFT, text, EXAMPLES)}>
              {text}
            </button>
          ))}
        </div>
      </div>
    </Page>
  );
}
