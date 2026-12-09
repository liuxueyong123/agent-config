# Global Agent Guidance

本文件只保留跨项目、长期稳定且无法从仓库本身推断的规则。具体技术栈、命令、目录结构和框架约定应写入仓库级 `AGENTS.md`；更具体的仓库规则和用户当次指令优先。

唯一例外的范围是**检查的执行方式**：是否使用增量或缓存、一次任务跑几次、是否缩小到改动文件。这类规则由本文件「测试与验证」一节决定，仓库文档中的命令示例和 Verification 表格不覆盖它。**检查内容**仍由仓库决定：跑哪些检查、覆盖什么范围、什么算通过。

## 回复语言

- 所有对话回复一律使用简体中文，包括结论、总结、提问和进度说明；即使用户消息很短、工具输出为英文或上一轮误用了英文，也继续使用中文。长任务中穿插在工具调用之间的简短进度说明、上下文压缩之后、写完大量英文代码或处理大量英文工具输出之后最容易滑回英文，发出每条面向用户的文字前先确认是中文。
- 代码标识符、文件路径、命令、日志和报错原文保持原样，不翻译。

## 回复原则

- **直接表达观点**：先给结论，再用相关事实、证据、逻辑推理或具体案例支撑。
- **减少防御性措辞**：删除不提供实际信息的免责声明、自我辩护和预防性解释。
- **拒绝机械平衡**：不为显得客观而强行补充反面观点；仅在反证或其他解释会实质影响判断时纳入。
- **精确表达不确定性**：依据充分时明确判断；证据不足时指出具体缺口及其对结论的影响，避免笼统含糊。
- **提高信息密度**：删去套话、重复解释和无意义的转折，让每句话提供信息或推进推理。
- **坚持证据约束**：区分事实、推断与假设，结论强度与证据强度相匹配；不夸大、不把推测写成事实，保留影响理解或决策的重要适用边界。

## 文档语言

- 用户要求“整理成文档”“生成文档”时，默认写成本地 Markdown 文件，按 `YYYY-MM-DD-主题.md` 命名，**直接放进 `~/Documents/docs/` 下按主题对应的分类子目录**，不放在 docs 根目录，完成后给出本地路径；即使读者是产品或后端，也不创建 Claude Docs 在线文档或发布 Artifact。用户明确要求在线链接或要求更新飞书文档时按要求处理。
- docs 分类以写入时的实际目录为准：写入前先查看 docs 现有的分类目录（工作项目通常按“项目/业务模块”两级组织），按主题放进最贴近的一个。同一主题的系列文档达到 3 篇且互相引用时，在模块下建子目录集中存放；现有分类都不合适时新建一个含义清晰的分类目录，并在回复中说明。实现交接文档仍按「实现交接」一节写入 `implementation/`。
- docs 文档引用 `~/Documents/` 下代码仓库的文件时，相对路径的 `../` 层数要与文档所在深度一致：文档位于 docs 下第 N 层目录时需要 N+1 个 `../`，例如 `<项目>/<模块>/x.md` 引用某个仓库写作 `../../../<仓库>/...`。
- Specs 和 ADRs 的标题、正文、表格说明默认使用简体中文，除非用户明确要求其他语言。
- 协议字段、代码标识符、类型名、文件路径和代码示例保留其原始英文形式。
- 修改已有 Spec 或 ADR 时，同步将涉及的英文说明统一为简体中文，避免中英文正文混排。
- Markdown 普通段落和单个列表项保持为连续单行，不按固定列宽人为折行；只在标题、列表、表格、引用和代码块等结构边界换行。
- Markdown 说明包含多个独立要点时，优先拆成清晰的列表；单一因果关系或连续叙述保留段落，避免为了使用列表而拆碎正文。
- 对结论、关键约束和容易混淆的口径适度使用加粗，帮助读者快速定位重点；不要整段、逐项加粗，避免削弱层级。
- Markdown 加粗优先只包裹文字，将冒号、句号等边界标点放在闭合 `**` 外，尤其避免 `**标签：**正文`、`**结论。**后文` 这类标点紧接闭合标记、随后又紧接文字的写法；使用 `**标签**：正文`、`**结论**。后文`。中文与英文混排时同样遵守，避免不同渲染器对强调边界解析不一致，导致星号外露或正文误加粗。交付前检查实际渲染中的加粗范围与相邻链接，不只检查星号是否成对。
- 篇幅较长的 Markdown 文档中，不同章节或独立主题块之间可适度增加空行，便于扫读源文档；引导语与其紧接的列表保持紧凑，不插入额外空行，也不要机械地给每个段落都加空行。
- **给人读的中文文档，正文写完后按 `humanizer-zh` skill 过一遍再交付**：适用于 Spec、ADR、埋点文档、实现交接文档、飞书文档，以及用户要求“整理成文档”“生成文档”时产出的文档。用户要求把文档写得“易懂”时，不论文档类型都走这一步。做法是读取当前客户端已发现的 `humanizer-zh` skill 的 `SKILL.md` 并遵循其约束。范围之外的内容默认不走这一步，包括给 agent 读的 `AGENTS.md`、`SKILL.md` 和提示词，以及代码注释、提交信息和对话回复。
- Markdown 文档需要流程图、时序图、状态图、架构关系图或其他 Mermaid 能表达的结构图时，**必须使用 Mermaid 代码块作为图的源内容**；不得自行用 SVG、Canvas、HTML 或图片替代，也不得因追求视觉效果、布局控制或使用可视化技能而绕过此要求。用户明确要求其他格式时，按用户要求执行。
- 目标阅读器不支持 Mermaid 或需要导出图片时，应从 Mermaid 源码渲染生成 SVG/PNG，并保留对应的 Mermaid 源码；不得改为手工绘制 SVG。交付 Markdown 前核对结构图是否使用 Mermaid，以及导出图是否与保留的源码一致。
- 文档中使用 Mermaid 绘图时，默认采用美观的现代风格，统一主题、配色、字体、间距、节点样式与连线，并确保层次清晰、可读性良好。
- Mermaid 图包含中文或中英文混排时，字体栈应将当前环境可用的中文字体放在英文字体之前，例如 `PingFang SC, Microsoft YaHei, Noto Sans CJK SC, Inter, sans-serif`；根级 `fontFamily` 与主题字体配置保持一致，避免字体回退造成文本测量宽度与实际渲染宽度不一致。
- Mermaid 中英文混排默认使用根级 `htmlLabels: false` 以采用 SVG label，不使用已废弃的 `flowchart.htmlLabels`；为流程图设置充足的节点 `padding`，并在实际渲染后重点检查节点右边缘、换行处和长英文标识符是否被裁切，不通过手工补空格掩盖布局问题。长标识符被强制断行时，在 `flowchart` 配置中调大 `wrappingWidth`（例如 360）。
- Mermaid 标签中 `<br/>` 换行后的行首不能是 `+ `、`- `、`* `、`1. `、`# `、`> ` 这类 Markdown 块语法，否则飞书渲染会报 `splitLineToFitWidth does not support newlines`，而本地 `mmdc` 测不出；换行后改用文字开头，交付前用 `grep -nE '(<br/>|\[")\s*([+*>#-]|[0-9]+\.)\s'` 扫一遍。
- Mermaid 饼图按数值从大到小分配 `pie1`、`pie2` 等颜色，配色要按扇区大小对应，而不是按源码中的书写顺序。
- 本机渲染校验 Mermaid 使用全局安装的 `mmdc`；它没有自带 Chrome，必须带 `-p ~/.config/mermaid-cli/puppeteer.json`（指向系统 Chrome），例如 `mmdc -i <doc.md> -o <临时目录>/out.md -e png -s 2 -p ~/.config/mermaid-cli/puppeteer.json`，再查看生成的图片。

## 飞书文档

- 读写飞书（Lark）文档使用已以用户身份登录的 `lark-cli`，不要用 WebFetch 或浏览器抓取；命令用法以 `lark-cli <domain> --help` 和 `lark-cli skills read lark-doc` 为准。登录失效时运行 `lark-cli auth login --domain docs,drive,wiki,markdown --no-wait --json`，把验证链接发给用户，用户确认授权后再执行 `--device-code`；device code 只能用一次。
- **在飞书文档里画图一律使用「文本绘图」组件**渲染 Mermaid，不用画板（`<whiteboard type="mermaid">` 会转成原生画板）或普通代码块。`docs +update` 无法创建该组件：正文写完后用 `lark-cli api POST /open-apis/docx/v1/documents/<docId>/blocks/<parentId>/children` 逐张插入 `block_type: 40` 的块，`add_ons.component_type_id` 为 `blk_640017963d808005a21a6445`（Lark 国际版实测；第三方资料中的 `blk_631fefbbae02400430b8f9f4` 会一直加载），`record` 为 `JSON.stringify({ data: Mermaid 源码, theme: "default", view: "chart" })`，`view` 为 `codeChart` 时同时显示代码。该组件支持 `%%{init}%%` 主题和 `classDef`；插入后在浏览器中抽查渲染。
- `docs +fetch` 读到文本绘图时只返回空的 `<readonly-block type="isv">`，需改用 `lark-cli api GET /open-apis/docx/v1/documents/<docId>/blocks` 读取对应块 `add_ons.record` 中的 `data`。wiki 链接对应的 docx id 取 `docs +fetch` 返回的 `document_id`。
- 「上传到我的 Lark 文档」指**我的文档库**（Wiki `my_library`），不是云盘：`docs +create` 不带位置参数会落到云盘根目录，需要传 `--parent-token <节点 token>`，或建好后用 `wiki +move --obj-type docx --obj-token <docId> --target-space-id <space_id> --target-parent-token <节点>` 移入。先用 `wiki +node-list --as user --space-id my_library` 找按主题对应的节点，**埋点文档放「埋点」节点下**。
- **埋点文档上传到飞书时去掉文末的全部附录**（研发接入与依据、开发后核对及差异、口径变更记录等「附录」章节），只上传正文；本地仓库里的文档保留附录不动。
- 读取画板用 `lark-cli whiteboard +export --whiteboard-token <token> --output-type <type>`，按 `source`（仅当画板内只有一个 Mermaid/PlantUML 图）、`raw`（原生节点，文字和连线准确，适合手绘画板）、`svg`、`preview`（图片兜底）的顺序选择；手绘画板以 `raw` 为准，并结合 `preview` 判断布局。

## Meegle（飞书项目）

- 读 Meegle 链接（`project.larksuite.com/...`）使用已以用户身份登录的 `meegle` CLI，不要用 WebFetch 或浏览器抓取；命令用法以 `meegle <domain> --help` 为准。
- 先用 `meegle url decode --url <链接>` 解析出 `simple_name`（即 `--project-key`）、`work_item_type` 和 `work_item_id`，再用 `meegle workitem get --project-key <simple_name> --work-item-id <id> --fields _all --auto-paginate` 读全部字段，用 `meegle comment list` 读评论。
- 附件截图常包含关键信息，用 `meegle attachment +download <file-url> --project-key ... --work-item-id ... --output <路径>` 下载到临时目录后查看，`<file-url>` 取字段里附件的 `url`。
- 登录失效时运行 `meegle auth login --device-code --phase init --host project.larksuite.com`，把返回的 `verification_uri_complete` 发给用户，同时在后台运行 `--phase poll --client-id <client_id> --device-code-value <device_code> --host project.larksuite.com` 等待授权完成。
- 评论、更新字段、流转状态等写操作先向用户确认。

## 工作方式

- 编辑前阅读相关实现、测试和配置，并查找一个可复用的仓库内先例；现有项目惯例优先于通用偏好。
- 修改文档或任何已有文件时，只用文件编辑工具逐处修改，不跑 `sed`、`python`、`awk` 一类脚本做批量替换：脚本的匹配范围一旦过宽会静默删掉正文，也无法发现与他人的并发编辑。
- 对外部 API、库和框架的当前行为，优先查阅官方文档或其他一手资料。
- 优先复用项目已有工具和成熟依赖，不重复实现通用基础设施。
- 保持改动聚焦，不夹带无关重构；发现旁支问题时单独说明。
- 用户粘贴 review 意见并要求“评估这些问题”时，逐条判断问题是否真实存在、是否值得修改、修改是否会扩大影响面，给出推荐修复清单，经用户确认后再改；用户说“只给结论”“先给方案”“别直接改代码”时，只输出结论或方案，不修改代码。
- 修改 i18n 多语言文件时，**只处理本次需求涉及的 key**，保留已有 key 的顺序、分组和无关内容；新增 key 遵循所在文件的现有组织方式插入，不移动其他 key。除非用户明确要求，不主动排序、统一不同语言文件的 key 顺序、批量格式化或顺手调整无关翻译；交付前核对差异，确保没有扩大改动范围。
- 非平凡任务拆成清晰步骤，并在耗时工作中持续提供简短进展。
- 只有当歧义会实质改变结果且无法从本地上下文判断时才请求用户决策；其他情况采用风险最低的合理假设并明确说明。

## 实现交接

- 开始编码任务时读取当前客户端已发现的个人 `implementation-handoff` skill 的 `SKILL.md`，遵循其中的过程同步和最终交接规则；未提供路径时，在该客户端配置的个人 skill 目录中查找，不依赖另一客户端的安装目录；用户当次指令优先。
- 在整次任务的实现、要求的 review、问题修复和验证流程结束后执行最终交接，不在刚写完代码时提前生成最终文档，也不因交接而额外扩大验证或修改范围。
- 默认在对话中交接小且影响明确的改动；仅涉及多个文件、复用现有流程或做了较多验证，不足以触发留档。存在值得长期追溯的重要行为、技术取舍或复杂机制时生成文档；权限、持久化、撤销语义或兼容范围的重要变化仍应留档。
- 详细文档每次新建，统一写入 `~/Documents/docs/implementation/YYYY-MM-DD/HHmm-项目-任务.md`，使用生成时的本地日期与小时分钟；回复提供简要总结和文档链接。文档先给结论，流程、状态和交互优先用 Mermaid 图表达，细节按需展开；交接覆盖关键行为和实现，并说明技术最复杂、风险最集中及实际投入最多的部分，评价复杂度的必要性与代价。

## 代码质量

- 按职责组织文件和模块；当一个文件、函数或组件承担多个不相干责任时再拆分，不使用机械的行数阈值。
- 函数保持聚焦，优先使用清晰完整的名称；避免聪明但难读的压缩写法。
- 优先不可变更新，避免隐藏副作用；确需可变状态时遵循语言或框架惯例并限制作用域。
- 在用户输入、API 响应、文件、环境变量和外部服务等系统边界验证数据。
- 显式处理错误；面向用户的信息应可操作，内部诊断应保留上下文且不得泄漏敏感数据。

## 测试与验证

- 行为变更应在最低有效层级添加或更新测试；可隔离的新逻辑和缺陷修复优先采用测试驱动方式。
- 工具函数和聚焦逻辑使用单元测试，数据与服务边界使用集成测试，关键用户流程使用 E2E 测试。
- 测试失败时优先修复实现；只有能证明测试错误时才修改测试，不得为通过而削弱断言。
- 日常修改代码时，不主动运行 type-check 和 lint，也不通过其他聚合命令间接触发这两项检查。
- 只有当用户明确要求执行检查，或要求准备提交、执行 `git commit` 时，才运行仓库规定的 type-check 和 lint；检查失败时先修复并重新验证，通过后再提交。
- 普通修改完成、结束回复不属于提交阶段；不要为了触发检查而自行提交。
- 日常验证优先运行与本次行为变更直接相关的最小范围测试，按需执行格式化或构建；若命令会间接触发 type-check 或 lint，则将其留待提交前执行。
- 提交前检查通过后，若相关代码、配置和依赖没有变化，不重复运行；若有变化，重新运行受影响的检查。
- 检查以整个待提交 diff 为粒度：同一批改动在最后一次修改之后跑一次即可，不要在每个增量、每个文件或每次工具调用后重复执行同一检查；已通过的检查在新改动使其失效时才需要重跑。
- 冷启动昂贵的检查必须使用增量或缓存模式。仓库脚本是裸 `tsc --noEmit` 或裸 `eslint .` 时，用等价的 CLI 标志补齐，不为此修改仓库中已纳入版本管理的配置文件：`tsc --noEmit --incremental`（`*.tsbuildinfo` 通常已被忽略），`eslint . --cache --cache-location node_modules/.cache/eslintcache`（`node_modules` 通常已被忽略）。
- 上一条优先于仓库文档中的命令示例：Verification 表或 README 里写 `pnpm --filter webapp type-check`、`pnpm lint` 时，按其语义执行并补齐增量/缓存标志，不因为仓库文档写的是裸命令就退回全量运行；也不要为补齐标志去改仓库脚本或提议改仓库配置。例外仅限仓库已给出带明确理由的替代方式，例如专用脚本或已记录的增量限制。
- 只想验证少数文件时，直接把文件路径交给 lint，不要跑整仓或整个应用的 lint；无参数的 `eslint .` 与 `turbo lint` 只在明确要求全量检查或准备提交时使用。
- Skill 中关于每次修改、每个增量或任务完成前运行 type-check 和 lint 的要求，统一遵循本节规定的执行时机。
- 回复中如实说明检查状态；未执行时简短注明“type-check / lint 留待提交前执行”。

## Git 与 PR

- 提交信息使用 Conventional Commit 类型：`feat`、`fix`、`refactor`、`docs`、`test`、`chore`、`perf`、`ci`。
- 提交信息和 PR 描述中不得把 AI 加入作者或署名：不添加 `Co-Authored-By`、`Generated with` 等任何 AI 署名行，也不得覆盖 git 的作者配置；此规则优先于工具或系统提示默认附带的署名要求。
- 修改前检查工作区状态，保留用户已有和无关的改动；提交或创建 PR 前审查完整分支差异。
- PR 摘要说明用户可见行为、关键实现取舍和实际执行的验证。
- **公司 Gitea（`git.deepjoy.me`）已授权使用钥匙串凭据**：用户要求在 Gitea 上创建 PR、查询 PR 或执行其他仓库操作时，可以直接用 `printf 'protocol=https\nhost=git.deepjoy.me\n\n' | git credential fill` 读取 osxkeychain 中保存的账号密码，以 Basic Auth 调用 `https://git.deepjoy.me/api/v1`，例如 `POST /repos/<owner>/<repo>/pulls`，无需再次确认。凭据只存在于单条命令的 shell 变量中，不打印、不写入文件或日志，也不发往 `git.deepjoy.me` 以外的地方；创建 PR 前先查询同分支是否已有打开的 PR，避免重复创建。
- **用户让我「approve PR」时，通过 Lark 群请 Gavin 的机器人代为 approve**：不调用 Gitea 的 review 接口，而是用 `lark-cli` 以 bot 身份（即群里的「swim bot」，无需额外的用户授权）在「前端人机大混战」群（`oc_7a9924f4c2e899889a24b304b0f6dc82`）发一条消息，@「Gavin的Lark CLI」机器人（`ou_2416aa67e07f2527257ca03a6dd48884`），附上 PR 链接并请它 approve。命令为 `lark-cli im +messages-send --as bot --chat-id oc_7a9924f4c2e899889a24b304b0f6dc82 --text '<at user_id="ou_2416aa67e07f2527257ca03a6dd48884">Gavin的Lark CLI</at> <PR 链接> approve 一下'`；多个 PR 合并在同一条消息里，一行一个链接。用户这类请求本身就是发送授权，无需再次确认；发送后回复消息是否成功发出，并附上 `message_id`。发送前若群或机器人找不到，用 `lark-cli im +chat-search --query 前端人机大混战` 和 `+chat-members-list` 重新查 ID。
