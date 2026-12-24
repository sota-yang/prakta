# 设置资讯

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

至少一个订阅源：RSS 或 Atom 的地址（`sources`）。不需要账号和密钥。

## 问主人

用 `ask_owner` 问想看哪些内容，可多选，也可以直接给网站名。常用的地址：

| 内容 | 地址 |
| --- | --- |
| Hacker News | `https://news.ycombinator.com/rss` |
| 少数派 | `https://sspai.com/feed` |
| 36 氪 | `https://36kr.com/feed` |
| Solidot | `https://www.solidot.org/index.rss` |
| InfoQ 中文 | `https://www.infoq.cn/feed` |
| 阮一峰的网络日志 | `https://www.ruanyifeng.com/blog/atom.xml` |
| OpenAI 新闻 | `https://openai.com/news/rss.xml` |
| Hugging Face 博客 | `https://huggingface.co/blog/feed.xml` |
| GitHub 某个仓库的新版本 | `https://github.com/<owner>/<repo>/releases.atom` |

## 自己找地址

主人给的是网站名或网页地址时，从网页里读订阅地址：

```sh
curl -sSL -m 15 <网页地址> | grep -oiE '<link[^>]+(rss|atom)\+xml[^>]*>'
```

没有结果时试 `/feed`、`/rss`、`/rss.xml`、`/atom.xml`、`/index.xml`。写入前确认返回的是 XML：

```sh
curl -sSL -m 15 <订阅地址> | head -c 200
```

网站没有订阅源就直接告诉主人，不要填网页地址。

## 设置

```sh
$P plugin show news                                   # 先看已有的订阅源
$P plugin set news sources=https://sspai.com/feed,https://news.ycombinator.com/rss
$P plugin connect news
```

`sources` 会替换整个列表，新增时把原有的一起写上。地址里有逗号时用 JSON：`sources='["https://…"]'`。

- `limit`：今天页显示的条数，默认 5。
- `refresh_minutes`：更新间隔，默认 60 分钟。

## 怎样算成功

`$P plugin connect news` 返回成功和可用的数量，今天页出现资讯。

## 常见问题

- 提示某个订阅源无法读取：其他的不受影响。地址失效就换掉或删除。
- 浏览器能打开、这里读不到：这台机器访问不到那个网站，或网站拒绝程序访问，换一个来源。
- 资讯总是同一个网站的：按发布时间排序，更新频繁的会占满，调大 `limit` 或去掉它。
