#!/usr/bin/env python3
"""开发流程的部署判断和等部署。

用法：
  deploy.py needs <仓库目录> [--base <提交>]
  deploy.py wait [--here] <仓库目录> <dev 上的提交> <流水线文件>...
  deploy.py look <仓库目录> <dev 上的提交> <流水线文件>... [--since <时间戳>]

needs：用 git diff --name-only <base> HEAD 的文件去配测试环境流水线的 on.push.paths，
  每条被触发的流水线打印一行 TRIGGERED <流水线文件> deploy|no-deploy，最后一行 DEPLOY yes|no。
  base 默认是 HEAD 和 origin/<默认分支> 的 merge-base；补部署修复时传上次已部署的提交。
  退出码：0 需要部署；3 不需要；2 出错。

wait：等推到测试分支的这个提交上，每条给出的流水线里部署 job（projects.json 的 deployJob）
  都成功，再等 settleSeconds，然后看环境实际跑的是不是新版本（projects.json 的 liveVersion）。
  在 personal-agent 开的外部会话里，先把这次等待登记给它的运行时：登记上了就退出 76，由运行时接着等，
  有结果了给这个会话发消息；登记不上、或者带了 --here，就在这里等，每 30 秒查一次，一次调用最多 9 分钟。
  退出码：0 部署完成；75 还在等，再调用一次；76 已经交给运行时等，停下来就行；1 有部署 job 失败；
          4 等不下去了（部署 job 的状态 30 分钟没有变化，或者开始等 5 分钟后流水线还没出现）；
          5 构建成功了，等了 10 分钟环境跑的还是旧版本，或者一直打不开；2 出错。
  在 Gitea 上重跑流水线也算状态变化，计时跟着重来。
  测试分支上有更新的推送时，旧的流水线会被取消。这不算失败：打印一行
  SUPERSEDED <流水线文件> <原来的提交> -> <新的提交>，改等测试分支上包含这次提交的那个较新的提交。
  没登记 liveVersion 的流水线看不出版本，打印一行 UNVERIFIED，按“构建成功后过了 settleSeconds”推断。
  看不出版本的地方：重跑同一个提交又整个命中镜像缓存时，镜像的构建时间不变，会被当成旧版本（退出码 5）。

look：只看一次，给运行时用。打印一行 JSON：{"state": "waiting"|"finished", "text": "…"}。
  --since 是开始等的时间，“5 分钟还没出现”从它算起；不给就从提交时间算。

凭据用 git credential fill 取，只留在本进程里，不打印、不落盘。
测试用的环境变量：DEV_FLOW_PROJECTS（换 projects.json）、DEV_FLOW_GITEA_API（换接口地址）、
DEV_FLOW_GITEA_ANONYMOUS=1（不带凭据）、DEV_FLOW_POLL_SECONDS、DEV_FLOW_CALL_SECONDS、
DEV_FLOW_TOTAL_SECONDS、DEV_FLOW_START_SECONDS、DEV_FLOW_VERIFY_SECONDS。
"""

import base64
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EXIT_DONE = 0
EXIT_FAILED = 1
EXIT_ERROR = 2
EXIT_NO_DEPLOY = 3
EXIT_GIVE_UP = 4
EXIT_STALE = 5
EXIT_KEEP_WAITING = 75
EXIT_HANDED_OFF = 76

SCRIPT_DIR = Path(__file__).resolve().parent
TEST_BRANCH = "dev"
DEV_REF = f"+refs/heads/{TEST_BRANCH}:refs/remotes/origin/{TEST_BRANCH}"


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


def find_job(statuses, prefix):
    """部署 job 在一个提交上的状态记录，没有时返回 None。prefix 是它的上下文前缀。"""
    return next((s for s in statuses if (s.get("context") or "").startswith(prefix)), None)


def summarize(statuses, prefix):
    """部署 job 在一个提交上的 (状态, 更新时间, 链接)。"""
    match = find_job(statuses, prefix)
    if match is None:
        return "missing", None, ""
    state = (match.get("status") or match.get("state") or "").lower()
    # Gitea 把取消也记成 failure，只有说明里写着 Has been cancelled。
    if state == "failure" and "cancel" in (match.get("description") or "").lower():
        state = "cancelled"
    return state, parse_time(match.get("updated_at")), match.get("target_url") or ""


def find_successor(repo, sha, prefix, fetch):
    """测试分支上包含 sha、又跑了这条流水线的提交；没有时返回 None。最多往回看 30 个。

    有部署成功的就用最早成功的那个：look 每次都从头找，总追最新的话，后面的推送会把已经成功的结果顶掉。
    """
    try:
        git(repo, "fetch", "-q", "origin", DEV_REF)
    except DeployError:
        return None  # 多半是网络一时不通，下一轮再找。
    newer = git(repo, "rev-list", "--ancestry-path", "--max-count=30", f"{sha}..origin/{TEST_BRANCH}").split()
    with ThreadPoolExecutor(max_workers=8) as pool:
        states = [summarize(statuses or [], prefix)[0] for statuses in pool.map(fetch, newer)]
    ran = [(commit, state) for commit, state in zip(newer, states) if state != "missing"]
    succeeded = [commit for commit, state in ran if state == "success"]
    if succeeded:
        return succeeded[-1]
    return ran[0][0] if ran else None


def open_page(url):
    """取一个网页的正文，打不开时返回 None。用 curl：系统自带的 Python 连不上测试环境的站点（TLS 太旧，实测）。"""
    result = subprocess.run(
        ["curl", "-fsSL", "--compressed", "--max-time", "30", url], capture_output=True, text=True, errors="replace",
    )
    return result.stdout if result.returncode == 0 else None


def job_started(statuses, prefix):
    """部署 job 是什么时候开始的，从“Successful in 5m21s”往回算；算不出来时返回 None。"""
    match = find_job(statuses, prefix) or {}
    ended = parse_time(match.get("updated_at"))
    spent = re.search(r"\bin (?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", match.get("description") or "")
    if ended is None or not spent or not any(spent.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in spent.groups())
    return ended - hours * 3600 - minutes * 60 - seconds


class Deployment:
    """推到测试分支的一次提交，和它触发的几条流水线。"""

    def __init__(self, args, since=0.0):
        """since 是开始等的时间：提交可能早就写好了、刚刚才推上去，只看提交时间会立刻判成“没出现”。"""
        if len(args) < 3:
            raise DeployError("用法：deploy.py wait|look <仓库目录> <dev 上的提交> <流水线文件>...")
        self.repo = Path(args[0]).expanduser().resolve()
        (scheme, host, self.owner, self.name), self.project = load_project(self.repo)
        try:
            self.sha = git(self.repo, "rev-parse", "--verify", "-q", f"{args[1]}^{{commit}}")
        except DeployError:
            # 不是在这份副本里推的，本地还没有。
            git(self.repo, "fetch", "-q", "origin", DEV_REF)
            self.sha = git(self.repo, "rev-parse", "--verify", f"{args[1]}^{{commit}}")
        self.files = args[2:]
        self.since = since
        self.pushed_at = float(git(self.repo, "show", "-s", "--format=%ct", self.sha))
        self.pipelines = {pipeline["file"]: pipeline for pipeline in self.project["pipelines"]}
        self.contexts = {}
        for label in self.files:
            if label not in self.pipelines:
                raise DeployError(f"{label} 不在 projects.json 的 {self.name} 流水线里")
            text = (self.repo / label).read_text(encoding="utf-8")
            self.contexts[label] = f"{workflow_name(text, label)} / {self.project['deployJob']} ("
        self.api = os.environ.get("DEV_FLOW_GITEA_API") or f"{scheme}://{host}/api/v1"
        # 凭据只发给 origin 所在的那台 Gitea。
        same_host = urllib.parse.urlparse(self.api).hostname == host.split(":")[0]
        self.auth = credentials(host) if same_host else None
        self.total = env_seconds("DEV_FLOW_TOTAL_SECONDS", 1800)
        self.start_limit = env_seconds("DEV_FLOW_START_SECONDS", 300)
        self.verify_limit = env_seconds("DEV_FLOW_VERIFY_SECONDS", 600)
        self.settle = float(self.project["settleSeconds"])
        # 每条流水线在等哪个提交。被后面的推送取消后换成较新的那个。
        self.targets = {label: self.sha for label in self.contexts}
        self.superseded = []

    def fetch(self, commit):
        return fetch_statuses(self.api, self.owner, self.name, commit, self.auth)

    def look(self):
        """看一次。返回 (退出码, 要打印的几行, 过几秒再看)；还没有结果时退出码是 EXIT_KEEP_WAITING。"""
        while True:
            by_commit = {commit: self.fetch(commit) for commit in set(self.targets.values())}
            now = time.time()
            if None in by_commit.values():
                # 没看到状态，说不上有没有进展，不判超时。
                return EXIT_KEEP_WAITING, ["WAITING Gitea 暂时没有响应"], None
            found = {k: summarize(by_commit[self.targets[k]], prefix) for k, prefix in self.contexts.items()}
            if not self.follow_cancelled(found, now):
                break
        failed = {k: v for k, v in found.items() if v[0] not in ("missing", "pending", "running", "success")}
        if failed:
            return EXIT_FAILED, [f"FAILED {k} {state} {link}" for k, (state, _, link) in failed.items()], None
        if all(state == "success" for state, _, _ in found.values()):
            finished = max((updated or now) for _, updated, _ in found.values())
            remaining = self.settle - (now - finished)
            if remaining > 0:
                line = f"SETTLING 部署 job 都成功了，再等 {int(remaining)} 秒让环境换上新版本"
                return EXIT_KEEP_WAITING, [line], remaining
            return self.verify(by_commit, finished, now)
        waiting = [f"WAITING {'，'.join(f'{k}: {v[0]}' for k, v in found.items())}"]
        missing = [k for k, v in found.items() if v[0] == "missing"]
        if missing:
            if now - max(self.pushed_at, self.since) <= self.start_limit:
                return EXIT_KEEP_WAITING, waiting, None
            minutes = int(self.start_limit // 60)
            return EXIT_GIVE_UP, [f"GIVEUP {k} 等了 {minutes} 分钟还没出现部署 job" for k in missing], None
        # 状态有变化就算有进展：主人在 Gitea 上重跑流水线时会回到 pending，计时跟着重来。
        progress = max([self.pushed_at] + [v[1] for v in found.values() if v[1]])
        if now - progress > self.total:
            return EXIT_GIVE_UP, [f"GIVEUP 已经 {int(self.total // 60)} 分钟没有进展，部署还没完成"], None
        return EXIT_KEEP_WAITING, waiting, None

    def follow_cancelled(self, found, now):
        """被取消的流水线改等较新的提交，有改动时返回 True。"""
        moved = False
        for label, (state, cancelled_at, link) in found.items():
            if state != "cancelled":
                continue
            successor = find_successor(self.repo, self.targets[label], self.contexts[label], self.fetch)
            if successor:
                self.superseded.append(f"SUPERSEDED {label} {self.targets[label][:12]} -> {successor[:12]}")
                self.targets[label] = successor
                moved = True
            elif now - (cancelled_at or now) <= self.start_limit:
                # 新的流水线可能还没排上。
                found[label] = ("pending", cancelled_at, link)
        return moved

    def verify(self, by_commit, finished, now):
        """构建成功只说明镜像标签改好了，环境可能还没换。看它实际跑的版本，没换上就接着等。"""
        not_live, unverified = [], []
        for label in self.files:
            state, detail = self.live_version(label, by_commit[self.targets[label]])
            if state in ("old", "unreachable"):
                not_live.append(f"{label}（{detail}）")
            elif state == "unknown":
                unverified.append(f"{label}（{detail}）")
        if not_live and now - finished - self.settle <= self.verify_limit:
            return EXIT_KEEP_WAITING, ["WAITING 构建成功了，环境还没有换上：" + "，".join(not_live)], None
        if not_live:
            minutes = int((self.verify_limit + self.settle) // 60)
            return EXIT_STALE, [f"STALE {item} 构建成功 {minutes} 分钟后还没换上新版本" for item in not_live], None
        built = time.strftime("%m-%d %H:%M", time.localtime(finished))
        notes = [
            f"UNVERIFIED {item} 看不出环境跑的是不是新版本，按构建成功（{built}）后过了 {int(self.settle)} 秒推断"
            for item in unverified
        ]
        return EXIT_DONE, [*notes, f"DONE {self.sha[:12]} 部署完成"], None

    def live_version(self, label, statuses):
        """环境现在跑的是不是这次的版本。返回 (new|old|unknown|unreachable, 说明)。"""
        source = self.pipelines[label].get("liveVersion")
        if not source:
            return "unknown", "没有能看版本的地址"
        url = self.project["devUrls"][source["site"]] + source["path"]
        body = open_page(url)
        if body is None:
            return "unreachable", f"打不开 {url}"
        if source["kind"] == "commit":
            match = re.search(r'data-dpl-id="([0-9a-f]{40})"', body)
            if not match:
                return "unknown", f"{url} 里没有提交号"
            return self.contains(match.group(1))
        match = re.search(r'"buildTime"\s*:\s*"([^"]+)"', body)
        built = parse_time(re.sub(r"\.\d+", "", match.group(1))) if match else None
        started = job_started(statuses, self.contexts[label])
        if built is None or started is None:
            return "unknown", f"{url} 或流水线里没有构建时间"
        shown = time.strftime("%H:%M", time.localtime(built))
        return ("new" if built >= started else "old"), f"现在的镜像是 {shown} 构建的"

    def contains(self, live):
        """环境跑的提交 live 里有没有这次的提交。"""
        shown = f"现在是 {live[:12]}"
        if live == self.sha:
            return "new", shown
        for attempt in range(2):
            result = subprocess.run(
                ["git", "-C", str(self.repo), "merge-base", "--is-ancestor", self.sha, live], capture_output=True,
            )
            if result.returncode in (0, 1):
                return ("new" if result.returncode == 0 else "old"), shown
            if attempt == 0:
                # 本地还没有这个提交，多半是别人后来推的。
                subprocess.run(["git", "-C", str(self.repo), "fetch", "-q", "origin", DEV_REF], capture_output=True)
        return "unknown", f"{shown}，本地没有这个提交"


def control_socket():
    """personal-agent 的指令套接字。它在外部会话的环境变量里只给了事件文件：.data/external/events/<名字>.jsonl。"""
    events = os.environ.get("PA_EXTERNAL_EVENTS")
    parents = Path(events).parents if events else []
    return str(parents[2] / "control.sock") if len(parents) > 2 else None


def hand_off(deployment):
    """把这次等待登记给运行时。返回 (登记上了没有, 说明)。"""
    session, path = os.environ.get("PA_EXTERNAL_SESSION"), control_socket()
    if not session or not path:
        return False, "不在 personal-agent 开的外部会话里"
    request = {
        "id": 1,
        "name": "external.wait",
        "params": {
            "session": session,
            "check": "deploy-wait",
            "args": [str(deployment.repo), deployment.sha, *deployment.files, "--since", str(int(deployment.since))],
            "label": f"{deployment.name} 部署到测试环境",
        },
    }
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(10)
            client.connect(path)
            client.sendall((json.dumps(request) + "\n").encode("utf-8"))
            reply = json.loads(client.makefile("r", encoding="utf-8").readline())
        result = reply.get("result") if reply.get("ok") else {"ok": False, "text": reply.get("error")}
        return bool(result.get("ok")), str(result.get("text") or "")
    except socket.timeout:
        return False, "运行时 10 秒没有应答，也可能已经登记上了：之后要是又收到同一个部署的结果，不用重做"
    except (OSError, ValueError, AttributeError) as error:
        return False, f"运行时没有应答：{error}"


def cmd_wait(args):
    here = "--here" in args
    deployment = Deployment([arg for arg in args if arg != "--here"], since=time.time())
    if not here:
        handed, text = hand_off(deployment)
        if handed:
            print(f"HANDED_OFF {text}")
            return EXIT_HANDED_OFF
        print(f"LOCAL 没有交给运行时等（{text}），在这里等", flush=True)
    poll = env_seconds("DEV_FLOW_POLL_SECONDS", 30)
    budget = env_seconds("DEV_FLOW_CALL_SECONDS", 540)
    began = time.time()
    last_lines, printed = None, 0
    while True:
        code, lines, delay = deployment.look()
        for line in deployment.superseded[printed:]:
            print(line, flush=True)
        printed = len(deployment.superseded)
        if lines != last_lines:
            print("\n".join(lines), flush=True)
            last_lines = lines
        if code != EXIT_KEEP_WAITING:
            return code
        left = budget - (time.time() - began)
        pause = poll if delay is None else delay
        if pause > left:
            print("WAITING 还没等到，再调用一次")
            return EXIT_KEEP_WAITING
        time.sleep(pause)


def cmd_look(args):
    rest, since = list(args), 0.0
    if "--since" in rest:
        index = rest.index("--since")
        try:
            since = float(rest[index + 1])
        except (IndexError, ValueError):
            raise DeployError("--since 后面要跟时间戳（秒）")
        del rest[index : index + 2]
    deployment = Deployment(rest, since)
    code, lines, _ = deployment.look()
    waiting = code == EXIT_KEEP_WAITING
    text = "\n".join([*deployment.superseded, *lines])
    if not waiting:
        text += f"\n\n（和 deploy.py wait 退出码 {code} 是同一个意思，照它往下做。）"
    print(json.dumps({"state": "waiting" if waiting else "finished", "text": text}, ensure_ascii=False))
    return EXIT_DONE


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return EXIT_DONE if len(argv) >= 2 else EXIT_ERROR
    commands = {"needs": cmd_needs, "wait": cmd_wait, "look": cmd_look}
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
