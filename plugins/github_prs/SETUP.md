# 连接 GitHub

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

- Prakta 所在的机器上有 `gh` 命令，并且登录了主人的 GitHub 账号。插件直接用这个登录，不需要填 Token。
- 要关注的仓库（可选）。不填也能列出和主人有关的 PR；填了才会报告这些仓库的变化。

## 先自己查

```sh
gh auth status
$P plugin connect github_prs
```

已登录就能连接成功，接着设置仓库，不要再问登录的事。

没有 `gh` 时自己装：macOS 用 `brew install gh`；Linux 不需要 root：

```sh
t=$(basename "$(curl -fsSLo /dev/null -w '%{url_effective}' https://github.com/cli/cli/releases/latest)")
a=$(uname -m | sed 's/x86_64/amd64/; s/aarch64/arm64/')
curl -fsSL "https://github.com/cli/cli/releases/download/$t/gh_${t#v}_linux_$a.tar.gz" | tar xz -C /tmp
install -D "/tmp/gh_${t#v}_linux_$a/bin/gh" ~/.local/bin/gh
```

## 没有登录时

```sh
nohup gh auth login --hostname github.com --git-protocol https --skip-ssh-key --web \
  < /dev/null > /tmp/gh-login.txt 2>&1 &
sleep 4; cat /tmp/gh-login.txt
```

把里面的一次性代码和网址 https://github.com/login/device 发给主人，请他打开网址、登录、输入代码。命令会自己
结束，之后 `gh auth status` 显示已登录，再删掉 `/tmp/gh-login.txt`。主人更想用 Token 时：在
https://github.com/settings/tokens 创建 classic Token，勾选 `repo`、`read:org`、`workflow`，发来后执行
`printf %s 'Token' | gh auth login --with-token`。

## 问主人关注哪些仓库

先列出他最近在用的，再用 `ask_owner` 做成可多选的选项：

```sh
gh repo list --limit 10 --json nameWithOwner --jq '.[].nameWithOwner'
gh search prs --involves=@me --limit 30 --json repository --jq '[.[].repository.nameWithOwner]|unique|.[]'
$P plugin set github_prs repos=owner/a,owner/b
```

其他设置有默认值：`merge_method`（`merge`、`squash`、`rebase`，看仓库的合并记录决定），`include_comments`（是否报告
新评论），`limit`（最多显示几个）。

## 怎样算成功

`$P plugin connect github_prs` 返回成功和账号名。想让某个 Bot 在 PR 变化时自动处理，用
`$P schedule events` 看事件名，再 `$P schedule create --agent <Bot> --event github_prs.checks_failed --message "…"`。
合并 PR 默认需要主人确认；要改就用 `$P plugin allow github_prs --bot <Bot> --action merge=ask`。

## 常见问题

- 终端里能用，这里说没有找到 gh：服务的 PATH 里没有它，链接到 `/usr/local/bin` 或 `~/.local/bin` 后重启机器服务。
- 看不到某个组织的仓库：组织启用了 SSO，请主人在 https://github.com/settings/tokens 或
  https://github.com/settings/applications 里给这个登录授权。
- 重跑检查被拒绝：登录缺少 `workflow` 权限，运行 `gh auth refresh -s workflow`，同样会给出代码和网址。
- 只支持 github.com，不支持 GitHub Enterprise Server。
