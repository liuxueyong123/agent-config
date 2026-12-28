#!/usr/bin/env python3
"""开发流程的部署判断和等部署。

用法：
  deploy.py needs <仓库目录> [--base <提交>]
  deploy.py wait <仓库目录> <dev 上的提交> <流水线文件>...

needs：用 git diff --name-only <base> HEAD 的文件去配测试环境流水线的 on.push.paths，
  每条被触发的流水线打印一行 TRIGGERED <流水线文件> deploy|no-deploy，最后一行 DEPLOY yes|no。
  base 默认是 HEAD 和 origin/<默认分支> 的 merge-base；补部署修复时传上次已部署的提交。
  退出码：0 需要部署；3 不需要；2 出错。

wait：等推到测试分支的这个提交上，每条给出的流水线里部署 job（projects.json 的 deployJob）
  都成功，再等 settleSeconds。每 30 秒查一次 Gitea 的提交状态，一次调用最多等 9 分钟。
  退出码：0 部署完成；75 还在等，再调用一次；1 有部署 job 失败；
          4 等不下去了（30 分钟没有任何进展，或者推上去 5 分钟后流水线还没出现）；2 出错。
  “进展”是提交推上去，或者部署 job 的状态变化；在 Gitea 上重跑流水线也算。
  测试分支上有更新的推送时，旧的流水线会被取消。这不算失败：打印一行
  SUPERSEDED <流水线文件> <原来的提交> -> <新的提交>，改等测试分支上包含这次提交的那个较新的提交。

凭据用 git credential fill 取，只留在本进程里，不打印、不落盘。
测试用的环境变量：DEV_FLOW_PROJECTS（换 projects.json）、DEV_FLOW_GITEA_API（换接口地址）、
DEV_FLOW_GITEA_ANONYMOUS=1（不带凭据）、DEV_FLOW_POLL_SECONDS、DEV_FLOW_CALL_SECONDS、
DEV_FLOW_TOTAL_SECONDS、DEV_FLOW_START_SECONDS。
"""

import base64
import datetime
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

EXIT_DONE = 0
EXIT_FAILED = 1
EXIT_ERROR = 2
EXIT_NO_DEPLOY = 3
EXIT_GIVE_UP = 4
EXIT_KEEP_WAITING = 75

SCRIPT_DIR = Path(__file__).resolve().parent
TEST_BRANCH = "dev"


class DeployError(Exception):
    pass


def env_seconds(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise DeployError(f"环境变量 {name} 要是秒数，收到 {raw!r}")


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise DeployError(f"git {' '.join(args)} 失败：{result.stderr.strip()}")
    return result.stdout.strip()


# ---------- 项目配置 ----------

def parse_remote(url):
    """https://host/owner/repo.git 或 git@host:owner/repo.git → (scheme, host, owner, repo)。"""
    match = re.match(r"^(https?)://(?:[^@/]+@)?([^/]+)/(.+?)/([^/]+?)(?:\.git)?/?$", url)
    if match:
        return match.group(1), match.group(2), match.group(3), match.group(4)
    match = re.match(r"^(?:ssh://)?[^@]+@([^:/]+)[:/](.+?)/([^/]+?)(?:\.git)?/?$", url)
    if match:
        return "https", match.group(1), match.group(2), match.group(3)
    raise DeployError(f"认不出远端地址：{url}")


def load_project(repo):
    path = Path(os.environ.get("DEV_FLOW_PROJECTS") or SCRIPT_DIR.parent / "projects.json")
    projects = json.loads(path.read_text(encoding="utf-8"))
    remote = parse_remote(git(repo, "remote", "get-url", "origin"))
    project = projects.get(remote[3])
    if project is None:
        raise DeployError(f"projects.json 里没有 {remote[3]}，开发流程只支持：{', '.join(sorted(projects))}")
    return remote, project


# ---------- 流水线文件 ----------

def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def strip_value(raw):
    value = raw.split(" #", 1)[0].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def block_after(lines, start, parent_indent):
    """lines[start] 是一个键，返回它下面缩进更深的那些行（跳过空行和注释）。"""
    block = []
    for line in lines[start + 1 :]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if indent_of(line) <= parent_indent:
            break
        block.append(line)
    return block


def find_key(lines, key):
    """在同一层（第一行的缩进）里找 key，返回 (行号, 行)。"""
    if not lines:
        return None
    level = indent_of(lines[0])
    pattern = re.compile(r"^\s*[\"']?" + re.escape(key) + r"[\"']?\s*:(.*)$")
    for index, line in enumerate(lines):
        if indent_of(line) == level and pattern.match(line):
            return index, line
    return None


def push_paths(text, label):
    """返回 on.push.paths 的模式列表；push 没写 paths 时返回 None（任何改动都触发）。"""
    top = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    found = find_key(top, "on")
    if found is None:
        raise DeployError(f"{label} 里没有 on:")
    on_block = block_after(top, found[0], 0)
    push = find_key(on_block, "push")
    if push is None:
        raise DeployError(f"{label} 的 on: 下面没有 push:")
    push_block = block_after(on_block, push[0], indent_of(push[1]))
    if find_key(push_block, "paths-ignore") is not None:
        raise DeployError(f"{label} 用了 paths-ignore，deploy.py 还不支持")
    paths = find_key(push_block, "paths")
    if paths is None:
        return None
    inline = paths[1].split(":", 1)[1].split(" #", 1)[0].strip()
    if inline.startswith("["):
        items = [strip_value(item) for item in inline.strip("[]").split(",") if item.strip()]
    else:
        # 列表项可以比 paths: 缩进更深，也可以和它同一缩进（两种都是合法的 YAML）。
        items = []
        for line in push_block[paths[0] + 1 :]:
            stripped = line.strip()
            if not stripped.startswith("-") or indent_of(line) < indent_of(paths[1]):
                break
            items.append(strip_value(stripped[1:]))
    for item in items:
        if item.startswith("!") or re.search(r"[?+\[\]]", item):
            raise DeployError(f"{label} 的路径 {item!r} 用了 deploy.py 还不支持的写法")
    return items


def pattern_regex(pattern):
    """GitHub/Gitea 路径过滤的 ** 和 *：** 跨目录，* 不跨目录。"""
    out, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("^" + "".join(out) + "$")


def workflow_name(text, label):
    for line in text.splitlines():
        match = re.match(r"^name:\s*(.+)$", line)
        if match:
            return strip_value(match.group(1))
    raise DeployError(f"{label} 没有顶层的 name:")


# ---------- needs ----------

def cmd_needs(args):
    base = None
    rest = list(args)
    if "--base" in rest:
        index = rest.index("--base")
        if index + 1 >= len(rest):
            raise DeployError("--base 后面要跟提交")
        base = rest[index + 1]
        del rest[index : index + 2]
    if len(rest) != 1:
        raise DeployError("用法：deploy.py needs <仓库目录> [--base <提交>]")
    repo = Path(rest[0]).expanduser().resolve()
    _, project = load_project(repo)
    if base is None:
        base = git(repo, "merge-base", "HEAD", f"origin/{project['defaultBranch']}")
    changed = [line for line in git(repo, "diff", "--name-only", base, "HEAD").splitlines() if line]
    if git(repo, "status", "--porcelain"):
        print("WARN 工作区有没提交的改动，只按已提交的算", file=sys.stderr)
    deploy = False
    for pipeline in project["pipelines"]:
        label = pipeline["file"]
        patterns = push_paths((repo / label).read_text(encoding="utf-8"), label)
        if patterns is None:
            hit = bool(changed)
        else:
            regexes = [pattern_regex(pattern) for pattern in patterns]
            hit = any(regex.match(path) for path in changed for regex in regexes)
        if hit:
            needs_deploy = bool(pipeline["requiresDeploy"])
            deploy = deploy or needs_deploy
            print(f"TRIGGERED {label} {'deploy' if needs_deploy else 'no-deploy'}")
    print(f"DEPLOY {'yes' if deploy else 'no'}")
    return EXIT_DONE if deploy else EXIT_NO_DEPLOY


# ---------- wait ----------

def credentials(host):
    if os.environ.get("DEV_FLOW_GITEA_ANONYMOUS") == "1":
        return None
    result = subprocess.run(
        ["git", "credential", "fill"],
        input=f"protocol=https\nhost={host}\n\n",
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if result.returncode != 0 or not fields.get("username") or not fields.get("password"):
        raise DeployError(f"git credential fill 没拿到 {host} 的凭据")
    token = base64.b64encode(f"{fields['username']}:{fields['password']}".encode()).decode()
    return f"Basic {token}"


def fetch_statuses(api, owner, name, sha, auth):
    url = f"{api}/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}/commits/{sha}/status?limit=50"
    # 公司 Gitea 前面的网关会拒掉 Python-urllib 的默认 User-Agent（实测 403）。
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "dev-flow/1"})
    if auth:
        request.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 404):
            raise DeployError(f"Gitea 返回 {error.code}：凭据不对，或者没有这个仓库或提交")
        return None
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    statuses = body.get("statuses") or []
    return [status for status in statuses if isinstance(status, dict)] if isinstance(statuses, list) else None


def parse_time(raw):
    if not raw:
        return None
    try:
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def summarize(statuses, prefix):
    """部署 job 在一个提交上的 (状态, 更新时间, 链接)。prefix 是它的上下文前缀。"""
    match = next((s for s in statuses if (s.get("context") or "").startswith(prefix)), None)
    if match is None:
        return "missing", None, ""
    state = (match.get("status") or match.get("state") or "").lower()
    # Gitea 把取消也记成 failure，只有说明里写着 Has been cancelled。
    if state == "failure" and "cancel" in (match.get("description") or "").lower():
        state = "cancelled"
    return state, parse_time(match.get("updated_at")), match.get("target_url") or ""


def find_successor(repo, sha, prefix, fetch):
    """测试分支上包含 sha、又跑了这条流水线的最新提交；没有时返回 None。最多往回看 30 个。"""
    try:
        git(repo, "fetch", "-q", "origin", f"+refs/heads/{TEST_BRANCH}:refs/remotes/origin/{TEST_BRANCH}")
    except DeployError:
        return None  # 多半是网络一时不通，下一轮再找。
    newer = git(repo, "rev-list", "--ancestry-path", "--max-count=30", f"{sha}..origin/{TEST_BRANCH}")
    for candidate in newer.split():
        statuses = fetch(candidate)
        if statuses and summarize(statuses, prefix)[0] != "missing":
            return candidate
    return None


def cmd_wait(args):
    if len(args) < 3:
        raise DeployError("用法：deploy.py wait <仓库目录> <dev 上的提交> <流水线文件>...")
    repo = Path(args[0]).expanduser().resolve()
    sha_input, files = args[1], args[2:]
    (scheme, host, owner, name), project = load_project(repo)
    sha = git(repo, "rev-parse", f"{sha_input}^{{commit}}")
    pushed_at = float(git(repo, "show", "-s", "--format=%ct", sha))
    known = {pipeline["file"] for pipeline in project["pipelines"]}
    contexts = {}
    for label in files:
        if label not in known:
            raise DeployError(f"{label} 不在 projects.json 的 {name} 流水线里")
        text = (repo / label).read_text(encoding="utf-8")
        contexts[label] = f"{workflow_name(text, label)} / {project['deployJob']} ("

    api = os.environ.get("DEV_FLOW_GITEA_API") or f"{scheme}://{host}/api/v1"
    # 凭据只发给 origin 所在的那台 Gitea。
    auth = credentials(host) if urllib.parse.urlparse(api).hostname == host.split(":")[0] else None
    poll = env_seconds("DEV_FLOW_POLL_SECONDS", 30)
    budget = env_seconds("DEV_FLOW_CALL_SECONDS", 540)
    total = env_seconds("DEV_FLOW_TOTAL_SECONDS", 1800)
    start_limit = env_seconds("DEV_FLOW_START_SECONDS", 300)
    settle = float(project["settleSeconds"])
    began = time.time()
    last_line = None
    last_progress = pushed_at

    def fetch(commit):
        return fetch_statuses(api, owner, name, commit, auth)

    # 每条流水线在等哪个提交。被后面的推送取消后换成较新的那个。
    targets = {label: sha for label in contexts}
    while True:
        by_commit = {commit: fetch(commit) for commit in set(targets.values())}
        moment = time.time()
        if None in by_commit.values():
            line = "WAITING Gitea 暂时没有响应"
        else:
            found = {k: summarize(by_commit[targets[k]], prefix) for k, prefix in contexts.items()}
            moved = False
            for label, (state, cancelled_at, link) in found.items():
                if state != "cancelled":
                    continue
                successor = find_successor(repo, targets[label], contexts[label], fetch)
                if successor:
                    print(f"SUPERSEDED {label} {targets[label][:12]} -> {successor[:12]}", flush=True)
                    targets[label] = successor
                    moved = True
                elif moment - (cancelled_at or moment) <= start_limit:
                    # 新的流水线可能还没排上。
                    found[label] = ("pending", cancelled_at, link)
            if moved:
                continue
            failed = {k: v for k, v in found.items() if v[0] not in ("missing", "pending", "running", "success")}
            if failed:
                for label, (state, _, link) in failed.items():
                    print(f"FAILED {label} {state} {link}")
                return EXIT_FAILED
            if all(state == "success" for state, _, _ in found.values()):
                finished = max((updated or moment) for _, updated, _ in found.values())
                remaining = settle - (moment - finished)
                left = budget - (moment - began)
                if remaining > 0:
                    pause = min(remaining, max(left, 0))
                    print(f"SETTLING 部署 job 都成功了，再等 {int(remaining)} 秒让环境换上新版本", flush=True)
                    time.sleep(pause)
                    if pause < remaining:
                        print("WAITING 还在等环境换版本，再调用一次")
                        return EXIT_KEEP_WAITING
                print(f"DONE {sha[:12]} 部署完成")
                return EXIT_DONE
            missing = [k for k, v in found.items() if v[0] == "missing"]
            if missing and moment - pushed_at > start_limit:
                for label in missing:
                    print(f"GIVEUP {label} 推上去 {int(start_limit // 60)} 分钟后还没出现部署 job")
                return EXIT_GIVE_UP
            # 状态有变化就算有进展：主人在 Gitea 上重跑流水线时会回到 pending，计时跟着重来。
            last_progress = max([pushed_at] + [v[1] for v in found.values() if v[1]])
            line = "WAITING " + "，".join(f"{k}: {v[0]}" for k, v in found.items())
        if moment - last_progress > total:
            print(f"GIVEUP 已经 {int(total // 60)} 分钟没有进展，部署还没完成")
            return EXIT_GIVE_UP
        if line != last_line:
            print(line, flush=True)
            last_line = line
        if moment - began + poll > budget:
            return EXIT_KEEP_WAITING
        time.sleep(poll)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return EXIT_DONE if len(argv) >= 2 else EXIT_ERROR
    commands = {"needs": cmd_needs, "wait": cmd_wait}
    command = commands.get(argv[1])
    if command is None:
        print(f"未知子命令：{argv[1]}\n\n{__doc__.strip()}", file=sys.stderr)
        return EXIT_ERROR
    try:
        return command(argv[2:])
    except DeployError as error:
        print(f"ERROR {error}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as error:  # 意外的异常也按“出错”退出，不和“部署失败”的 1 混在一起。
        print(f"ERROR {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main(sys.argv))
