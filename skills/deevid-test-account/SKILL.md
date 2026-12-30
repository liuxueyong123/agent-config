---
name: deevid-test-account
description: 用 Deevid 测试账号登录测试环境、切换实验分组，在测试环境新建实验。在 dev 站点、PR 预览或本地前端上做要登录、要特定套餐或积分、要特定实验组、要未登录访客的浏览器测试和 e2e 时读，中途换账号或换组时也读。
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
python3 -I <skill-dir>/scripts/account.py open e2e-pro --space "<task space 名>" --ab <实验名>
```

- 它用这个账号的 profile 建 task space（同名的已经在时接着用，新开一页），没登录时自动登录，最后打印账号现状。命令超时设 4 分钟：全新的 profile 第一次加载要一两分钟。
- `--url` 默认是 dev 站点首页，也可以是 PR 预览或 `http://localhost:<端口>/…`，别的地址会被拒绝。dev 站点和 PR 预览的地址在 `dev-flow-stage` skill 的 `projects.json` 里（`devUrls`）。每个域名各自登录一次。
- `--ab` 查这个账号的实验分组，可以写多次；场景和实验无关时不写。结果在 `experiments` 里：`user` 是按账号分的组，`visitor` 是按访客分的组，`winner` 是已经定下的胜出组。

打印的结果里：

| 字段 | 怎么用 |
| --- | --- |
| `page` | 打开的那一页。后面用 `useTaskSpace("<task space 名>")` 和 `task.page("<page>")` 接着操作。返回时页面可能还在加载，先等要看的元素出现 |
| `status` | 实际的套餐和积分。**以它为准**，清单可能过时；和场景要求不符时换账号，都不符时报“没法验证” |
| `sharedWith` | 正在用同一个账号的其他 task space。几个会话同时用一个账号是正常的，照常测，见下面“和别的会话共用账号” |
| `ok: false` | 看 `error`。报密码错误或读不到密码时停下来告诉用户，只试这一次 |

换账号时用另一个 task space 名再 `open` 一次，原来的留着。用户要测几个账号，就开几个 space。

**和别的会话共用账号**：自己新建一个项目，在里面随便加素材、加片段、改时间线、生成，互不影响。账号里没有现成的数据时也这样自己造，不要因为“账号有人在用”或“项目是空的”就跳过场景。只有这几样是整个账号共用的：

- **项目和素材**：只改、只删自己建的，别人的项目不动。
- **积分**：别的会话也在花，核对扣了多少时看这次操作的扣费记录，不拿前后余额相减。要把积分花光才能测的场景，等别人用完再测。
- **进行中的任务数**：有上限，提示任务太多时等一会儿再试，不算缺陷。
- **实验分组**：切换的规则见第 3 节。场景依赖分组时，测之前用 `--ab` 查一次当时的组。

## 3. 切换实验分组

场景要求账号在某个组，或者要看别的实验对这个需求的影响时，直接把账号固定过去，不用问用户：

```bash
python3 -I <skill-dir>/scripts/account.py set-group e2e-pro --ab <实验名>=<组名> --ab <另一个实验名>=<组名>
python3 -I <skill-dir>/scripts/account.py restore-group e2e-pro
```

1. 先 `open` 过这个账号，并看 `sharedWith`：别的会话正在用同一个账号时不切，换一个账号，或者等它用完。分组跟着账号走，切了会影响它。只有切分组要避开，账号已经在要测的组时照常测。
2. `set-group` 改完立刻生效，刷新页面再测。几个实验一起写时，有一个改不了就全都不改。
3. 测完这一组马上 `restore-group`，它把改过的实验全部改回最初的组。中途失败、提前停下时也要恢复。`list` 里有 `changedGroups` 的账号就是还没恢复的。

- **改不了的**：已经定了胜出组的实验，所有人都走胜出组。报“没法验证”，写明实验名和胜出组，由用户决定。
- **`conditions`**：结果里有它时，说明这个实验有前提条件（国家、订阅、UTM、互斥实验等），账号不满足时仍然走默认组。页面表现和分组对不上时，先看这里，不要当成缺陷。
- **访客**：访客 ID 每个域名不同，先在要测的域名上 `open e2e-guest` 再切，恢复之后才能换域名。
- 分组只通过这两个命令改，不用 TablePro 等工具直接改库：Redis 里有一小时的缓存，只改库时新旧两组会混着出现。已有实验的配置（流量、胜出组、条件）是所有人共用的，不改。

### 实验还没有时

这次需求自己要用的新实验，测试环境里还没有的，由编码会话在写环境说明时建。e2e 会话不建，查不到时用到它的场景报“没法验证”。

```bash
python3 -I <skill-dir>/scripts/account.py create-experiment <实验名> --variant a --variant b --description "<哪个需求>"
```

- **实验名和组名从代码里登记的常量抄**，不手打。接口没有删除，建错了告诉用户，由用户下线。
- **比例**：**对照组写在第一个 `--variant`**，不管代码里的先后。不写比例时第一组 100、其余 0，`--default` 不影响比例。这样默认所有人都在对照组，免得影响测试环境里的其他人；要测的账号再用 `set-group` 单独切。用户另定了测试环境的比例时，每组都写成 `a=50` 这样，加起来等于 100。线上打算的比例不用在这里。
- **默认组**不写就是第一组，要换用 `--default <组名>`。
- **已经有同名的**，它只打印现有配置（`created: false`），什么都不改。分组、比例和要的不一样时，写进回复告诉用户，不自己改。
- **前提条件**（国家、订阅、UTM、互斥实验）它不配。场景要测条件本身时，写“需要主人安排”。
- **按访客分组的实验**：有的在前端代码里写死比例、自己分组再上报，这里的比例管不到，新访客仍会分到实验组。看代码确认是这一种时，在环境说明里写上。**这种实验只收还没有访客记录的新访客**：`e2e-guest` 以前打开过站点的话，页面一直显示默认组，也没有分组记录，`set-group` 会报“还没进”，再 `open` 几次都一样。这时照下面“约束”里的清法只清这一个站点的状态，变成新访客，打开用到实验的页面进组，再 `set-group`。清完还是进不了的，报“没法验证”。

## 4. 公用脚本

点按钮、读弹窗、截图、调接口、操作画布、拖动、逐帧记录、和 agent 对话、等生成结束，先用 `scripts/e2e.mjs`，不要自己再写一套：

```bash
ego-browser nodejs <<'EOF'
const e2e = await import("file://<skill-dir>/scripts/e2e.mjs");
const page = (await useTaskSpace("<task space 名>")).page("p1");
await e2e.prepare(page);
const projectId = await e2e.newProject(page);
await e2e.sendChat(page, "Generate exactly one image: a red ball. Do not ask questions.");
console.log(await e2e.waitChat(page), await e2e.waitAssets(page, "IMAGE", projectId));
await e2e.selectNode(page, (await e2e.nodes(page))[0].id);
await e2e.shot(page, "<流程目录>/e2e/acceptance/evidence/1/A1-1.png");
EOF
```

| 用途 | 函数 |
| --- | --- |
| 页面 | `prepare(page, { width, height })` 固定视口，**每个脚本开头都要调**；`shot(page, 路径)`；`until(检查函数, { timeout, every })` |
| 控件 | `click(page, 名字, { within, nth, button, timeout })`，名字是 `aria-label` 或按钮文字，字符串要完全相等，也可以给正则；`control(page, 名字)` 只看状态不点；`overlays(page)` 读开着的弹窗、菜单和气泡 |
| 提示条和请求 | `record(page)` 开始记，整页刷新后重新调；`recorded(page)` 取记录；`waitToast(page, 正则)` |
| 接口 | `api(page, 方法, 路径, 请求体)` 用页面的登录态调测试后端，直接返回数据；`apiMany(page, [[方法, 路径, 请求体], …])` |
| 生成 | `assets(page, "VIDEO", { projectId })`；`waitAssets(page, "VIDEO", projectId, { count, timeout })` |
| 画布 | `newProject(page)`、`openCanvas(page, projectId)`、`closeAgent(page)` 收起右边的 Agent 面板；`nodes(page)`、`addNode(page, "Image", { at })`、`selectNode(page, 标题或 id)`、`boxSelect(page, [标题或 id, …])`、`clearSelection(page)`、`nodeMenu(page, 标题或 id)`；`fitCanvas(page)`、`blankPoint(page)`、`settle(page)` |
| 拖画布节点 | `dragNode(page, 标题或 id, { by: [横, 竖] })`，拖到某个位置上用 `{ to: [x, y] }`；返回移动距离、选中的节点、拖动中和松手后的工具栏和面板 |
| 拖别的东西 | `dragMouse(page, [x, y], [x, y], { step, hold, shift, during })`，比如分隔线、时间线片段；`during` 在松手前执行，用来截图 |
| 逐帧记录 | `watchFrames(page, 页面里执行的函数, 参数)` 开始，`stopFrames(page)` 取回，用来查动画和一闪而过的状态 |
| 时间线 | `clips(page)`，只有视频和音频片段，没有字幕 |
| 对话 | `sendChat(page, 文字)`、`waitChat(page)`、`chatText(page)` |

拖画布节点的例子，测拖动时不显示工具栏和面板、移动 3px 算单击：

```js
await e2e.closeAgent(page);
const node = await e2e.addNode(page, "Image");
await e2e.clearSelection(page);
const drag = await e2e.dragNode(page, node.id, {
  by: [-160, 40],
  during: () => e2e.shot(page, "<证据目录>/A1-dragging.png"),
});
// drag.dragFrames > 0 说明真的拖起来了，drag.overlayFrames === 0 说明拖动中每一帧都没有工具栏和面板
await e2e.clearSelection(page);
const tap = await e2e.dragNode(page, node.id, { by: [3, 0] });
// tap.dragFrames === 0、tap.moved 为空，说明算单击；tap.overlays 是松手后显示的工具栏和面板
```

- **判断“拖动中没有出现”时，先看 `dragFrames` 大于 0**：没拖起来时 `overlayFrames` 也是 0。选中多个节点一起拖时，多选工具栏本来就一直显示，`overlayFrames` 大于 0 是正常的。
- 画布会缩放和平移，每次操作前用 `nodes(page)` 重新取位置，不要把坐标写死在脚本里。
- 点不到时错误里会列出当时看得见的控件，照着改名字，不用另外写脚本去查。
- 等待类函数到时间返回 `false`、`null` 或 `done: false`，不代表失败，再调一次接着等。单个脚本控制在 90 秒以内，命令超时设得比它长。
- 测 PR 预览或本地前端时，`newProject`、`openCanvas` 传 `{ site: "<那个地址>" }`。
- 自己建的项目用完删掉：`api(page, "DELETE", "/creative-projects/<projectId>")`。报告里要留给用户看的不删。
- 只服务这个需求的函数写在流程目录的 `e2e/` 下。换个需求也用得上的，或者页面改版后这里的函数失效了，直接改 `e2e.mjs`，在 dev 站点跑通再存，并在回复里说一声。

## 5. 收尾

- 切过分组的账号都已经 `restore-group`。
- 报告里写明每个场景用的账号、当时的套餐和积分，以及实验分组。
- 结束时对自己开的每个 task space 调 `finish({ keep: [] })`。登录状态留在 profile 里，不要退出登录，下次直接用。

## 约束

- 登录只通过 `account.py`。密码和管理密钥在钥匙串里，由脚本读取；密码、密钥、cookie、令牌不读出来，也不写进回复、报告和截图。管理密钥只通过 `account.py` 用，不拿它调别的接口。
- 不改测试账号的密码、邮箱和订阅，不注册新账号。
- 要清掉残留状态时只清一个站点，清法看 `ego-browser` skill 的 `references/clearing-state.md`。

清单在 `~/.config/deevid-e2e/accounts.json`。用户给了新账号时往里加一项，请用户在 ego 里新建同名 profile，并自己在终端运行 `security add-generic-password -U -s deevid-e2e -a <账号 id> -w` 存密码。
