#!/usr/bin/env python3
"""从本机的 Claude Code 会话记录里找干活时卡住的地方。只读，标准库。

用法：
  friction.py report [--days 7] [--until 2026-12-28] [--flow <流程目录名>] [--top 15]
      统计一段时间里的慢命令、报错、没标成出错的报错、临时脚本、反复读的文件，和前一段同样长的时间并排。
      --flow 只看给这个开发流程干过活的会话和它们的子 agent（派活消息里写着“流程目录：…”），
      这时从流程启动前一天算起（看目录名里的日期），不和前一段比。
  friction.py show <文字> [--days 7] [--until …] [--flow …] [--errors] [--limit 5]
      列出命令或输出里含这段文字的具体几次：时间、哪个会话、用时、命令的开头、输出里那段文字的附近。
      --errors 只看出错的。
  friction.py notes [--days 7] [--until …]
      列出这段时间里各个开发流程交接时写的 friction.md，和各事项 followups.md 里还没了结的“沉淀”（不看时间）。

环境变量（测试用）：FRICTION_PROJECTS（会话记录的目录）、FRICTION_FLOWS（事项目录的上级，几个用冒号隔开）。

口径：耗时是命令从发出到返回，含等审批和并行，只能看量级；放到后台跑的不算慢命令。
“会话”是一份记录文件，子 agent 单独算一份。输出里的密钥、令牌会抹掉。
"""

import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PROJECTS = Path(os.environ.get("FRICTION_PROJECTS") or "~/.claude/projects").expanduser()
# 新的在 items/ 下，还没搬过去的老流程在 dev-flow/ 下（personal-agent 第 9t 阶段）。
FLOWS = [
    Path(folder).expanduser()
    for folder in (os.environ.get("FRICTION_FLOWS") or "~/Documents/docs/items:~/Documents/docs/dev-flow").split(":")
]
SLOW_SECONDS = 30
OUTPUT_CHARS = 700

SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), "<私钥>"),
    (re.compile(r"\b(?:[sp]k[-_]|gh[opsu]_|github_pat_|glpat-|xox[abp]-|tvly-|AKIA|AIza)[-_A-Za-z0-9]{12,}"), "<密钥>"),
    (re.compile(r"\beyJ[\w-]{10,}(?:\.[\w-]+)*"), "<令牌>"),
    # 这几个请求头后面整段都抹掉，到引号或者行尾为止。
    (re.compile(r"(?i)\b((?:authorization|cookie)\\?[\"']?\s*:\s*\\?[\"']?)[^\n\"'\\]+"), r"\1<已抹掉>"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.+/=-]{8,}"), r"\1 <令牌>"),
    (re.compile(r"(://[^/\s:@]*:)[^@\s/]+@"), r"\1<密码>@"),
    (re.compile(r"((?:^|\s)(?:-u|--user)[\s=]*[\"']?[^\s:\"']+:)[^\s\"']+", re.MULTILINE), r"\1<密码>"),
    (re.compile(r"(?i)(--(?:password|passwd|token|secret|api-?key|[a-z]+-token)\s+)(?:\"[^\"\n]+\"|'[^'\n]+'|[^\s\"'-]\S{5,})"),
     r"\1<已抹掉>"),
    # 名字=值、"名字": "值"：带引号的抹到引号为止（里面可以有空格），不带的抹到空白或分隔符。
    (
        re.compile(
            r"(?i)((?:password|passwd|secret|token|api[_-]?key|cookie|_pwd)\\?[\"']?\s*[=:]\s*)"
            r"(?:\\?\"[^\"\n]{6,}\"|\\?'[^'\n]{6,}'|\\?[\"']?[^\s\"'&,;]{6,})"
        ),
        r"\1<已抹掉>",
    ),
]

# 正常结束的命令里出现 shell 自己的报错，说明其中一段没有执行，而退出码被后面的命令盖住了。
# 只认 shell 开头的行：输出里可能是别的文件的内容，正好写着同样的话。
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?(?:\n[ \t]*\2(?=\s|$)|\Z)", re.DOTALL)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", re.DOTALL)
HIDDEN = re.compile(
    r"^(?:zsh|bash|sh|\(eval\)):(?: line)? ?\d*:.{0,200}?"
    r"(?:not found|no matches found|parse error|bad substitution|syntax error|No such file).*$",
    re.MULTILINE,
)
# 几段连在一起的命令，耗时不会在这些上面。
CHEAP = set(
    "cat ls grep rg sed awk head tail wc cp mv rm ln find sort uniq tr cut date sleep pwd test [ [[ jq diff tee xargs "
    "touch chmod stat which basename dirname true false read wait kill ps".split()
)
CHEAP_GIT = {"diff", "status", "log", "show", "merge-base", "rev-parse", "branch", "add", "blame", "ls-files", "grep"}
TELLING = re.compile(
    r"(?i)error|not found|no such|failed|failure|denied|cannot|can't|refused|timed? ?out|unexpected|invalid|错误|失败|超时"
)


def redact(text):
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def parse_time(raw):
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def area_of(path):
    name = path.relative_to(PROJECTS).parts[0]
    match = re.search(r"-(deevid-frontend-v2|apollo-backend|personal-agent|agent-config|admin-monorepo)(?:-\d+)?$", name)
    return match.group(1) if match else "其他"


def join_quoted(command):
    """引号里的空白和 |、;、& 换成下划线，后面按它们切段、切词时不会切进引号里。"""
    return QUOTED.sub(lambda match: re.sub(r"[\s|;&]", "_", match.group()), command)


def program_of(command):
    """命令归成一类：几段里第一段可能费时的程序，加它的第一个参数；全是便宜命令时取第一段。"""
    first = None
    for part in re.split(r"&&|\|\||[;|\n]", join_quoted(HEREDOC.sub(r"\3\n", command))):
        words = part.strip().lstrip("({").split()
        while words and (
            re.match(r"^[A-Za-z_]\w*=", words[0]) or words[0] in ("do", "then", "else", "time", "sudo", "command")
        ):
            words = words[1:]
        if words and words[0].endswith("timeout"):
            # 只去掉它自己的选项和时长，后面那条命令的选项留着。
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[2 if words[0] in ("-k", "-s", "--kill-after", "--signal") else 1:]
            words = words[1:]
        if not words or words[0].startswith("#") or words[0] in (
            "cd", "export", "set", "echo", "printf", "for", "while", "until", "if", "done", "fi", "source", ".", "mkdir",
            "break", "continue", "exit", "return", "local", "wait",
        ):
            continue
        program = words[0].strip("\"'").rsplit("/", 1)[-1]
        if not re.match(r"^[\w.\[+-]+$", program):
            continue
        rest = []
        skip = False
        for word in words[1:]:
            if skip:
                skip = False
            elif word in ("-C", "--dir", "--filter", "-F", "--cwd"):
                skip = True
            elif re.match(r"^[\w@./~:\"'$-]", word) and not word.startswith("-"):
                rest.append(word.strip("\"'").rsplit("/", 1)[-1])
        if program in ("pnpm", "npm", "npx", "yarn") and rest[:1] in (["exec"], ["run"], ["dlx"]):
            rest = rest[1:]
        label = " ".join([program, *rest[:1]])[:60].strip()
        if program not in CHEAP and not (program == "git" and rest[:1] and rest[0] in CHEAP_GIT):
            return label
        first = first or label
    return first or "（只有 shell 语句）"


def error_key(text):
    """报错归成一类：挑最说明问题的一行，抹掉路径、数字和引号里的内容。"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [line for line in lines if not re.match(r"^(?:Exit code )?\d+$", line)] or ["（没有说明）"]
    line = next((item for item in lines if TELLING.search(item)), lines[0])
    line = re.sub(r"(no matches found: ).*", r"\1<通配符>", line)
    line = re.sub(r"(?:~|\.{0,2})/[^\s:'\")]+", "<路径>", line)
    line = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "<…>", line)
    line = re.sub(r"\b[0-9a-f]{7,}\b|\d+", "N", line)
    return line[:110]


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(item.get("text") or "" for item in content if isinstance(item, dict))
    return ""


def works_for(path, flow):
    """这份主会话记录是不是给这个流程干活的：有一条派活消息写着它的流程目录。工具的输出不算。"""
    needles = (flow.encode(), json.dumps(flow)[1:-1].encode())
    # 压缩后的摘要、转述里也可能提到，所以只认派活消息的那种写法：“讨论”那条两句之间隔一个空行，其余在同一行。
    dispatched = re.compile(r"dev-flow-stage skill[^\n]*(?:\n\s*)?流程目录：[^\n]*/" + re.escape(flow) + r"(?=[/。\s]|$)")
    try:
        with open(path, "rb") as handle:
            for line in handle:
                if not any(needle in line for needle in needles) or b'"user"' not in line:
                    continue
                try:
                    message = json.loads(line).get("message")
                except (ValueError, AttributeError):
                    continue
                if not isinstance(message, dict) or message.get("role") != "user":
                    continue
                if dispatched.search(text_of(message.get("content"))):
                    return True
    except OSError:
        pass
    return False


def around(output, text):
    """要搜的文字附近的一段；靠前的、没有的取开头。"""
    at = output.find(text) if text else -1
    head = at - 200 if at > 400 else 0
    return output[head:head + OUTPUT_CHARS]


def read_calls(job):
    """
    一份记录里 [start, end) 之间的工具调用；给了 text 时只要命令或输出里有它的。
    先对完整的命令和输出抹掉密钥，再归类、截断：反过来的话，切口落在密钥中间就认不出来了。
    """
    path, start, end, text = job
    pending = {}
    calls = []
    try:
        with open(path, "rb") as handle:
            for line in handle:
                if b'"tool_use"' not in line and b'"tool_result"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                message = record.get("message")
                moment = parse_time(record.get("timestamp"))
                if moment is None or not isinstance(message, dict) or not isinstance(message.get("content"), list):
                    continue
                for block in message["content"]:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_use":
                        pending[block.get("id")] = (block.get("name") or "", block.get("input") or {}, moment)
                    elif block.get("type") == "tool_result" and block.get("tool_use_id") in pending:
                        name, given, began = pending.pop(block["tool_use_id"])
                        if not start <= began < end or not isinstance(given, dict):
                            continue
                        original = text_of(block.get("content"))
                        command = given.get("command") if name == "Bash" else given.get("file_path")
                        command = str(command or json.dumps(given, ensure_ascii=False))
                        # 抹密钥慢，先用原文筛一遍：抹掉只会换成 <…>，要搜的文字里没有 < 时原文里没有，抹完也不会有。
                        if text and "<" not in text and text not in command and text not in original:
                            continue
                        output, command = redact(original), redact(command)
                        if text and text not in command and text not in output:
                            continue
                        error = bool(block.get("is_error"))
                        calls.append({
                            "file": str(path),
                            "tool": name,
                            "command": command,
                            "background": bool(given.get("run_in_background")),
                            "at": began,
                            "seconds": (moment - began).total_seconds(),
                            "error": error,
                            "size": len(original),
                            "output": around(output, text),
                            # 归类看完整的输出：命令失败的原因常在末尾。
                            "problem": error_key(output) if error else "",
                            "hidden": [] if error or name != "Bash"
                            else sorted({error_key(hit) for hit in HIDDEN.findall(output)}),
                        })
    except OSError:
        return []
    return calls


def load(start, end, flow=None, text=None):
    if not PROJECTS.is_dir():
        raise SystemExit(f"没有会话记录目录：{PROJECTS}")
    sizes = {}
    for path in PROJECTS.rglob("*.jsonl"):
        try:
            info = path.stat()
        except OSError:  # 列出来之后被清理掉了
            continue
        if info.st_mtime >= start.timestamp():
            sizes[path] = info.st_size
    paths = sorted(sizes, key=lambda p: -sizes[p])
    if flow:
        mains = {p.with_suffix("") for p in paths if "subagents" not in p.parts and works_for(p, flow)}
        paths = [p for p in paths if p.with_suffix("") in mains or mains & set(p.parents)]
    jobs = [(p, start, end, text) for p in paths]
    workers = min(4, os.cpu_count() or 1)
    if len(jobs) < 20:
        groups = map(read_calls, jobs)
        return [call for calls in groups for call in calls]
    with ProcessPoolExecutor(workers) as pool:
        return [call for calls in pool.map(read_calls, jobs) for call in calls]


def window(args):
    zone = dt.datetime.now().astimezone().tzinfo
    if args.until:
        end = dt.datetime.fromisoformat(args.until).replace(tzinfo=zone)
    else:
        end = dt.datetime.now(zone)
    if args.flow:
        # 目录名以启动那天的日期开头，更早的会话不可能给它干过活，不用读。
        dated = re.match(r"\d{4}-\d{2}-\d{2}(?=-)", args.flow)
        begun = dt.datetime.fromisoformat(dated.group()) if dated else dt.datetime(2000, 1, 2)
        return begun.replace(tzinfo=zone) - dt.timedelta(days=1), end
    return end - dt.timedelta(days=args.days), end


def files_in(calls):
    return len({call["file"] for call in calls})


def group(calls, key):
    found = collections.defaultdict(list)
    for call in calls:
        for item in key(call):
            found[item].append(call)
    return found


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def table(headers, rows, empty="（没有）"):
    if not rows:
        return [empty, ""]
    lines = ["| " + " | ".join(headers) + " |", "|" + " --- |" * len(headers)]
    return lines + ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows] + [""]


def slow_key(call):
    if call["tool"] != "Bash" or call["background"] or call["seconds"] < SLOW_SECONDS:
        return []
    return [(area_of(Path(call["file"])), program_of(call["command"]))]


def scratch_key(call):
    # 用 cat > x.mjs <<EOF 写出来的也算；仓库里的文件很少这样写。
    if call["tool"] == "Bash" and re.search(r"cat\s*>\s*\S+\.(?:m?[jt]sx?|py|sh)['\"]?\s*<<", call["command"]):
        return [area_of(Path(call["file"]))]
    if call["tool"] != "Write" or not re.search(r"/(?:scratchpad|tmp|T)/", call["command"]):
        return []
    if not re.search(r"\.(?:m?[jt]sx?|py|sh)$", call["command"]):
        return []
    return [area_of(Path(call["file"]))]


def read_key(call):
    if call["tool"] != "Read" or call["error"]:
        return []
    parts = Path(call["command"]).parts
    if {"T", "tmp", "scratchpad"} & set(parts):
        return [f"临时目录/{parts[-1]}"]
    return ["/".join(parts[-2:])]


def minutes(calls):
    return round(sum(call["seconds"] for call in calls) / 60)


def cmd_report(args):
    start, end = window(args)
    compare = not args.flow
    first = start - (end - start) if compare else start
    everything = load(first, end, args.flow)
    now = [call for call in everything if call["at"] >= start]
    before = [call for call in everything if call["at"] < start]
    if not now:
        print("没有找到会话记录。")
        return 0

    def old(value):
        return [value] if compare else []

    def ranked(key, weight):
        current, previous = group(now, key), group(before, key)
        order = sorted(current, key=lambda item: -weight(current[item]))[: args.top]
        return [(item, current[item], previous.get(item, [])) for item in order]

    span = "全部时间" if args.flow else f"{start:%m-%d %H:%M} 到 {end:%m-%d %H:%M}"
    out = [f"# 会话记录统计（{span}）", ""]
    if args.flow:
        out += [f"只含给流程“{args.flow}”干活的会话和它们的子 agent。", ""]
    bash = [call for call in now if call["tool"] == "Bash"]
    bash_before = [call for call in before if call["tool"] == "Bash"]
    out += table(["", "这一段", *old("前一段")], [
        ["会话", files_in(now), *old(files_in(before))],
        ["工具调用", len(now), *old(len(before))],
        ["标成出错的调用", sum(c["error"] for c in now), *old(sum(c["error"] for c in before))],
        ["终端命令", len(bash), *old(len(bash_before))],
    ])

    out += [f"## 慢命令（前台、超过 {SLOW_SECONDS} 秒），按总耗时", ""]
    out += table(["项目", "命令", "次数", "会话", "共多少分钟", *old("前一段：次数/分钟")], [
        [*item, len(calls), files_in(calls), minutes(calls), *old(f"{len(past)}/{minutes(past)}")]
        for item, calls, past in ranked(slow_key, lambda calls: sum(c["seconds"] for c in calls))
    ])

    out += ["## 报错，按碰到的会话数", ""]
    out += table(["工具", "报错", "会话", "次数", *old("前一段：会话/次数")], [
        [*item, files_in(calls), len(calls), *old(f"{files_in(past)}/{len(past)}")]
        for item, calls, past in ranked(
            lambda c: [(c["tool"], c["problem"])] if c["error"] else [], files_in)
    ])

    out += ["## 输出里有报错、却没标成出错（容易被当成“没搜到”）", ""]
    out += table(["报错", "会话", "次数", *old("前一段：会话/次数")], [
        [item, files_in(calls), len(calls), *old(f"{files_in(past)}/{len(past)}")]
        for item, calls, past in ranked(lambda c: c["hidden"], files_in)
    ])

    out += ["## 临时脚本（写在临时目录的代码文件，多说明缺公用工具）", ""]
    out += table(["项目", "会话", "个数", *old("前一段：会话/个数")], [
        [item, files_in(calls), len(calls), *old(f"{files_in(past)}/{len(past)}")]
        for item, calls, past in ranked(scratch_key, files_in)
    ])

    out += ["## 读得最多的文件，按读进去的总字数", ""]
    out += table(["文件", "会话", "次数", "共多少千字", *old("前一段：千字")], [
        [item, files_in(calls), len(calls), sum(c["size"] for c in calls) // 1000,
         *old(sum(c["size"] for c in past) // 1000)]
        for item, calls, past in ranked(read_key, lambda calls: sum(c["size"] for c in calls))
    ])
    print("\n".join(out))
    return 0


def cmd_show(args):
    start, end = window(args)
    hits = [call for call in load(start, end, args.flow, args.text) if call["error"] or not args.errors]
    hits.sort(key=lambda call: call["at"])
    print(f"共 {len(hits)} 次，{files_in(hits)} 个会话。" + (f"下面是最近 {args.limit} 次。" if len(hits) > args.limit else ""))
    for call in hits[-args.limit:]:
        print(f"\n## {call['at'].astimezone():%m-%d %H:%M} {area_of(Path(call['file']))} {Path(call['file']).stem[:20]}"
              f"，{call['tool']}，{round(call['seconds'])} 秒{'，出错' if call['error'] else ''}")
        print("命令：" + call["command"][:600])
        print("输出：" + call["output"])
    return 0


def in_flows(name):
    return sorted(path for folder in FLOWS for path in folder.glob(f"*/{name}"))


def unsettled_reusables(text):
    """followups.md 的“沉淀”一节里还没勾掉的。"""
    section, found = "", []
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif section == "沉淀" and line.startswith("- [ ] "):
            found.append(line)
    return found


def cmd_notes(args):
    start, end = window(args)
    found = [p for p in in_flows("friction.md") if start.timestamp() <= p.stat().st_mtime < end.timestamp()]
    if not found:
        print("这段时间没有流程写过 friction.md。")
    for path in found:
        print(f"# {path}\n\n{redact(path.read_text(encoding='utf-8')).strip()}\n")
    for path in in_flows("followups.md"):
        lines = unsettled_reusables(path.read_text(encoding="utf-8", errors="replace"))
        if lines:
            entries = redact("\n".join(lines))
            print(f"# 沉淀，还没了结：{path}\n\n{entries}\n")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("report", cmd_report), ("show", cmd_show), ("notes", cmd_notes)):
        sub = commands.add_parser(name)
        sub.set_defaults(run=run, flow=None)
        sub.add_argument("--days", type=float, default=7)
        sub.add_argument("--until")
        if name != "notes":
            sub.add_argument("--flow", type=lambda value: Path(value).name)
        if name == "report":
            sub.add_argument("--top", type=int, default=15)
        if name == "show":
            sub.add_argument("text")
            sub.add_argument("--errors", action="store_true")
            sub.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    if args.days <= 0:
        parser.error("--days 要大于 0")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
