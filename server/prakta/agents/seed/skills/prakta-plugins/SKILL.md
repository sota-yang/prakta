---
name: prakta-plugins
description: 写或改一个 Prakta 插件：接一个外部服务、多一个页面或按钮、发生某件事就通知 Bot、给 Bot 一个新工具、让一种文件能打开。主人的消息以「做一个插件：」「改插件「名字」（id）：」开头，或说「接上某某服务」而现有插件里没有时用。
---
# 写一个插件

插件是一个文件夹：一份清单说它有什么，几个 Python 函数把它做出来。页面、按钮、设置框、Bot 的
工具都是 Prakta 照清单画的，插件自己不写界面。下面的 `$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 步骤

1. `$P plugin list` 看是不是已经有了；有就告诉主人去插件页打开，不要重写。
2. 弄清楚三件事，缺的一次问完：接什么、想在哪里看到什么、想让 Bot 或自己按一下做什么。
   需要密钥的，告诉主人去哪里拿，但**不要让他把密钥发给你**：在清单里写成 `secrets`，他在插件的
   设置里自己填。
3. `$P plugin new <id> --title "名字"` 得到一个能跑的小插件（打印出文件夹），在它上面改。id 用小写英文，
   以后不能改。
4. 改清单和代码。每改一轮就：
   - `$P plugin check <文件夹>`：清单对不对、代码能不能加载
   - `$P plugin try <文件夹> view <名字>`、`… action <名字> --input '{"text":"…"}'`、
     `… opener <名字> --file <文件>`，设置用 `--settings '{"key":值}'`：真的跑一遍，打印会显示的内容
   密钥在这里是空的，要密钥的部分先用假数据试通，等主人填了再看。
5. `$P plugin reload <id>`：新插件会出现在插件页，**默认是关的，由主人打开**，不要替他开。已经打开的
   插件改了代码也用它生效。
6. 告诉主人：做了什么、放在哪里看、要填什么、它会读写什么。

## 清单

`.noeta-plugin/plugin.json`。`name` 必须等于文件夹名，`api` 是 2。函数写成 `"run": "模块:函数"`，
模块就是文件夹里的 `.py` 文件；模块名要带上插件名，所有插件共用一套模块名。

| 字段 | 写什么 |
|---|---|
| `title` `description` `icon` | 名字、一句话、图标名 |
| `examples` `abilities` `limits` | 主人可以怎么说、让 Bot 能做什么、不做什么，各写几句短的 |
| `settings` | 要填的：`key` `title` `type`，可选 `default` `required` `description`。`"scope": "bot"` 表示每个 Bot 各填各的，`"advanced": true` 表示很少改，页面会收起来 |
| `secrets` | 密钥：`key`（全大写）`title` |
| `views` | 显示的：`name` `title` `places` `run`。`home` 今天页，`page` 左边自己一页，`side` 对话右边（`"needs": "branch"` 只在有分支时，`"chat"` 只在跟外人的聊天旁） |
| `actions` | 能做的：`name` `title` `description`（写给 Bot 看：做什么、什么时候用）`input`（同 `settings` 的写法）`run` |
| `events` | 会报告的：`name` `title` `data`。主人可以定「发生这件事就让某个 Bot 去办」 |
| `brings` | `jobs` 定时跑的类、`skills` 技能（放 `skills/<名字>/SKILL.md`）、`openers` 打开某种文件、`models` 模型来源、`mcp` MCP 服务 |

`type`：`string` `text` `number` `boolean` `choice`（带 `options`）`time` `list`，还有从 Prakta 里挑的
`bot` `project` `machine` `model` `chat`。能挑的不要让主人手填名字。

动作要写对两件事：会花钱、会发给别人、删了找不回的，加 `"ask": true`，Bot 用之前先问主人；只该主人
自己按的，加 `"by": ["owner"]`。

## 代码

```python
import prakta_sdk


async def latest(ctx, target): ...  # 视图，返回一种形状
async def add(
    ctx, input
): ...  # 动作，返回一句话、一种形状，或 prakta_sdk.ActionResult(text=…, shape=…)
async def deck(ctx, file): ...  # 打开文件，file.path 是文件，file.work_dir 放中间结果


class Check(prakta_sdk.Job):  # 定时的活，清单里写 "brings": {"jobs": ["模块:Check"]}
    name = "check"
    title = "看看有没有新的"
    default_schedule = "*/10 * * * *"

    async def run(self, ctx): ...
```

- `ctx.settings["key"]` 是填的值，`await ctx.secret("KEY")` 是密钥（没填是空字符串），`ctx.data_dir` 是它
  自己放文件的地方，`ctx.log` 写日志，`ctx.bot_id` 是在替哪个 Bot 做。
- `await ctx.emit("事件名", key="唯一的一次", text="发生了什么", data={…})`：同一个 `key` 只算一次，
  所以可以每次都报看到的全部。
- 只能用标准库和 `httpx`，不能装别的包。网络请求都用 `httpx.AsyncClient(timeout=10)`；不要用会卡住的
  同步调用。
- 出错就抛异常，主人会看到那句话，写清楚该怎么办。不要把密钥写进异常、日志或返回的内容。

## 形状

都在 `prakta_sdk` 里，挑最贴近内容的，不要自己拼表格：

| 形状 | 用在 |
|---|---|
| `Rows(rows=(Row(text, sub, aside, href, tone, body, actions),), title, actions)` | 一条条的东西：邮件、单子、提交。`body` 是点开看的 Markdown |
| `Facts(items=(Fact(label, value, tone, href),))` | 一样东西的几个情况 |
| `Metrics(items=(Metric(label, value, delta, tone),))`、`Number(value, label, delta)` | 数字 |
| `Agenda(items=(AgendaItem(start, text, end, sub, href),))` | 带时间的，时间写 ISO 8601 带时区 |
| `Form(action, values, title)` | 让主人看一眼、改一改再做：填好的表单，按下就跑那个动作 |
| `Markdown(text)`、`Url(url, title)` | 一段字、一个网页 |
| `Pages(pages=(Page(title, image, spots),), ratio)` | 分页的文件 |

`tone` 是 `good`、`wait`、`bad`，只在主人该留意时写。`actions` 里放 `Button("动作名", {已知的输入}, "按钮上的字")`，
按下就跑这个插件自己的动作，差的输入会问主人。

清单的全部规则在 `schemas/plugin.schema.json`，现成的插件在 Prakta 源码的 `plugins/` 下。
