# 连接飞书

飞书里有两个账号，各自登录，有一个就能用：

| 账号 | 是什么 | 登录后 |
|---|---|---|
| `bot` 机器人 | 主人自己的一个飞书应用 | 可以私聊它，也可以在群里 @ 它 |
| `me` 你的飞书账号 | 主人本人 | Bot 以主人的身份查找和处理消息、文档、日程、任务 |

主人没说要哪个时，先登录 `me` 还是 `bot` 看他的话：想在飞书里和 Bot 聊天是 `bot`，想让 Bot 看飞书里的内容是
`me`。两个都要就依次登录。

## 登录

```sh
prakta plugin show feishu        # 两个账号现在的状态
prakta plugin login feishu bot   # 打印一个网址
```

把网址原样发给主人，请他打开并确认，然后结束这一轮。确认后插件自动保存凭证并开启，不需要主人复制任何内容，也不要
让主人自己去开发者后台创建应用。再执行 `prakta plugin show feishu` 就能看到结果。

- `bot` 的页面会列出名称和权限，主人确认后应用就创建好了。
- `me` 第一次登录可能有两步：先确认一个用于登录的应用，再登录。第一个确认后执行 `prakta plugin show feishu`，把第
  二个网址也发给主人。
- `me` 需要这台机器上有 `lark-cli`。提示没有安装时，问过主人后执行 `npm install -g @larksuite/cli`，再重新登录。

## 权限

机器人需要的权限已经写在插件里，`prakta plugin show feishu` 会说出缺少哪一项。缺少时再执行一次
`prakta plugin login feishu bot`，主人在页面上确认补充即可。

默认只收到 @ 机器人的群消息。主人想让它看到群里的**所有**消息时：

```sh
prakta plugin update feishu all_messages=true
prakta plugin login feishu bot
```

这一项要企业管理员批准，批准前会一直显示缺少权限。主人没提就不要开。

## 主人想用已有的应用

登录 `bot` 时打开的页面可以选择已有的应用。如果主人只有 App ID 和 App Secret，用 `ask_owner` 带
`fields: {plugin_id: "feishu", keys: ["FEISHU_APP_ID", "FEISHU_APP_SECRET"]}`，保存后再执行一次
`prakta plugin login feishu bot`，它会给这个应用补上缺少的权限，并记下主人是谁。

## 怎样算成功

- `bot`：主人私聊机器人能得到回复。要放进群里，请主人在群设置里添加这个机器人并说一句话，`prakta channel list`
  会列出这个群，再执行 `prakta channel update feishu/<chat_id> --bot <Bot> --wake mention`。
- `me`：`lark-cli im +chat-search --as user --query <群名>` 能找到主人的群。

## 常见问题

- 应用尚未启用：企业要求审核应用，等管理员通过。
- 主人的消息没有被认出来：重新登录 `bot`，它会重新记下主人的 open_id。
- 用 `/ai` 调用（`own_channel`）：从主人的账号发送消息，飞书可能限制这样的账号。先告诉主人，再打开。
