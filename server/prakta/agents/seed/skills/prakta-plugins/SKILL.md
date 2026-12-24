---
name: prakta-plugins
description: 连接、配置、安装或编写 Prakta 插件：接入外部服务、登录编码 Agent、设置哪个 Bot 能用什么、新增页面、按钮、触发事件、Bot 的工具或文件预览。主人说「接上某某服务」「某某插件不能用了」「做一个插件」时用。
---
# 插件

下面的 `$P` 是 `"${PRAKTA_CLI:-prakta}"`。直接做，不用先给方案等同意；主人看得到改动，可以撤销。

## 连接和配置

```sh
$P plugin list                              # 全部插件和状态
$P plugin show <id>                         # 设置、密钥填了没有、问题、配置说明文件的路径
$P plugin set <id> key=value …              # 改设置；key= 恢复默认
$P plugin set <id> --secret KEY < <存有密钥的文件>    # --clear KEY 删除
$P plugin run <id> -- <命令>    # 命令的环境变量里有这个插件的密钥
$P plugin connect <id>                      # 检查能不能用，能用就启用
$P plugin disable <id>
$P plugin allow <id> --bot <bot> [--action 名称=allow|ask|off] [--off]
$P plugin search [关键词]                    # 插件源里有什么
$P plugin install <条目 id>
```

1. `plugin show <id>`，有配置说明就先读它。
2. 能自己查到的自己查：命令装了没有、登录的是谁、文件里写了什么。要在这台机器上安装命令或改配置，直接做。
3. 只有主人才有的（密钥、账号），用 `ask_owner` 的 `fields` 一次问完：他在卡片上填，填的内容直接存进插件。
   他把密钥发在对话里也可以：用写文件的工具存成文件，用 `--secret` 读入，再删掉文件，不要重复它。
   命令里不要出现密钥。
4. `plugin connect <id>`。失败时按它给出的原因处理，再试，直到可用。
5. 用一两句话说明现在能用什么、还缺什么。

列表和插件源里都没有的，再自己写一个。

## 编写插件

插件是一个文件夹：一份清单声明它有什么，几个 Python 函数实现它。页面、按钮、设置表单和 Bot 的工具由
Prakta 按清单生成，插件不写界面。

1. 确定三件事，能推断的不问：接入什么、在哪里显示什么、Bot 或主人可以执行什么操作。
2. `$P plugin new <id> --title "名称"` 生成一个可运行的插件并打印文件夹，在它上面改。id 用小写英文，之后不能改。
3. 改清单和代码。每改一轮运行：
   - `$P plugin check <文件夹>`：清单和代码能否加载
   - `$P plugin try <文件夹> view <名称>`、`… action <名称> --input '{"text":"…"}'`、
     `… opener <名称> --file <文件>`，设置用 `--settings '{"key":值}'`：实际运行并打印结果。
     这里密钥为空，需要密钥的部分先用假数据测试。
4. `$P plugin reload <id>` 让它出现在插件页；改了代码也用它生效。
5. 按上面的步骤要密钥、`plugin connect <id>`，再说明在哪里看、能执行什么操作。

需要账号或密钥的插件，在清单里写 `setup`：

```json
"setup": {"check": "模块:check", "guide": "SETUP.md"}
```

`check` 是 `async def check(ctx) -> prakta_sdk.Check(ok, text, account)`，实际请求一次对方的接口，失败时
`text` 写原因和处理方法；`SETUP.md` 写给 Bot 看：需要什么、在哪里获取、怎样算成功。

### 清单

`.noeta-plugin/plugin.json`。`name` 必须等于文件夹名，`api` 是 2。函数写成 `"run": "模块:函数"`，
模块就是文件夹里的 `.py` 文件；模块名要带上插件名，所有插件共用一套模块名。

| 字段 | 写什么 |
|---|---|
| `title` `description` `icon` | 名称、一句话描述、图标名 |
| `examples` `abilities` `limits` | 使用示例、提供的能力、限制，各写几条短句 |
| `settings` | 设置：`key` `title` `type`，可选 `default` `required` `description`。`"scope": "bot"` 表示每个 Bot 单独设置，`"advanced": true` 收进高级设置 |
| `secrets` | 密钥：`key`（全大写）`title` |
| `views` | 视图：`name` `title` `places` `run`。`home` 首页，`page` 左侧栏的独立页面，`side` 对话右侧（`"needs": "branch"` 只在有分支时，`"chat"` 只在跟外人的聊天旁） |
| `actions` | 操作：`name` `title` `description`（写给 Bot 看：做什么、什么时候用）`input`（同 `settings` 的写法）`run` |
| `events` | 触发事件：`name` `title` `data`。自动化可以由它触发 |
| `brings` | `jobs` 定时任务的类、`skills` 技能（放 `skills/<名字>/SKILL.md`）、`openers` 文件预览、`models` 模型来源、`mcp` MCP 服务 |

`type`：`string` `text` `number` `boolean` `choice`（带 `options`）`time` `list`，还有从 Prakta 里挑的
`bot` `project` `machine` `model` `chat`。能选择的不要让主人手填。

会花钱、会发给别人、无法恢复的操作加 `"ask": true`，Bot 执行前先请主人确认；只允许主人执行的加
`"by": ["owner"]`。

### 代码

```python
import prakta_sdk


async def latest(ctx, target): ...  # 视图，返回一种形状
async def add(
    ctx, input
): ...  # 操作，返回一句话、一种形状，或 prakta_sdk.ActionResult(text=…, shape=…)
async def deck(ctx, file): ...  # 打开文件，file.path 是文件，file.work_dir 放中间结果


class Check(prakta_sdk.Job):  # 定时任务，清单里写 "brings": {"jobs": ["模块:Check"]}
    name = "check"
    title = "检查更新"
    default_schedule = "*/10 * * * *"

    async def run(self, ctx): ...
```

- `ctx.settings["key"]` 是设置的值，`await ctx.secret("KEY")` 是密钥（未填写时为空字符串），`ctx.data_dir` 是它
  存放文件的目录，`ctx.log` 写日志，`ctx.bot_id` 是哪个 Bot 在执行。
- `await ctx.emit("事件名", key="唯一的一次", text="发生了什么", data={…})`：同一个 `key` 只算一次，
  所以可以每次都报看到的全部。
- 只能用标准库和 `httpx`，不能装别的包。网络请求都用 `httpx.AsyncClient(timeout=10)`；不要用阻塞的
  同步调用。
- 出错时抛异常，主人会看到异常信息，写明处理方法。不要把密钥写进异常、日志或返回的内容。

### 返回的形状

都在 `prakta_sdk` 里，选最贴近内容的，不要自己拼表格：

| 形状 | 用在 |
|---|---|
| `Rows(rows=(Row(text, sub, aside, href, tone, body, actions),), title, actions)` | 列表：邮件、工单、提交。`body` 是展开后的 Markdown |
| `Facts(items=(Fact(label, value, tone, href),))` | 一个对象的几项信息 |
| `Metrics(items=(Metric(label, value, delta, tone),))`、`Number(value, label, delta)` | 数字 |
| `Agenda(items=(AgendaItem(start, text, end, sub, href),))` | 日程，时间写 ISO 8601 带时区 |
| `Form(action, values, title)` | 预填的表单，主人确认或修改后提交后执行该操作 |
| `Markdown(text)`、`Url(url, title)` | 一段字、一个网页 |
| `Pages(pages=(Page(title, image, spots),), ratio)` | 分页的文件 |

`tone` 是 `good`、`wait`、`bad`，只在需要主人注意时写。`actions` 里放 `Button("操作名", {已知的输入}, "按钮文字")`，
点击执行这个插件自己的操作，缺少的输入会问主人。

清单的全部规则在 `schemas/plugin.schema.json`，现成的插件在 Prakta 源码的 `plugins/` 下。
