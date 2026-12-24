import { useCreateSkill } from "../api/skills";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";

/** Asks for a new skill and opens it. */
export function useWriteSkill(): () => Promise<void> {
  const shell = useShell();
  const create = useCreateSkill().mutateAsync;
  return async () => {
    let made = "";
    const done = await shell.ask({
      title: "创建技能",
      fields: [
        { key: "title", title: "名称", type: "string", required: true },
        { key: "description", title: "适用场景", type: "text", required: true, placeholder: "例如：用户申请退款时" },
        { key: "text", title: "步骤", type: "text", placeholder: "1. 先……\n2. 再……" },
      ],
      confirm: "创建",
      submit: async ({ title, description, text }) => {
        ({ id: made } = await create({ title: String(title), description: String(description), text: String(text) }));
      },
    });
    if (done) go(path("skills", made));
  };
}
