---
name: feishu
description: 用 lark-cli 读写飞书（Lark）的文档、知识库、多维表格、电子表格、画板和上传的文件，用 meegle CLI 读写飞书项目（Meegle）的单子。消息里有 larksuite.com、feishu.cn 的链接，或要把文档上传、更新到飞书，或要看、改 Meegle 单子时先读。
---

# 飞书和 Meegle

## 飞书文档

- 读写飞书（Lark）文档使用已以用户身份登录的 `lark-cli`，不要用 WebFetch 或浏览器抓取；命令用法以 `lark-cli <domain> --help` 和 `lark-cli skills read lark-doc` 为准。登录失效时运行 `lark-cli auth login --domain docs,drive,wiki,markdown --no-wait --json`，把验证链接发给用户，用户确认授权后再执行 `--device-code`；device code 只能用一次。
- **在飞书文档里画图一律使用「文本绘图」组件**渲染 Mermaid，不用画板（`<whiteboard type="mermaid">` 会转成原生画板）或普通代码块。`docs +update` 无法创建该组件：正文写完后用 `lark-cli api POST /open-apis/docx/v1/documents/<docId>/blocks/<parentId>/children` 逐张插入 `block_type: 40` 的块，`add_ons.component_type_id` 为 `blk_640017963d808005a21a6445`（Lark 国际版实测；第三方资料中的 `blk_631fefbbae02400430b8f9f4` 会一直加载），`record` 为 `JSON.stringify({ data: Mermaid 源码, theme: "default", view: "chart" })`，`view` 为 `codeChart` 时同时显示代码。该组件支持 `%%{init}%%` 主题和 `classDef`；插入后在浏览器中抽查渲染。
- `docs +fetch` 读到文本绘图时只返回空的 `<readonly-block type="isv">`，需改用 `lark-cli api GET /open-apis/docx/v1/documents/<docId>/blocks` 读取对应块 `add_ons.record` 中的 `data`。wiki 链接对应的 docx id 取 `docs +fetch` 返回的 `document_id`。
- 「上传到我的 Lark 文档」指**我的文档库**（Wiki `my_library`），不是云盘：`docs +create` 不带位置参数会落到云盘根目录，需要传 `--parent-token <节点 token>`，或建好后用 `wiki +move --obj-type docx --obj-token <docId> --target-space-id <space_id> --target-parent-token <节点>` 移入。先用 `wiki +node-list --as user --space-id my_library` 找按主题对应的节点，**埋点文档放「埋点」节点下**。
- **埋点文档上传到飞书时去掉文末的全部附录**（研发接入与依据、开发后核对及差异、口径变更记录等「附录」章节），只上传正文；本地仓库里的文档保留附录不动。
- 读取画板用 `lark-cli whiteboard +export --whiteboard-token <token> --output-type <type>`，按 `source`（仅当画板内只有一个 Mermaid/PlantUML 图）、`raw`（原生节点，文字和连线准确，适合手绘画板）、`svg`、`preview`（图片兜底）的顺序选择；手绘画板以 `raw` 为准，并结合 `preview` 判断布局。
- 多维表格（`/base/<token>?table=…&view=…` 链接）不能用 `docs +fetch`：用 `lark-cli base +record-list --as user --base-token <token> --table-id <table> --view-id <view>` 读记录（带 view 只读该视图筛选后的记录和可见列），`+table-get` 看字段结构，附件列（如截图）用 `+record-download-attachment --record-id <id> --output <目录>` 下载后查看。
- 电子表格（`/sheets/` 或知识库里的表格）用 `lark-cli sheets +workbook-info --as user --url <链接>` 看工作表，`+cells-get --url <链接> --sheet-name <名> --range A1:Z200` 读。上传的文件（`/file/`）用 `lark-cli drive +download --as user --url <链接> --output <临时目录>/<文件名>` 下载；Word、Excel、PPT 等读不了的格式用 `~/.local/bin/markitdown <文件>` 转成 Markdown 再看。

## Meegle（飞书项目）

- 读 Meegle 链接（`project.larksuite.com/...`）使用已以用户身份登录的 `meegle` CLI，不要用 WebFetch 或浏览器抓取；命令用法以 `meegle <domain> --help` 为准。
- 先用 `meegle url decode --url <链接>` 解析出 `simple_name`（即 `--project-key`）、`work_item_type` 和 `work_item_id`，再用 `meegle workitem get --project-key <simple_name> --work-item-id <id> --fields _all --auto-paginate` 读全部字段，用 `meegle comment list` 读评论。
- 附件截图常包含关键信息，用 `meegle attachment +download <file-url> --project-key ... --work-item-id ... --output <路径>` 下载到临时目录后查看，`<file-url>` 取字段里附件的 `url`。
- 登录失效时运行 `meegle auth login --device-code --phase init --host project.larksuite.com`，把返回的 `verification_uri_complete` 发给用户，同时在后台运行 `--phase poll --client-id <client_id> --device-code-value <device_code> --host project.larksuite.com` 等待授权完成。
- **评论、更新字段、流转状态等写操作先向用户确认**。
- 建缺陷单、需求单按 `meegle-create` skill 做。
