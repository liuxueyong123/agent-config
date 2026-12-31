# 个人 Agent 配置

通过 Git 管理个人全局规则和选定的 skill，使用软链接让 Codex、Claude Code、Pi 和 Antigravity 直接读取仓库中的同一份真实文件。

## 当前内容

- `AGENTS.md`：共享全局规则，分别通过 `~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md`、`~/.pi/agent/AGENTS.md` 和 `~/.gemini/config/AGENTS.md` 加载。
- `skills/code-review-and-quality/`：代码质量审查 skill，包含安全与性能检查清单。
- `skills/code-simplification/`：保持行为不变的代码简化 skill。
- `skills/deevid-tracking-doc/`：Deevid 埋点文档 skill，包含模板与界面元数据。怎么传到飞书、之后怎么更新也写在这里，`dev-flow-stage` 的交接阶段和 personal-agent 助理的 `test-card` skill 都照它做。
- `skills/humanizer-zh/`：中文文本润色 skill，去除空话、重复和模板化表达，同时保留事实、确定程度和作者声音。来自 [op7418/Humanizer-zh](https://github.com/op7418/Humanizer-zh)，随附上游的 MIT `LICENSE`。`AGENTS.md`「文档语言」一节规定了它的自动触发范围。
- `skills/implementation-handoff/`：实现交接 skill。
- `skills/quick-review/`：单模型代码 review skill，是日常说「review 一下代码」时的默认入口。新开 2 个子代理分别按上面两个审查 skill 只读审查改动，主会话逐条复核后只输出问题清单，不修改代码。不依赖 `cross-review`，在有子代理工具的客户端都能运行；其中的 `scripts/collect-diff.sh`、`scripts/split-diff.py` 和 `prompts/review.md` 同时供 `cross-review` 使用。`quick-review` 和 `cross-review` 都按 diff 行数分档：8000 行以内一批审完，8000 到 16000 行由 `split-diff.py` 按模块自动拆成 2 批，超过 16000 行才停下来询问用户。
- `skills/dev-flow-stage/`：开发流程里外部会话的阶段做法，由个人助理派活时点名使用。`stages/` 下每个阶段一份（讨论、写 spec、编码、设计稿核对、code review、部署、e2e、修复、交接、验收修改、处理主人的决定），spec 定稿后在 Lark 产品文档上写评论的做法在 `stages/product-doc.md`，讨论结束时和决定清单一起给主人确认的技术概要怎么写在 `stages/tech-brief.md`；`scripts/flow.py` 建流程目录、数 review 轮次，`scripts/deploy.py` 按流水线的 `on.push.paths` 判断要不要部署、查 Gitea 的提交状态等部署完成、核对环境实际跑的版本，在 personal-agent 开的外部会话里把等待交给它的运行时（那边的 `docs/phases/09s-替外部会话等.md`）；`projects.json` 记着每个仓库的测试环境流水线、部署 job 和 dev、PR 预览的地址，**这些只在这里登记**，`deevid-test-account` 的脚本和 personal-agent 的 `scripts/check-test-env.ts` 都从它读。设计见 personal-agent 的 `docs/phases/09k-开发流程.md`。
- `skills/feishu/`：用 `lark-cli` 读写飞书文档、知识库、表格、画板和文件，用 `meegle` 读写飞书项目单子的办法。原来写在 `AGENTS.md` 里，多数会话用不到，2026-12-28 移出来按需读，`AGENTS.md` 只留指路。
- `skills/friction-review/`：从本机的 Claude 会话记录里找反复卡住的地方，每周出一份最多 5 条的改进清单。`scripts/friction.py` 统计慢命令、报错、临时脚本等，和前一周并排；`scripts/weekly.py` 把统计交给一个只读的 Claude 分析，清单存到 `~/Documents/docs/复盘/摩擦清单/`。每周一由 personal-agent 的定时任务 `friction-review` 运行；`dev-flow-stage` 的交接阶段用同一个脚本回答“哪里卡住了”。
- `skills/meegle-create/`：在飞书项目的 deevid 空间建缺陷单、需求单：字段默认值（取自以往的单子）、`field_value` 的字符串格式、先 `--dry-run` 给用户确认再建。个人助理在 personal-agent 的 `agents/assistant/skills/meegle-create/` 有一份照运行时改写的副本，改的时候两边一起改。
- `skills/deevid-test-account/`：用 Deevid 测试账号登录测试环境。每个账号对应 ego 里一个同名 profile，`scripts/account.py` 列清单、打开页面、没登录时自动登录并查套餐和积分，`set-group`、`restore-group` 通过测试环境的管理接口切换和恢复账号的实验分组，`create-experiment` 在测试环境新建实验（已有同名的只打印、不改）；`scripts/e2e.mjs` 是 e2e 共用的浏览器函数（点击、截图、调接口、画布、对话、等生成）。账号清单在本机的 `~/.config/deevid-e2e/accounts.json`，密码在钥匙串（服务名 `deevid-e2e`，账户名是账号 id，管理密钥是 `admin-key`），都不进仓库；换电脑时要重新建 profile、清单和钥匙串条目。
- `claude/skills/spec-review/`：Claude Code 专有的 spec 审查 skill。从“完整和一致”“能不能照着实现”两个视角审一份 spec，复核阻塞项后输出清单；默认单模型，跨模型档加 pi、agy，模型和思考强度用 `lane.sh` 的默认值，单个 lane 最多等 15 分钟。通过 `cross-review` 的 `lane.sh run` 调用 pi、agy。
- `claude/skills/review-recheck/`：Claude Code 专有的复核轮 skill，spec 和代码通用：只判断上一轮阻塞项解决没有，只在这一轮的修改里找新问题，输出这一轮的阻塞数。
- `claude/skills/prd-check/`：开发之前对照现有代码确认产品需求文档的做法，由 personal-agent 的运行时派活时点名使用，只有它开的 Claude Code 会话会读到。流程结果的写法和那边的 `src/core/prd-check.ts` 是一套，设计见那边的 `docs/phases/09u-需求确认.md`；写评论照 `dev-flow-stage` 的 `stages/product-doc.md`。
- `claude/skills/cross-review/`：Claude Code 专有的跨模型代码 review skill。由 Claude Code 编排，并行启动 Claude 子代理和 `pi`、`agy` 非交互进程，按上面两个审查 skill 审查改动，交叉复核后输出需要修复的问题清单。pi、agy 开跑前先测连通，不通的记为缺失，用其余结果继续。依赖 Claude Code 的 Agent 工具，以及同级安装的 `quick-review` 提供的 diff 收集脚本和审查模板。只在显式调用或明确要求跨模型、多模型 review 时触发。
- `pi/APPEND_SYSTEM.md`：Pi 专有的系统提示追加段，通过 `~/.pi/agent/APPEND_SYSTEM.md` 加载，用于补充过程播报等行为约束。
- `pi/extensions/`：Pi 专有扩展，逐个链接到 `~/.pi/agent/extensions/`，当前包含 `exit-alias`、`skill-shortcuts`、`task-timer` 和 `tool-preview-lines`。
- `pi/README.md`：Pi 专有配置说明，列出扩展依赖的内部特性与升级后的验证方法。
- `pi/verify-internals.mjs`：校验上述内部特性是否仍然成立的脚本，升级 pi 后运行。
- `install.sh`：为选定客户端建立全局规则、`skills/` 下所有 skill、Claude Code 专有 skill 以及 Pi 专有配置的软链接。
- `tests/test_install.py`：在隔离目录验证安装、重复运行和冲突保护。
- `tests/test_split_diff.py`：验证 `split-diff.py` 的模块分组、超限下钻、测试跟随源码和批次产物。
- `tests/test_dev_flow.py`：验证 `flow.py` 的轮次判定、`deploy.py` 的路径匹配和等部署（接本地假 Gitea），以及 `lane.sh` 的渲染，和 pi、agy 不通、额度用完、输出格式不对时怎么处理（用假的 pi、agy）。
- `tests/test_friction.py`：用手写的会话记录验证 `friction.py` 的归类、对比、按流程筛选和抹掉密钥，用假的 `claude` 验证 `weekly.py` 存清单和出错时的说明。

`skills/` 下的 skill 在四个客户端共用同一份正文与配套资源，全局规则中的 skill 路径按当前客户端发现的实际位置解析。`claude/skills/` 下的 skill 只链接到 Claude Code，`pi/` 下的内容只服务 Pi；未列出的个人 skill、系统 skill 和客户端插件不由此仓库管理。

## 在其他电脑安装

将仓库 clone 到任意稳定位置，然后执行：

```bash
cd /你的路径/agent-config
bash install.sh
```

**默认同时安装 Codex、Claude Code、Pi 和 Antigravity**。四个客户端的规则入口都直接链接到仓库中的 `AGENTS.md`，每个 skill 分别链接到各客户端的 skill 目录。安装脚本根据仓库实际位置生成绝对软链接，不依赖本机用户名。

| 客户端 | 默认规则入口 | 默认 skill 目录 |
| --- | --- | --- |
| Codex | `${CODEX_HOME:-$HOME/.codex}/AGENTS.md` | `${CODEX_HOME:-$HOME/.codex}/skills/` |
| Claude Code | `~/.claude/CLAUDE.md` | `~/.claude/skills/` |
| Pi | `${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/AGENTS.md` | `${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/skills/` |
| Antigravity | `~/.gemini/config/AGENTS.md` | `~/.gemini/config/skills/` |

`claude/skills/` 下是依赖 Claude Code 独有能力的 skill，安装脚本只在目标包含 Claude Code 时把它们链接到 `~/.claude/skills/`。它们不能与 `skills/` 下的共享 skill 重名，重名时安装脚本在创建任何链接之前报错。

`pi/` 目录只服务 Pi，安装脚本只在目标包含 Pi 时创建以下链接：

| 仓库路径 | Pi 加载位置 | 作用 |
| --- | --- | --- |
| `pi/APPEND_SYSTEM.md` | `<pi-dir>/APPEND_SYSTEM.md` | 启动时追加到系统提示末尾，补充过程播报等行为约束 |
| `pi/extensions/*.ts` | `<pi-dir>/extensions/` | 启动时逐个自动发现的 Pi 扩展 |

Pi 的扩展加载器会跟随软链接，链接后保持原文件名即可被识别。`install.sh` 只处理 `pi/extensions/` 下的 `*.ts` 文件；新增扩展子目录或带 `package.json` 的包时需要手动补充脚本。

只使用其中一个客户端时，可选择安装目标：

```bash
bash install.sh --target codex
bash install.sh --target claude
bash install.sh --target pi
bash install.sh --target antigravity
```

如 Codex 使用 `~/.agents/skills`，可指定其 skill 加载目录；其他客户端的目录不受此参数影响：

```bash
bash install.sh --skills-dir "$HOME/.agents/skills"
```

同一客户端内，每个 skill 只选择一个加载入口，避免重复显示。需要自定义配置目录时可传入 `--codex-dir /绝对路径`、`--claude-dir /绝对路径`、`--pi-dir /绝对路径` 或 `--antigravity-dir /绝对路径`。

在 Claude Code 中可使用 `/code-review-and-quality`、`/code-simplification`、`/deevid-tracking-doc`、`/humanizer-zh`、`/implementation-handoff`、`/quick-review`、`/cross-review`、`/spec-review`、`/review-recheck`、`/dev-flow-stage`、`/feishu`、`/friction-review` 和 `/meegle-create` 调用，也可根据任务自动选用。`agents/openai.yaml` 是 Codex 的界面元数据，Claude Code、Pi 和 Antigravity 共用的是 `SKILL.md` 及其配套资源，无需复制或转换正文。

Pi 的规则入口是 agent 目录下的上下文文件 `AGENTS.md`，对所有工作目录生效；skill 从 agent 目录的 `skills/` 递归发现，无需额外改 `settings.json`。在 Pi 中可用 `/skill:名称` 强制加载，或在任务匹配时自动选用。Pi 也支持共享的 `~/.agents/skills/`，本脚本默认只写入 agent 目录内的 `skills/`，避免与其他工具重复；若希望改用共享目录，可在 `settings.json` 的 `skills` 数组里追加路径。

Antigravity 使用 `~/.gemini/config/` 作为全局配置目录：`~/.gemini/config/AGENTS.md` 在 Antigravity App 与 Antigravity CLI（`agy`）中对所有工作目录生效，独立 `AGENTS.md` 不使用 YAML frontmatter 且单文件上限为 24 KB。`~/.gemini/config/skills/` 下的 skill 在 Antigravity App、Antigravity CLI 与 Antigravity IDE 中共用，均支持按任务自动选用或通过 `/skill名称` 手动触发（Antigravity CLI 新增或变更 skill 后可执行 `/skills reload` 或开启新会话刷新）。Antigravity CLI 还会读取 `~/.gemini/antigravity-cli/skills/` 和 `~/.gemini/skills/`，但 Antigravity App 不读取这两个目录，因此脚本统一链接到 `~/.gemini/config/skills/`。若使用独立 Antigravity IDE 或 IDE 插件，官方文档仅列出 `~/.gemini/AGENTS.md`、`~/.gemini/GEMINI.md` 和 `~/.gemini/config/rules/*.md` 作为 IDE 全局规则入口；如需覆盖 IDE，可额外将 `~/.gemini/AGENTS.md` 链接到本仓库 `AGENTS.md`（Antigravity 会按解析后的真实路径对规则去重）。

安装可重复运行，已经正确连接的目标会跳过。已有普通文件、目录、指向其他位置的链接或失效链接都视为冲突。脚本在创建链接前检查全部目标，遇到冲突会停止；请先检查冲突项，并把它们备份到加载目录之外。运行中的磁盘或权限错误仍可能造成部分安装，排除原因后可以重跑。脚本适用于 macOS 和 Linux 的 Bash 环境，原生 Windows 未验证。

## 日常修改与同步

直接编辑仓库内的 `AGENTS.md` 或 `skills/`；通过全局软链接编辑也会写入同一份文件。检查差异后再提交并推送，在其他电脑拉取更新：

```bash
git status
git diff
git add AGENTS.md claude/ pi/ skills/ README.md install.sh tests/ .gitignore
git commit -m "chore: sync personal agent configuration"
git push
```

新电脑首次安装前需要配置 Git 远端和访问权限。在其他电脑执行 `git pull` 后，已有链接会直接读取新内容；新增 skill 需要再运行 `bash install.sh`，删除或重命名 skill 后需要检查并移除对应的旧链接。仓库移动位置后，已有绝对链接也需要检查并重建。若客户端中内容没有刷新，请重新开启会话或重启客户端。

此仓库只同步列出的规则和 skill；登录凭据、会话、插件缓存与其他客户端设置不在同步范围内。

## 验证安装脚本

测试只操作临时目录，不修改真实客户端配置：

```bash
python3 -B -m unittest discover -s tests
```

Claude Code 支持软链接 skill 文件夹和共享规则文件，参见[官方 skill 文档](https://code.claude.com/docs/en/skills#choose-where-skills-load)与[官方规则文档](https://code.claude.com/docs/en/memory#share-one-file-with-other-coding-tools)。Pi 支持 agent 目录下的 `AGENTS.md` 上下文文件、`skills/` 与 `extensions/` 自动发现、`APPEND_SYSTEM.md` 系统提示追加，以及 `settings.json` 的资源路径配置，参见[配置文档](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/configuration.md)、[skills 文档](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md)与 [extensions 文档](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md)。Antigravity 支持 `~/.gemini/config/` 下的全局 `AGENTS.md` 与 `skills/` 自动发现，参见[自定义发现文档](https://antigravity.google/docs/customization-discovery)、[规则文档](https://antigravity.google/docs/rules)与 [skills 文档](https://antigravity.google/docs/skills)。本机已验证链接与资源可读性；自动加载和手动调用仍需在新客户端会话中确认。

## 升级 Pi 后

Pi 专有扩展用到若干未写入扩展 API 文档的内部特性，清单与影响见 [pi/README.md](pi/README.md)。升级后先重建链接，再跑校验脚本：

```bash
bash install.sh --target pi
node pi/verify-internals.mjs
```

脚本会加载扩展，逐项确认渲染路径、原型 patch 和折叠输出。全部通过后执行 `/reload`，目视确认折叠仍是一行、相邻调用连续、`edit`／`write` 单独成行可点开、`ctrl+o` 能展开。

## 本机首次迁移与恢复

首次迁移时，原来的全局规则和两个 skill 已备份到 `~/.codex/backups/agent-config-20261016-*`，备份不进入 Git 仓库。

接入 Claude Code 时，原 `~/.claude/CLAUDE.md` 链接已另行备份到 `~/.claude/backups/agent-config-*`，新入口直接链接到本仓库，不再经过 Codex 目录。

2026-10-22 迁入 `code-review-and-quality` 和 `code-simplification` 时，两个客户端的原目录分别备份到 `~/.codex/backups/agent-config-20261022-214639/` 和 `~/.claude/backups/agent-config-20261022-214639/`。两边正文一致，共享源完整保留 Claude Code 版本中的来源注释与附带检查清单。

2026-10-28 迁入 Pi 专有的 `APPEND_SYSTEM.md` 与三个扩展时，原文件从 `~/.pi/agent/` 移入仓库的 `pi/`，原位置替换为软链接，没有保留额外备份，仓库中的文件即唯一副本。

恢复时，先核对并保存迁移后在仓库中产生的修改，再逐项确认全局路径确实为指向此仓库的软链接；删除链接本身后，从对应备份目录移回原文件或文件夹。不要递归删除软链接目标。

## Git 与远端

仓库使用 `main` 分支。跨电脑同步前，需要配置可访问的 Git 远端；远端地址和访问凭据由各电脑自行配置。
