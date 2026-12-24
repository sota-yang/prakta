# 连接飞书机器人

`$P` 是 `"${PRAKTA_CLI:-prakta}"`，`$B` 是它所在的目录：`B=$(dirname "$(readlink -f "$(command -v "$P")")")`。

## 需要什么

一个飞书自建应用的 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`，和主人在这个应用下的 open_id（`owner_id`）。
这三样可以由一条命令拿到，主人只要打开网址确认一次。

先看有没有填过：`$P plugin show feishu`。都有了就直接 `$P plugin connect feishu`。

## 推荐：创建一个新应用

```sh
nohup "$B/prakta-feishu-app" --name Prakta > /tmp/feishu-app.txt 2>&1 &
sleep 8; cat /tmp/feishu-app.txt
```

把网址原样发给主人，请他用飞书登录、核对名称和权限后确认。确认后命令会把 App ID、App Secret、平台和主人的
open_id 直接存进插件，文件里出现「已保存到插件」就完成了。App Secret 不会显示出来。

机器人要在群里看到**没有 @ 它**的消息时，加上 `--all-messages`；这个权限要企业管理员审批，主人没提就不要加。

## 主人想用已有的应用

用 `ask_owner` 带 `fields: {plugin_id: "feishu", keys: ["FEISHU_APP_ID", "FEISHU_APP_SECRET"]}`。它们在
https://open.feishu.cn/app 打开那个应用后的「凭证与基础信息」页（Lark 是 https://open.larksuite.com/app，并执行
`$P plugin set feishu domain=lark`）。再请主人在同一个应用里确认：

1. 添加应用能力：机器人。
2. 权限管理：`im:message.p2p_msg:readonly`、`im:message.group_at_msg:readonly`、`im:message:send_as_bot`、
   `im:message:readonly`、`im:chat:readonly`、`contact:user.base:readonly`。
3. 事件与回调：订阅方式选「使用长连接接收事件」，添加事件 `im.message.receive_v1` 和回调 `card.action.trigger`。
   保存长连接方式时插件必须已经连接。
4. 版本管理与发布：创建版本并发布。

然后取得 `owner_id`：先填占位值并连接，请主人给机器人发一条私聊消息，再读发送者：

```sh
$P plugin set feishu owner_id=0; $P plugin connect feishu
$P binding list --unbound --channel feishu --json     # last_sender_name 是主人的那条，取 last_sender_id
$P plugin set feishu owner_id=ou_xxx
```

## 怎样算成功

`$P plugin connect feishu` 返回成功和机器人的名字，主人私聊机器人能得到回复。

把 Bot 放进群：请主人在群设置里添加这个机器人并说一句话，`$P binding list --unbound --channel feishu` 会列出这个
群，再执行 `$P binding set --channel feishu --chat <chat_id> --agent <Bot> --wake mention`。

## 常见问题

- 提示应用没有启用：版本还没发布，或在等管理员审核。
- 连接成功但收不到消息：没有添加 `im.message.receive_v1`，或订阅方式不是长连接；改完要重新发布版本。
- 群里只收到 @ 它的消息：缺少 `im:message.group_msg`，在权限管理里申请，管理员通过后生效。
- 提示 App ID 或 App Secret 不正确：多半是平台选错了，对照网址是 feishu.cn 还是 larksuite.com 改 `domain`。
- 主人的消息没有被认出来：`owner_id` 是别的应用下的 open_id，按上面的方法重新取。
