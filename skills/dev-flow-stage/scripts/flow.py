#!/usr/bin/env python3
"""开发流程的流程目录和 review 轮次。

用法：
  flow.py init <流程目录> <主题> [--source <需求出处>]
  flow.py round <流程目录> <循环名> <阻塞数>
  flow.py round <流程目录> <循环名> --resolved
  flow.py round <流程目录> <循环名> --reset

循环名是 spec、code:<仓库名> 或 e2e。round 交上这一轮的阻塞数（修之前数的），打印下一步：
  PASS                  阻塞数是 0，进下一步
  NEXT <n>              做第 n 轮，只复核上一轮
  STOP rounds           第 3 轮仍有阻塞，停下问主人
  STOP not-decreasing   第 2 轮的阻塞数不比第 1 轮少，停下问主人
--resolved 记下主人已经裁定、这个循环算通过，打印 PASS；循环已经通过时不能用。
--reset 让这个循环从第 1 轮重新数。

退出码：0 正常；2 用法错误或循环状态不允许这次操作（原因写在 stderr）。
"""

import datetime
import os
import re
import sys
from pathlib import Path

MAX_ROUNDS = 3
ROUNDS_FILE = "rounds.tsv"
ROUNDS_HEADER = "loop\tround\tblocking\tresult\ttime\n"
LOOP_NAME = re.compile(r"^(spec|e2e|code:[A-Za-z0-9._-]+)$")
SUBDIRS = ("discuss", "spec-review", "code-review", "e2e")

FLOW_TEMPLATE = """# 开发流程：{topic}

- 启动：{date}
- 需求来源：{source}
- 档：标准
- spec：—
- 阶段：discuss
- 停在：—

## 仓库

| 仓库 | 角色 | 副本 | 分支 | 编码会话 | 阶段 | 本地提交 | 已部署 |
| --- | --- | --- | --- | --- | --- | --- | --- |

## 记录

- {stamp} 流程目录建好，开始讨论
"""


class FlowError(Exception):
    pass


def now():
    return datetime.datetime.now().astimezone()


def flow_dir_of(raw):
    return Path(os.path.expanduser(raw)).resolve()


def cmd_init(args):
    source = "—"
    rest = list(args)
    if "--source" in rest:
        index = rest.index("--source")
        if index + 1 >= len(rest):
            raise FlowError("--source 后面要跟需求出处")
        source = rest[index + 1]
        del rest[index : index + 2]
    if len(rest) != 2:
        raise FlowError("用法：flow.py init <流程目录> <主题> [--source <需求出处>]")
    flow_dir, topic = flow_dir_of(rest[0]), rest[1].strip()
    if not topic:
        raise FlowError("主题不能为空")
    if (flow_dir / "flow.md").exists():
        raise FlowError(f"{flow_dir}/flow.md 已经存在，不覆盖。接着用这个流程目录，或者换一个名字")
    flow_dir.mkdir(parents=True, exist_ok=True)
    for name in SUBDIRS:
        (flow_dir / name).mkdir(exist_ok=True)
    moment = now()
    text = FLOW_TEMPLATE.format(
        topic=topic,
        date=moment.strftime("%Y-%m-%d"),
        source=source,
        stamp=moment.strftime("%m-%d %H:%M"),
    )
    (flow_dir / "flow.md").write_text(text, encoding="utf-8")
    (flow_dir / ROUNDS_FILE).write_text(ROUNDS_HEADER, encoding="utf-8")
    print(f"INIT {flow_dir}")


def read_rows(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if line.strip():
            rows.append(line.split("\t"))
    return rows


def loop_state(rows, loop):
    """这个循环从最近一次 reset 之后的计数行，以及最后一行的结果。"""
    counted, last_result = [], None
    for row in rows:
        if len(row) < 4 or row[0] != loop:
            continue
        result = row[3]
        if result == "reset":
            counted, last_result = [], None
            continue
        last_result = result
        if result != "resolved":
            counted.append(int(row[2]))
    return counted, last_result


def is_stopped(last):
    return last is not None and last.startswith("STOP")


def is_passed(last):
    return last in ("PASS", "resolved")


def decide(counted, blocking):
    """counted 是之前各轮的阻塞数，blocking 是这一轮的。返回打印的结果。"""
    current = len(counted) + 1
    if blocking == 0:
        return "PASS"
    if current >= MAX_ROUNDS:
        return "STOP rounds"
    if current == 2 and blocking >= counted[0]:
        return "STOP not-decreasing"
    return f"NEXT {current + 1}"


def append_row(path, row):
    if not path.exists():
        path.write_text(ROUNDS_HEADER, encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\t".join(row) + "\n")


def cmd_round(args):
    if len(args) != 3:
        raise FlowError("用法：flow.py round <流程目录> <循环名> <阻塞数|--resolved|--reset>")
    flow_dir, loop, value = flow_dir_of(args[0]), args[1], args[2]
    if not (flow_dir / "flow.md").exists():
        raise FlowError(f"{flow_dir} 里没有 flow.md，先用 flow.py init 建流程目录")
    if not LOOP_NAME.match(loop):
        raise FlowError(f"循环名 {loop!r} 不对，只能是 spec、e2e 或 code:<仓库名>")
    path = flow_dir / ROUNDS_FILE
    counted, last = loop_state(read_rows(path), loop)
    stamp = now().strftime("%Y-%m-%d %H:%M")

    if value == "--reset":
        append_row(path, [loop, "-", "-", "reset", stamp])
        print("RESET")
        return
    if value == "--resolved":
        if is_passed(last):
            raise FlowError(f"循环 {loop} 已经通过（{last}），不需要主人裁定")
        append_row(path, [loop, "-", "-", "resolved", stamp])
        print("PASS")
        return
    if not re.fullmatch(r"\d+", value):
        raise FlowError(f"阻塞数要是非负整数，收到 {value!r}")
    if is_passed(last) or is_stopped(last):
        raise FlowError(
            f"循环 {loop} 已经结束（{last}）。主人裁定后用 --resolved；打回重做先用 --reset 再从第 1 轮数"
        )
    blocking = int(value)
    result = decide(counted, blocking)
    append_row(path, [loop, str(len(counted) + 1), str(blocking), result, stamp])
    print(result)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if len(argv) >= 2 else 2
    commands = {"init": cmd_init, "round": cmd_round}
    command = commands.get(argv[1])
    if command is None:
        print(f"未知子命令：{argv[1]}\n\n{__doc__.strip()}", file=sys.stderr)
        return 2
    try:
        command(argv[2:])
    except FlowError as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
