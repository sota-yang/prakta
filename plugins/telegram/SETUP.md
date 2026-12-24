# 连接 Telegram 机器人

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

- 机器人的 `TELEGRAM_BOT_TOKEN`，只能由主人在 Telegram 里向 @BotFather 要。
- 主人的数字用户 ID（`owner_user_id`），可以由你取得，不用问。
- Prakta 所在的机器能访问 `api.telegram.org`。

## 先自己查

```sh
$P plugin show telegram                                             # 看哪些已经填了
curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://api.telegram.org
```

第二条返回 `000` 是访问不到：先解决网络，否则填了 Token 也连不上。服务会使用环境变量 `HTTPS_PROXY`。

## 请主人创建机器人

用 `ask_owner` 说明步骤，并带 `fields: {plugin_id: "telegram", keys: ["TELEGRAM_BOT_TOKEN"]}`：

1. 打开 https://t.me/BotFather ，发送 `/newbot`，按提示起名字，用户名要以 `bot` 结尾。
2. 把它回复里的 Token（形如 `123456:ABC…`）填进来。已有机器人时发送 `/token`。
3. 要让机器人看到群里没有 @ 它的消息：发送 `/setprivacy`，选这个机器人，选 Disable。已经在群里的要移出再加回来。

## 取得主人的用户 ID

先填占位值并连接，请主人给机器人发一条私聊消息，再读发送者：

```sh
$P plugin set telegram owner_user_id=0; $P plugin connect telegram
$P binding list --unbound --channel telegram --json     # last_sender_name 是主人的那条，取 last_sender_id
$P plugin set telegram owner_user_id=<last_sender_id>
```

列表里有不止一个人时，先向主人核对名字。这个 ID 决定谁被当成主人，不能填错。

## 怎样算成功

`$P plugin connect telegram` 返回成功和 `@机器人名`，主人私聊机器人能得到回复。

把 Bot 放进群：请主人把机器人加进群并说一句话，`$P binding list --unbound --channel telegram` 会列出这个群，再执行
`$P binding set --channel telegram --chat <chat_id> --agent <Bot> --wake mention`。

## 常见问题

- 提示 Token 不正确：复制时少了一段，或在 @BotFather 里重置过，重新获取。
- 提示设置了 Webhook：这个机器人正被别的服务使用。确认主人同意后，请他在浏览器打开
  `https://api.telegram.org/bot<Token>/deleteWebhook`，或换一个机器人。
- 日志里反复出现 409：另一个程序也在用同一个 Token 收消息，停掉它或换一个机器人。
- 提示隐私模式已开启：不影响私聊和 @；要看全部群消息按上面第 3 步关闭。
- 机器人读不到它启动前的历史消息，需要历史和搜索时用「Telegram 本人号」。
