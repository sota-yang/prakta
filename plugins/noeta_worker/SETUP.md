# 连接 noeta

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

什么都不用填。noeta 使用 Prakta 里已连接的模型：每次运行时取所选模型的地址、API Key 和接口协议。`noeta` 命令没有
安装时，Prakta 所在的机器用自带的那一个。

## 先自己查

```sh
$P plugin show model_relay       # 有没有已连接的模型服务
$P plugin connect noeta_worker
```

- 连接成功：到此结束。
- 提示未配置模型：先连接一个模型服务（插件 `model_relay`，页面在 设置 → 模型），再连接一次。
- 提示没有找到 noeta 命令：只会出现在另外添加的机器上。在那台机器上装：`uv tool install noeta`。

## 问主人

一般不需要问。只有主人想让 noeta 用 Prakta 以外的模型服务时，才填下面几项：`ask_owner` 带
`fields: {plugin_id: "noeta_worker", keys: ["base_url", "provider", "model", "NOETA_API_KEY"]}`。

- `base_url`：OpenAI 协议的地址一般以 `/v1` 结尾，Anthropic 协议的不带 `/v1`。
- `provider`：接口协议，`anthropic`、`openai_compat`（Chat Completions）或 `openai_responses`。
- `model`：那个服务里的模型名。

## 可以改的设置

- `model`：默认模型。留空时用 Prakta 的默认模型；也可以填已连接模型的 id 或名字。
- `effort`：推理强度，`low` 到 `max`，留空由模型决定。
- `permission_mode`：`auto`（默认）、`default`（修改前确认）、`acceptEdits`（自动接受编辑）。
- `command`：指定某一个 noeta 时填，留空自动查找。

## 怎样算成功

`$P plugin connect noeta_worker` 返回成功并给出可用模型的数量，`$P plugin show noeta_worker` 里能看到模型列表。

## 常见问题

- 提示默认模型没有连接：`model` 填的模型已经没有了，清空它：`$P plugin set noeta_worker model=`。
- 少了几个模型：需要自定义请求头的模型服务，noeta 不能使用，换另一个服务里的模型。
- 只在另一台机器上连不上模型：模型服务的地址从那台机器访问不到（例如 `127.0.0.1` 或内网地址），换一个两边都能
  访问的地址。
- 运行时报 401：模型服务的 API Key 失效，去 `model_relay` 更新，noeta 这边不用改。
