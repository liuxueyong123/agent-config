#!/usr/bin/env python3
"""每周出一份摩擦清单：统计会话记录，交给一个只读的 Claude 分析，存成文档并打印出来。

由 personal-agent 的定时任务 friction-review 每周运行，也可以手动跑：
  weekly.py [--days 7]

Claude 只能读文件和跑 friction.py，改不了任何东西；会话不落盘，不会算进下一周的统计。
退出码：0 出好了；1 没出成，最后一行是原因。整个过程控制在 10 分钟以内（助理的 Bash 最多等这么久）。

环境变量：FRICTION_REPORTS（清单存在哪）、FRICTION_MODEL、FRICTION_CLAUDE（claude 的路径）、
FRICTION_PROXY（默认 http://127.0.0.1:7897，代理不通时不发请求；确实要直连写 off）。
"""

import argparse
import datetime as dt
import getpass
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
FRICTION = SCRIPT_DIR / "friction.py"
SKILL = SCRIPT_DIR.parent / "SKILL.md"
AGENT_CONFIG = SCRIPT_DIR.parents[2]
REPORTS = Path(os.environ.get("FRICTION_REPORTS") or "~/Documents/docs/复盘/摩擦清单").expanduser()
READABLE = [
    AGENT_CONFIG,
    Path("~/Documents/swim/personal-agent/AGENTS.md").expanduser(),
    Path("~/Documents/swim/personal-agent/agents/assistant/skills").expanduser(),
    Path("~/Documents/docs/items").expanduser(),
    Path("~/Documents/docs/dev-flow").expanduser(),  # 还没搬进 items/ 的老流程
    Path("~/Documents/agent-projects").expanduser(),
    REPORTS,
]
STATS_SECONDS = 90
TOTAL_SECONDS = 570  # 整个过程的上限，留一点给 Bash 的 10 分钟。取统计十几秒，分析实测 5 分钟出头，用剩下的时间。


class WeeklyError(Exception):
    pass


def stats(*args):
    result = subprocess.run(
        [sys.executable, "-I", str(FRICTION), *args], capture_output=True, text=True, timeout=STATS_SECONDS,
    )
    if result.returncode != 0:
        raise WeeklyError(f"统计脚本出错：{result.stderr.strip()[-300:]}")
    return result.stdout.strip()


def find_claude():
    home = os.path.expanduser("~")
    candidates = [
        os.environ.get("FRICTION_CLAUDE"),
        shutil.which("claude"),
        f"{home}/.local/bin/claude",
        *sorted(glob.glob(f"{home}/.nvm/versions/node/*/bin/claude"), reverse=True),
        "/opt/homebrew/bin/claude",
    ]
    for candidate in candidates:
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    raise WeeklyError("找不到 claude 命令")


def claude_env():
    env = dict(os.environ)
    # launchd 拉起来的进程缺这几个时，claude 会报没有登录。
    for key, value in {
        "USER": getpass.getuser(),
        "LOGNAME": getpass.getuser(),
        "SHELL": "/bin/zsh",
        "TMPDIR": tempfile.gettempdir().rstrip("/") + "/",
        "TERM": "xterm-256color",
    }.items():
        env.setdefault(key, value)
    # 从别的 Claude 会话里手动跑时，不让它以为自己是那个会话的一部分。
    for key in [key for key in env if key.startswith("CLAUDE") or key == "PA_EXTERNAL_EVENTS"]:
        del env[key]
    proxy = os.environ.get("FRICTION_PROXY", "http://127.0.0.1:7897")
    if proxy != "off":
        try:
            address = urllib.parse.urlparse(proxy)
            if not address.hostname or not address.port:
                raise ValueError(proxy)
            socket.create_connection((address.hostname, address.port), timeout=3).close()
        except ValueError:
            raise WeeklyError(f"FRICTION_PROXY 要写成 http://主机:端口 或者 off，现在是“{proxy}”")
        except OSError:
            raise WeeklyError(f"代理 {proxy} 连不上，没有发请求")
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
            env[key] = proxy
    return env


def analyze(prompt, seconds):
    show = f"python3 -I {FRICTION}"
    command = [
        find_claude(), "-p",
        "--model", os.environ.get("FRICTION_MODEL", "opus"),
        "--output-format", "json",
        "--no-session-persistence",
        "--settings", json.dumps({"disableAllHooks": True}),
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--permission-mode", "default",
        "--tools", "Read,Grep,Glob,Bash",
        "--allowedTools", f"Bash({show}:*)", *(f"Read(/{path}/**)" if path.is_dir() else f"Read(/{path})" for path in READABLE),
        # // 开头才是整个磁盘：只写 **/.env* 管不到 agent-projects 里的，那里不在工作目录下。Read 的禁止规则也管 Grep、Glob。
        "--disallowedTools", "Read(//**/.env*)", "Read(~/.claude/projects/**)",
    ]
    try:
        result = subprocess.run(
            command, input=prompt, capture_output=True, text=True, cwd=AGENT_CONFIG, env=claude_env(),
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        raise WeeklyError(f"Claude {round(seconds / 60)} 分钟没有分析完")
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise WeeklyError(f"Claude 没有正常返回（退出码 {result.returncode}）：{(result.stderr or result.stdout).strip()[-300:]}")
    text = str(payload.get("result") or "").strip()
    if payload.get("is_error") or result.returncode != 0:
        raise WeeklyError(f"Claude 报错：{text[:300]}")
    return text


def previous_reports():
    """最近四份，新的在前。同一天的第二份叫 <日期>-2.md，比不带序号的新。"""
    found = [(match.group(1), int(match.group(2) or 1), path) for path in REPORTS.glob("*.md")
             if (match := re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:-(\d+))?", path.stem))]
    return [path for _, _, path in sorted(found, reverse=True)[:4]]


def save(text, today):
    REPORTS.mkdir(parents=True, exist_ok=True)
    for suffix in ["", *(f"-{n}" for n in range(2, 100))]:
        path = REPORTS / f"{today}{suffix}.md"
        try:
            with open(path, "x", encoding="utf-8") as handle:
                handle.write(f"{text}\n\n## 处理记录\n\n（做了哪几条、改在哪里，或者决定不做，在这里各写一行）\n")
            return path
        except FileExistsError:
            continue
    raise WeeklyError("当天的清单太多了")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args(argv)
    today = dt.date.today().isoformat()
    deadline = time.monotonic() + TOTAL_SECONDS
    try:
        days = ["--days", str(args.days)]
        report, notes = stats("report", *days), stats("notes", *days)
        earlier = "\n".join(f"- {path}" for path in previous_reports()) or "（没有）"
        prompt = (
            f"读 {SKILL}，照它的“出清单”一节出 {today} 这一份。第 1 步的材料已经取好，在下面，不用再取。"
            f"直接输出清单正文，第一行是“# 摩擦清单 {today}”，没有值得改的也一样，不要写别的话；不用派活前言的结语，也不用再过 humanizer-zh。\n"
            f"时间有限，5 分钟左右要出结果，例子最多查 15 次。查的时候命令照这样写，一次一条，不接管道：python3 -I {FRICTION} show '<文字>' --days {args.days}\n\n"
            f"<stats>\n{report}\n</stats>\n\n<flow-notes>\n{notes}\n</flow-notes>\n\n<earlier-reports>\n{earlier}\n</earlier-reports>\n"
        )
        text = analyze(prompt, deadline - time.monotonic())
        found = re.search(r"^# .+", text, re.MULTILINE)
        if not found:
            raise WeeklyError(f"Claude 的回复不是清单：{text[:200]}")
        text = text[found.start():].strip()
        path = save(text, today)
    except (WeeklyError, subprocess.TimeoutExpired, OSError) as error:
        print(f"没有出成清单：{error}")
        return 1
    print(f"{text}\n\n要做哪几条，照 friction-review skill 的“做清单里的条目”做。清单存在：{path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
