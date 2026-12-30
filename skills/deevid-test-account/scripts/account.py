#!/usr/bin/env python3
"""Deevid 测试账号：列清单，用账号对应的 ego profile 打开页面并自动登录，切换实验分组，新建实验。

account.py list
account.py open <账号 id> --space <task space 名> [--url 地址] [--ab 实验名]...
account.py set-group <账号 id> --ab 实验名=组名 [--ab 实验名=组名]...
account.py restore-group <账号 id>
account.py create-experiment <实验名> --variant 组名[=比例]... [--default 组名] --description <哪个需求>
"""

import argparse
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ACCOUNTS = Path.home() / ".config/deevid-e2e/accounts.json"
# 测试环境的地址只登记在 dev-flow-stage 的 projects.json 里。密码只填到 LOGIN_HOSTS，管理密钥只发给 API。
PROJECTS = json.loads(
    (Path(__file__).resolve().parents[2] / "dev-flow-stage/projects.json").read_text(encoding="utf-8")
)
WEB = PROJECTS["deevid-frontend-v2"]["devUrls"]
DEFAULT_URL = f"{WEB['site']}/app"
LOGIN_HOSTS = tuple(urlsplit(WEB[name]).netloc for name in ("site", "preview"))
API = PROJECTS["apollo-backend"]["devUrls"]["api"]
RESULT = "@@RESULT@@"
LEVELS = {
    # 层级：(查分组的接口, 改分组的接口, 主体参数名)
    "user": ("/admin/ab-test/user-assignment", "/admin/ab-test", "userId"),
    "visitor": ("/admin/ab-test/visitor-assignment", "/admin/ab-test/visitor", "visitorId"),
}
# 实验配了这些字段时，账号不满足条件就走默认组，改了分组也不生效。
CONDITIONS = (
    "rule",
    "testEmail",
    "excludeUtmVariants",
    "includeUtmVariants",
    "includeUtmVariantConfigs",
    "includeUtms",
    "excludeUtms",
    "excludeSubscription",
    "includeSubscription",
    "excludeTestVariant",
    "includeCountry",
    "excludeCountry",
    "includeVisitorFirstPages",
)


def load_accounts(path):
    try:
        accounts = json.loads(Path(path).read_text(encoding="utf-8"))["accounts"]
    except FileNotFoundError:
        raise SystemExit(f"没有账号清单：{path}")
    except (ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"账号清单格式不对：{path}（{error}）")
    return {account["id"]: account for account in accounts}


def pick_account(args):
    accounts = load_accounts(args.accounts)
    if args.id not in accounts:
        raise SystemExit(f"清单里没有 {args.id}，有的是：{'、'.join(accounts)}")
    return accounts, accounts[args.id]


def allowed(url):
    """只在测试环境和本机登录，别的地址一律拒绝，免得把密码填到线上或陌生站点。"""
    parts = urlsplit(url)
    if parts.username or parts.password:
        return False
    if parts.scheme == "https":
        return parts.netloc in LOGIN_HOSTS
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")


def same_account(accounts, account):
    """同一个邮箱可能配了几个 profile，它们的积分和数据是同一份。"""
    email = account.get("email")
    if not email:
        return []
    return [other["id"] for other in accounts.values() if other.get("email") == email]


# ---- 改过的分组和访客 ID，存在清单旁边 ----


def state_path(args):
    return Path(args.accounts).with_name("state.json")


def read_state(args):
    try:
        state = json.loads(state_path(args).read_text(encoding="utf-8"))
    except FileNotFoundError:
        state = {}
    return {"visitors": state.get("visitors", {}), "originals": state.get("originals", {})}


@contextlib.contextmanager
def edit_state(args):
    """几个会话可能同时改，读改写期间上锁。"""
    path = state_path(args)
    with open(path.with_name("state.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_state(args)
        yield state
        fresh = path.with_name("state.json.new")
        fresh.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        fresh.replace(path)


def state_key(account):
    """同一个邮箱的几个 profile 共用一份分组，按邮箱记。"""
    return account.get("email") or account["id"]


# ---- 实验分组：走测试环境的管理接口，它改完会清 Redis 缓存 ----


def api_base():
    """测试用本机的假接口代替；别的地址不认，管理密钥只发给测试环境。"""
    base = os.environ.get("DEEVID_E2E_API", API)
    return base if urlsplit(base).hostname == "127.0.0.1" else API


def admin_key():
    if os.environ.get("DEEVID_E2E_ADMIN_KEY"):
        return os.environ["DEEVID_E2E_ADMIN_KEY"]
    done = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", "deevid-e2e", "-a", "admin-key", "-w"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if done.returncode != 0:
        raise SystemExit("钥匙串里读不到管理密钥（服务名 deevid-e2e，账户名 admin-key）")
    return done.stdout.rstrip("\n")


def call(path, query=None, body=None, headers=None):
    url = api_base() + path + (f"?{urlencode(query)}" if query else "")
    request = urllib.request.Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "deevid-e2e", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise SystemExit("管理密钥不对，测试环境可能换过密钥")
        raise SystemExit(f"{path} 返回 {error.code}")
    except (OSError, ValueError) as error:
        raise SystemExit(f"{path} 请求失败：{type(error).__name__}")
    # 业务错误也是 HTTP 200，看 error.code。
    if (payload.get("error") or {}).get("code"):
        raise SystemExit(f"{path} 报错：{payload['error'].get('message') or payload['error']['code']}")
    data = payload.get("data")
    return data["data"] if isinstance(data, dict) and "data" in data else data


def admin_auth():
    return {"Authorization": f"Bearer {admin_key()}"}


def conditions_of(test):
    return {key: test[key] for key in CONDITIONS if test.get(key)}


class Groups:
    """一个账号在各个实验里的分组。按账号分组和按访客分组的实验都查。"""

    def __init__(self, args, account):
        self.auth = admin_auth()
        self.subjects = {}
        if account.get("email"):
            user = call("/admin/ab-test/subject-by-email", {"email": account["email"]}, headers=self.auth)
            self.subjects["user"] = user["userId"]
            # 网页登录后沿用账号绑定的访客 ID，按访客分组的实验看它。
            detail = call("/admin/ab-test/subject-by-user", {"userId": user["userId"]}, headers=self.auth)
            visitor = detail.get("accountVisitorId")
        else:
            visitor = read_state(args)["visitors"].get(account["id"])
        if visitor:
            self.subjects["visitor"] = visitor

    def read(self, name):
        info = {"id": None, "winner": None, "assigned": {}}
        for level, subject in self.subjects.items():
            path, _, key = LEVELS[level]
            row = call(path, {key: subject, "abTestName": name}, headers=self.auth)
            info["id"] = row["abTestId"]
            # 下线的实验不看胜出组，照历史分组返回。
            info["winner"] = None if row.get("isOffline") else row.get("winningVariant")
            if row.get("variant"):
                info["assigned"][level] = row["variant"]
        return info

    def write(self, name, level, variant):
        _, path, key = LEVELS[level]
        body = {"abTestName": name, key: self.subjects[level], "variant": variant}
        call(path, body=body, headers=self.auth)
        actual = self.read(name)["assigned"].get(level)
        if actual != variant:
            raise SystemExit(f"{name} 改成 {variant} 后查到的还是 {actual}")

    def definitions(self):
        """每个实验有哪些组、配了哪些前提条件。"""
        return {
            int(test["id"]): {
                "variants": [item["variant"] for item in test["variants"]],
                "conditions": conditions_of(test),
            }
            for test in call("/admin/ab-tests", headers=self.auth)
        }


def parse_targets(items):
    targets = {}
    for item in items:
        name, _, variant = item.partition("=")
        if not name or not variant:
            raise SystemExit(f"写成 实验名=组名：{item}")
        targets[name] = variant
    return targets


def set_group(args):
    _, account = pick_account(args)
    targets = parse_targets(args.ab)
    groups = Groups(args, account)
    if not groups.subjects:
        raise SystemExit("还不知道这个访客的 ID，先用 open 打开一次页面")
    known = groups.definitions()
    before, conditions = {}, {}
    # 全部查过再动手，有一个改不了就一个都不改。
    for name, variant in targets.items():
        info = groups.read(name)
        if info["winner"]:
            raise SystemExit(f"{name} 已经定了胜出组 {info['winner']}，所有人都走这一组，改单个账号没用")
        definition = known[int(info["id"])]
        if variant not in definition["variants"]:
            raise SystemExit(f"{name} 没有 {variant} 组，有的是：{'、'.join(definition['variants'])}")
        if not info["assigned"]:
            raise SystemExit(f"这个账号还没进 {name}，先用 open 打开用到它的页面，再改")
        before[name] = info["assigned"]
        if definition["conditions"]:
            conditions[name] = definition["conditions"]
    with edit_state(args) as state:
        originals = state["originals"].setdefault(state_key(account), {})
        for name, assigned in before.items():
            originals.setdefault(name, assigned)  # 连着改几次时，记的是最初的组
    for name, variant in targets.items():
        for level in before[name]:
            groups.write(name, level, variant)
    result = {"id": account["id"], "ok": True, "before": before, "now": targets}
    show({**result, **({"conditions": conditions} if conditions else {})})
    return 0


def restore_group(args):
    _, account = pick_account(args)
    key = state_key(account)
    originals = read_state(args)["originals"].get(key, {})
    if originals:
        groups = Groups(args, account)
        for name, assigned in originals.items():
            for level, variant in assigned.items():
                groups.write(name, level, variant)
            with edit_state(args) as state:
                state["originals"].get(key, {}).pop(name, None)
                if not state["originals"].get(key):
                    state["originals"].pop(key, None)
    show({"id": account["id"], "ok": True, "restored": originals})
    return 0


# ---- 新建实验：只建没有的，已有的实验一律不改 ----


def parse_variants(items):
    """都不写比例时，第一组（对照组）100，其余 0。返回 {组名: 比例}。"""
    pairs = [item.partition("=") for item in items]
    names = [name for name, _, _ in pairs]
    if len(names) < 2 or len(set(names)) != len(names):
        raise SystemExit("至少写两组，组名不能重复")
    if any(not name or name != name.strip() or len(name) > 32 for name in names):
        raise SystemExit("组名不能为空、首尾不能有空格，最长 32 个字符")
    if not any(sign for _, sign, _ in pairs):
        return {name: 0 if index else 100 for index, name in enumerate(names)}
    if not all(weight.isascii() and weight.isdecimal() for _, _, weight in pairs):
        raise SystemExit("比例要么全写、要么全不写，写成 组名=整数")
    weights = {name: int(weight) for name, _, weight in pairs}
    if sum(weights.values()) != 100:
        raise SystemExit(f"各组比例加起来是 {sum(weights.values())}，要等于 100")
    return weights


def find_experiment(name, auth):
    for test in call("/admin/ab-tests", headers=auth):
        if test["name"] == name:
            return {
                "description": test.get("description"),
                "variants": {item["variant"]: item["weight"] for item in test["variants"]},
                "default": test.get("defaultVariant"),
                "winner": test.get("winningVariant"),
                "offline": bool(test.get("isOffline")),
                "conditions": conditions_of(test),
            }
    return None


def create_experiment(args):
    name, description = args.name, args.description.strip()
    if not name or name != name.strip() or len(name) > 128:
        raise SystemExit("实验名不能为空、首尾不能有空格，最长 128 个字符")
    if not description or len(description) > 255:
        raise SystemExit("描述写是哪个需求建的，最长 255 个字符")
    weights = parse_variants(args.variant)
    default = args.default or next(iter(weights))
    if default not in weights:
        raise SystemExit(f"默认组 {default} 不在分组里，有的是：{'、'.join(weights)}")
    auth = admin_auth()
    existing = find_experiment(name, auth)
    if existing:
        show({"name": name, "created": False, **existing})
        return 0
    body = {
        "name": name,
        "description": description,
        "variants": [{"variant": variant, "weight": weight} for variant, weight in weights.items()],
        "defaultVariant": default,
    }
    call("/admin/ab-test/create", body=body, headers=auth)
    actual = find_experiment(name, auth)
    if not actual or (actual["variants"], actual["default"]) != (weights, default):
        raise SystemExit(f"{name} 建完后查到的配置不对：{json.dumps(actual, ensure_ascii=False)}")
    show({"name": name, "created": True, **actual})
    return 0


# ---- 打开页面 ----


def show(result):
    print(json.dumps(result, ensure_ascii=False, indent=2))


def list_accounts(args):
    originals = read_state(args)["originals"]
    rows = []
    for account in load_accounts(args.accounts).values():
        changed = originals.get(state_key(account))
        rows.append({**account, **({"changedGroups": sorted(changed)} if changed else {})})
    show(rows)
    return 0


def open_account(args):
    accounts, account = pick_account(args)
    if not allowed(args.url):
        raise SystemExit(f"不在允许登录的地址里：{args.url}")
    ego = shutil.which("ego-browser") or str(Path.home() / ".local/bin/ego-browser")
    given = {
        "id": account["id"],
        "email": account.get("email"),
        "space": args.space,
        "url": args.url,
        "api": API,
        "sameAccount": same_account(accounts, account),
    }
    body = Path(__file__).with_name("open.js").read_text(encoding="utf-8")
    script = f"const INPUT = {json.dumps(given)};\n{body}"
    try:
        done = subprocess.run(
            [ego, "nodejs"], input=script, capture_output=True, text=True, timeout=220
        )
    except FileNotFoundError:
        raise SystemExit("找不到 ego-browser")
    except subprocess.TimeoutExpired:
        raise SystemExit("ego-browser 超过 220 秒没有返回")
    # ego-browser 把脚本的 console.log 写到标准错误。
    for line in (done.stdout + "\n" + done.stderr).splitlines():
        if line.startswith(RESULT):
            result = json.loads(line[len(RESULT):])
            break
    else:
        lines = (done.stderr or done.stdout).strip().splitlines()
        reason = lines[0] if lines else f"退出码 {done.returncode}"
        raise SystemExit(f"ego-browser 没有给出结果：{reason}")
    visitor = result.pop("visitorId", None)
    if visitor and not account.get("email"):
        with edit_state(args) as state:
            # 访客 ID 每个域名不同。还有没恢复的分组时不能换，不然恢复时改到别的访客头上。
            known = state["visitors"].get(account["id"], visitor)
            if known != visitor and state["originals"].get(state_key(account)):
                result.update(ok=False, error="上一个访客的分组还没恢复，先运行 restore-group")
            else:
                state["visitors"][account["id"]] = visitor
    if result["ok"] and args.ab:
        groups = Groups(args, account)
        result["experiments"] = {}
        for name in args.ab:
            info = groups.read(name)
            result["experiments"][name] = {"winner": info["winner"], **info["assigned"]}
    show(result)
    return 0 if result["ok"] else 1


def main():
    parser = argparse.ArgumentParser(description="Deevid 测试账号")
    parser.add_argument("--accounts", default=os.environ.get("DEEVID_E2E_ACCOUNTS", str(ACCOUNTS)))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出账号清单").set_defaults(run=list_accounts)
    opener = commands.add_parser("open", help="用账号的 profile 打开页面，没登录时登录")
    opener.add_argument("id")
    opener.add_argument("--space", required=True, help="task space 的名字")
    opener.add_argument("--url", default=DEFAULT_URL)
    opener.add_argument("--ab", action="append", default=[], help="要查分组的实验名，可以写多次")
    opener.set_defaults(run=open_account)
    setter = commands.add_parser("set-group", help="把账号固定到实验的某一组")
    setter.add_argument("id")
    setter.add_argument("--ab", action="append", required=True, help="实验名=组名，可以写多次")
    setter.set_defaults(run=set_group)
    restorer = commands.add_parser("restore-group", help="把 set-group 改过的实验全部改回去")
    restorer.add_argument("id")
    restorer.set_defaults(run=restore_group)
    creator = commands.add_parser("create-experiment", help="在测试环境新建实验，已经有同名的就只打印它的配置")
    creator.add_argument("name", help="代码里登记的实验名")
    creator.add_argument(
        "--variant", action="append", required=True, help="组名或 组名=比例，每组写一次；都不写比例时第一组 100"
    )
    creator.add_argument("--default", help="默认组，不写就是第一组")
    creator.add_argument("--description", required=True, help="哪个需求建的")
    creator.set_defaults(run=create_experiment)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
