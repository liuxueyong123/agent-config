---
name: meegle-create
description: 在飞书项目（Meegle）里建缺陷单或需求单。用户说“提个缺陷”“建个需求”“建个单子”时读。
---

# 在 Meegle 建单

空间默认 deevid（`--project-key snwp1k`）。缺陷的类型 key 是 `issue`，需求是 `story`。用户没说建哪种时，报错、功能不对、体验问题建缺陷，新功能建需求，拿不准就问。

## 1. 整理内容

- **标题**：一句话。缺陷写现象，需求写要做的事。按用户原话的意思写，不加前缀。
- **描述**（`description`）：缺陷写现象、复现步骤、期望结果，需求写要做什么；最后附上出处链接（聊天、PR、文档）。用户没给的内容不编。
- **报告人**：谁提出的问题填谁，比如在群里反馈问题的同事、提 bug 的测试；用户自己发现的填用户。用 `meegle user search` 按名字或邮箱查 user_key，同名的有好几个时问用户。
- **用户本人**的 user_key 用 `meegle user me` 查。

## 2. 字段默认值

默认值取自用户以往建的单子，用户另有说法时照用户说的填。

缺陷：

| 字段 | field_key | 默认 |
| --- | --- | --- |
| 模板 | `template` | 优化 `1506952` |
| 业务线 | `business` | 专业级功能 `6a59e2e7622cf22786ac377f` |
| 优先级 | `priority` | P1 `1` |
| 缺陷类型 | `field_e12ecb` | 报错、功能出错填 Bug `em3tbnbhe`；体验、改进类填优化 `k6x5ry6kq` |
| 报告人（就是“报告人”角色） | `issue_reporter` | 见上一步 |
| 经办人 | `role_owners` 里的 `operator` | 用户本人 |

需求：

| 字段 | field_key | 默认 |
| --- | --- | --- |
| 需求类型（模板） | `template` | Web 标准需求开发 `1520621` |
| 业务线 | `business` | 专业级功能 `6a59e2e7622cf22786ac377f` |

其他选项的 ID 用 `meegle workitem meta-fields --project-key snwp1k --work-item-type <类型>` 查，按选项名精确匹配；匹配不到就列出所有选项让用户选。建单前再跑一次 `meegle workitem meta-create-fields`，核对必填字段：上面没列到的必填项问用户，不要自己挑一个填上。

## 3. 字段值的格式

`--fields` 传一个 JSON 数组，每项是 `{"field_key":"…","field_value":"…"}`。**`field_value` 一律是字符串**：数组和对象先 JSON 序列化，再作为字符串放进去，否则会报 `need STRING type, but got: LIST`。

- 文本、单选、业务线、模板：直接传文本或 option_id，如 `"1506952"`。
- 多个人员（`issue_reporter`）：`"[\"<user_key>\"]"`。
- 角色（`role_owners`，只能在创建时写）：`"[{\"role\":\"operator\",\"owners\":[\"<user_key>\"]}]"`。
- 描述：直接传 Markdown 字符串。

## 4. 确认后再建

1. 先加 `--dry-run` 跑一遍，把类型、标题、各字段的中文取值和描述发给用户。**用户确认之前不建。**
2. 用户确认后去掉 `--dry-run` 再执行。报错时按报错信息改（缺必填字段、格式不对、选项不存在）；改不好就把报错原文给用户。
3. 缺陷要附截图时，用 `meegle attachment +upload <文件> --resource-type 15 --project-key snwp1k --work-item-id <id> --field-key multi_attachment` 上传，再用 `meegle workitem update` 把文件写进 `multi_attachment` 字段：值是文件对象数组 `[{"name":…,"type":<mime_type>,"size":"<字节数>","fileToken":<file_token>}]` 序列化后的字符串，已有附件时要先读出来再追加。写完用 `workitem get` 读回来，核对文件名和数量。需求单没有附件字段，有截图时告诉用户手动贴上去。
4. 建好后回复 create 返回的 `url`，附上关键字段。
