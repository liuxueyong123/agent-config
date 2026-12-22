---
name: deevid-test-account
description: 用 Deevid 测试账号登录测试环境、切换实验分组。在 dev 站点、PR 预览或本地前端上做要登录、要特定套餐或积分、要特定实验组、要未登录访客的浏览器测试和 e2e 时读，中途换账号或换组时也读。
---

# Deevid 测试账号

每个测试账号对应 ego 里一个同名的 profile，cookie 和本地存储各自独立。换账号就是换 profile，不用退出登录。操作浏览器的办法看 `ego-browser` skill。

下文 `<skill-dir>` 指本 skill 所在的目录。

## 1. 选账号

运行 `python3 -I <skill-dir>/scripts/account.py list`，按 `plan`、`useFor`、`avoid` 给每个场景选一个账号：

- 用户指定了账号时照用户说的。
- 场景没有特殊要求时用 `e2e-pro`。
- 未登录的场景用 `e2e-guest`。
- 清单里没有合适的账号时，这个场景报“没法验证”，写明缺什么样的账号。

用户平时的 profile（名字不以 `e2e-` 开头的）只在用户明说用自己的账号时用。

## 2. 打开

```bash
python3 -I <skill-dir>/scripts/account.py open e2e-pro --space "<task space 名>" --url https://deevid-dev.deepjoy.me/app --ab <实验名>
```

- 它用这个账号的 profile 建 task space（同名的已经在时接着用，新开一页），没登录时自动登录，最后打印账号现状。命令超时设 4 分钟：全新的 profile 第一次加载要一两分钟。
- `--url` 默认是 dev 站点首页，也可以是 PR 预览或 `http://localhost:<端口>/…`，别的地址会被拒绝。每个域名各自登录一次。
- `--ab` 查这个账号的实验分组，可以写多次；场景和实验无关时不写。结果在 `experiments` 里：`user` 是按账号分的组，`visitor` 是按访客分的组，`winner` 是已经定下的胜出组。

打印的结果里：

| 字段 | 怎么用 |
| --- | --- |
| `page` | 打开的那一页。后面用 `useTaskSpace("<task space 名>")` 和 `task.page("<page>")` 接着操作。返回时页面可能还在加载，先等要看的元素出现 |
| `status` | 实际的套餐和积分。**以它为准**，清单可能过时；和场景要求不符时换账号，都不符时报“没法验证” |
| `sharedWith` | 正在用同一个账号的其他 task space。不是你开的就先别做会改积分和数据的操作，告诉用户 |
| `ok: false` | 看 `error`。报密码错误或读不到密码时停下来告诉用户，只试这一次 |

换账号时用另一个 task space 名再 `open` 一次，原来的留着。用户要测几个账号，就开几个 space。

## 3. 切换实验分组

场景要求账号在某个组，或者要看别的实验对这个需求的影响时，直接把账号固定过去，不用问用户：

```bash
python3 -I <skill-dir>/scripts/account.py set-group e2e-pro --ab <实验名>=<组名> --ab <另一个实验名>=<组名>
python3 -I <skill-dir>/scripts/account.py restore-group e2e-pro
```

1. 先 `open` 过这个账号，并看 `sharedWith`：别的会话正在用同一个账号时不切，换一个账号，或者等它用完。分组跟着账号走，切了会影响它。
2. `set-group` 改完立刻生效，刷新页面再测。几个实验一起写时，有一个改不了就全都不改。
3. 测完这一组马上 `restore-group`，它把改过的实验全部改回最初的组。中途失败、提前停下时也要恢复。`list` 里有 `changedGroups` 的账号就是还没恢复的。

- **改不了的**：已经定了胜出组的实验，所有人都走胜出组。报“没法验证”，写明实验名和胜出组，由用户决定。
- **`conditions`**：结果里有它时，说明这个实验有前提条件（国家、订阅、UTM、互斥实验等），账号不满足时仍然走默认组。页面表现和分组对不上时，先看这里，不要当成缺陷。
- **访客**：访客 ID 每个域名不同，先在要测的域名上 `open e2e-guest` 再切，恢复之后才能换域名。
- 分组只通过这两个命令改，不用 TablePro 等工具直接改库：Redis 里有一小时的缓存，只改库时新旧两组会混着出现。实验本身的配置（流量、胜出组、条件）是所有人共用的，不改。

## 4. 收尾

- 切过分组的账号都已经 `restore-group`。
- 报告里写明每个场景用的账号、当时的套餐和积分，以及实验分组。
- 结束时对自己开的每个 task space 调 `finish({ keep: [] })`。登录状态留在 profile 里，不要退出登录，下次直接用。

## 约束

- 登录只通过 `account.py`。密码和管理密钥在钥匙串里，由脚本读取；密码、密钥、cookie、令牌不读出来，也不写进回复、报告和截图，不用管理密钥调别的接口。
- 不改测试账号的密码、邮箱和订阅，不注册新账号。
- 要清掉残留状态时只清一个站点，清法看 `ego-browser` skill 的 `references/clearing-state.md`。

清单在 `~/.config/deevid-e2e/accounts.json`。用户给了新账号时往里加一项，请用户在 ego 里新建同名 profile，并自己在终端运行 `security add-generic-password -U -s deevid-e2e -a <账号 id> -w` 存密码。
