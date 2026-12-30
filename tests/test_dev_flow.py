import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
FLOW = REPO / "skills/dev-flow-stage/scripts/flow.py"
DEPLOY = REPO / "skills/dev-flow-stage/scripts/deploy.py"
LANE = REPO / "claude/skills/cross-review/scripts/lane.sh"

AGENT_WORKFLOW = """name: build-agent-server-dev-image

on:
  push:
    branches: [dev]
    paths:
      - "apps/agent-server/**"
      - "packages/**"
  workflow_dispatch:

jobs:
  build_dev_image:
    runs-on: ubuntu-latest
"""

# 列表项和 paths: 同一缩进，也是合法的 YAML。
FRONTEND_WORKFLOW = """name: build-dev-image
on:
  push:
    branches:
      - dev
    paths:
    - apps/frontend/**
    - 'packages/**'
    - "*.json"  # 根目录的 json
jobs:
  build_dev_image: {}
  type_check: {}
"""

PROJECTS = {
    "demo-app": {
        "defaultBranch": "main",
        "deployJob": "build_dev_image",
        "settleSeconds": 2,
        "pipelines": [
            {"file": ".gitea/workflows/agent.yml", "requiresDeploy": True},
            {"file": ".gitea/workflows/frontend.yml", "requiresDeploy": False},
        ],
    }
}


def run(cmd, env=None, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=cwd)


class FlowRoundTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="dev-flow-test-")
        self.addCleanup(workspace.cleanup)
        self.flow = Path(workspace.name) / "流程"
        result = run(["python3", "-I", str(FLOW), "init", str(self.flow), "实验", "--source", "https://example.com/1"])
        self.assertEqual(result.returncode, 0, result.stderr)

    def round(self, loop, value):
        result = run(["python3", "-I", str(FLOW), "round", str(self.flow), loop, str(value)])
        return result.returncode, result.stdout.strip(), result.stderr

    def submit(self, loop, *counts):
        return [self.round(loop, count)[1] for count in counts]

    def test_init_writes_state_file_and_refuses_to_overwrite(self):
        text = (self.flow / "flow.md").read_text()
        for field in ["- 启动：", "- 需求来源：https://example.com/1", "- 档：标准", "- spec：—", "- 阶段：discuss", "- 停在：—", "| 仓库 |", "## 记录"]:
            self.assertIn(field, text)
        for name in ["discuss", "spec-review", "code-review", "e2e"]:
            self.assertTrue((self.flow / name).is_dir())
        again = run(["python3", "-I", str(FLOW), "init", str(self.flow), "实验"])
        self.assertEqual(again.returncode, 2)
        self.assertEqual((self.flow / "flow.md").read_text(), text)

    def test_passes_when_no_blocking(self):
        self.assertEqual(self.submit("spec", 2, 0), ["NEXT 2", "PASS"])

    def test_stops_when_second_round_does_not_decrease(self):
        self.assertEqual(self.submit("spec", 2, 2), ["NEXT 2", "STOP not-decreasing"])
        self.assertEqual(self.submit("code:a", 2, 3), ["NEXT 2", "STOP not-decreasing"])

    def test_stops_after_third_round_even_if_decreasing(self):
        self.assertEqual(self.submit("code:demo-app", 3, 2, 1), ["NEXT 2", "NEXT 3", "STOP rounds"])

    def test_loops_are_independent(self):
        self.assertEqual(self.submit("code:a", 3), ["NEXT 2"])
        self.assertEqual(self.submit("code:b", 1, 1), ["NEXT 2", "STOP not-decreasing"])
        self.assertEqual(self.submit("code:a", 1), ["NEXT 3"])

    def test_finished_loop_rejects_more_counts_until_reset(self):
        self.submit("spec", 0)
        code, _, err = self.round("spec", 1)
        self.assertEqual(code, 2)
        self.assertIn("--reset", err)
        self.assertEqual(self.round("spec", "--reset")[1], "RESET")
        self.assertEqual(self.submit("spec", 1, 1), ["NEXT 2", "STOP not-decreasing"])

    def test_resolved_closes_an_unfinished_loop_but_not_a_passed_one(self):
        # e2e 一个场景都没跑成时没有记录，主人接受现状也要能裁定。
        code, out, _ = self.round("e2e", "--resolved")
        self.assertEqual((code, out), (0, "PASS"))
        self.assertEqual(self.round("e2e", 0)[0], 2)
        self.submit("spec", 2, 2)
        code, out, _ = self.round("spec", "--resolved")
        self.assertEqual((code, out), (0, "PASS"))
        self.submit("code:a", 0)
        self.assertEqual(self.round("code:a", "--resolved")[0], 2)

    def test_rejects_bad_loop_names_and_counts(self):
        self.assertEqual(self.round("code", 1)[0], 2)
        self.assertEqual(self.round("spec", -1)[0], 2)
        self.assertEqual(self.round("spec", "x")[0], 2)

    def test_rounds_file_records_each_submission(self):
        self.submit("spec", 2, 0)
        rows = [line.split("\t")[:4] for line in (self.flow / "rounds.tsv").read_text().splitlines()[1:]]
        self.assertEqual(rows, [["spec", "1", "2", "NEXT 2"], ["spec", "2", "0", "PASS"]])


class DeployTestBase(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="dev-flow-deploy-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.repo = self.root / "demo-app-1"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("remote", "add", "origin", "https://git.example.com/team/demo-app.git")
        workflows = self.repo / ".gitea/workflows"
        workflows.mkdir(parents=True)
        (workflows / "agent.yml").write_text(AGENT_WORKFLOW)
        (workflows / "frontend.yml").write_text(FRONTEND_WORKFLOW)
        self.commit("README.md", "init")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        projects = self.root / "projects.json"
        projects.write_text(json.dumps(PROJECTS))
        # 测试常在外部会话里跑：不去掉这几个，会把假的等待登记给主人正在用的运行时。
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("PA_EXTERNAL_")}
        self.env = {**inherited, "DEV_FLOW_PROJECTS": str(projects)}

    def git(self, *args):
        result = run(["git", "-C", str(self.repo), *args])
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def commit(self, path, message="change"):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{message} {time.time()}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def deploy(self, *args, env=None):
        return run(["python3", "-I", str(DEPLOY), *args], env=env or self.env)


class NeedsDeployTests(DeployTestBase):
    def needs(self, *extra):
        result = self.deploy("needs", str(self.repo), *extra)
        lines = result.stdout.splitlines()
        return result.returncode, [line for line in lines if line.startswith("TRIGGERED")], lines[-1:]

    def test_frontend_only_change_needs_no_deploy(self):
        self.commit("apps/frontend/app/page.tsx")
        code, triggered, last = self.needs()
        self.assertEqual(code, 3)
        self.assertEqual(triggered, ["TRIGGERED .gitea/workflows/frontend.yml no-deploy"])
        self.assertEqual(last, ["DEPLOY no"])

    def test_shared_package_change_triggers_both_and_needs_deploy(self):
        self.commit("packages/types/deep/nested/index.ts")
        code, triggered, last = self.needs()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(triggered), [
            "TRIGGERED .gitea/workflows/agent.yml deploy",
            "TRIGGERED .gitea/workflows/frontend.yml no-deploy",
        ])
        self.assertEqual(last, ["DEPLOY yes"])

    def test_paths_outside_every_filter_trigger_nothing(self):
        self.commit("docs/notes.md")
        self.commit("apps/admin/x.json")
        code, triggered, _ = self.needs()
        self.assertEqual((code, triggered), (3, []))

    def test_single_star_does_not_cross_directories(self):
        self.commit("config/app.json")
        self.assertEqual(self.needs()[1], [])
        self.commit("package.json")
        self.assertEqual(self.needs()[1], ["TRIGGERED .gitea/workflows/frontend.yml no-deploy"])

    def test_push_without_paths_triggers_on_any_change(self):
        (self.repo / ".gitea/workflows/agent.yml").write_text(
            "name: build-agent-server-dev-image\non:\n  push:\n    branches: [dev]\njobs: {}\n"
        )
        self.git("commit", "-qam", "no paths")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit("docs/notes.md")
        code, triggered, _ = self.needs()
        self.assertEqual((code, triggered), (0, ["TRIGGERED .gitea/workflows/agent.yml deploy"]))

    def test_base_limits_the_range(self):
        deployed = self.commit("apps/agent-server/a.ts")
        self.commit("apps/frontend/b.tsx")
        self.assertEqual(self.needs()[0], 0)
        self.assertEqual(self.needs("--base", deployed)[0], 3)


class FakeGitea:
    """按请求次数依次返回预设的提交状态，None 是一次 502；最后一个响应会一直重复。给的是字典时按提交返回，没列出的提交没有状态。"""

    def __init__(self, responses):
        self.responses = responses
        self.paths = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.paths.append(self.path)
                if isinstance(fake.responses, dict):
                    statuses = fake.responses.get(self.path.split("/commits/")[1].split("/")[0], [])
                else:
                    statuses = fake.responses[min(len(fake.paths), len(fake.responses)) - 1]
                body = json.dumps({"statuses": statuses}).encode()
                self.send_response(502 if statuses is None else 200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def api(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def status(context, state, seconds_ago=0):
    moment = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - seconds_ago))
    return {"context": context, "status": state, "updated_at": moment, "target_url": f"/runs/{context}"}


AGENT_JOB = "build-agent-server-dev-image / build_dev_image (push)"
FRONTEND_JOB = "build-dev-image / build_dev_image (push)"
FRONTEND_CHECK = "build-dev-image / type_check (push)"


class WaitDeployTests(DeployTestBase):
    def wait(self, responses, sha=None, **overrides):
        sha = sha or self.commit("apps/agent-server/a.ts")
        fake = FakeGitea(responses)
        self.addCleanup(fake.close)
        env = {
            **self.env,
            "DEV_FLOW_GITEA_API": fake.api,
            "DEV_FLOW_GITEA_ANONYMOUS": "1",
            "DEV_FLOW_POLL_SECONDS": "0.05",
            "DEV_FLOW_CALL_SECONDS": "5",
            **overrides,
        }
        started = time.time()
        result = self.deploy(
            "wait", str(self.repo), sha, ".gitea/workflows/agent.yml", ".gitea/workflows/frontend.yml", env=env,
        )
        return result, time.time() - started, fake, sha

    def test_waits_through_pending_then_settles(self):
        result, elapsed, fake, sha = self.wait([
            [],
            [status(AGENT_JOB, "pending"), status(FRONTEND_JOB, "pending")],
            [status(AGENT_JOB, "success"), status(FRONTEND_JOB, "success")],
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("DONE", result.stdout)
        # updated_at 只精确到秒，补等的时间在 1 到 2 秒之间。
        self.assertGreaterEqual(elapsed, 1.0)
        self.assertGreaterEqual(len(fake.paths), 3)
        self.assertIn(f"/repos/team/demo-app/commits/{sha}/status", fake.paths[0])

    def test_type_check_failure_does_not_block(self):
        result, _, _, _ = self.wait([[
            status(AGENT_JOB, "success", 600),
            status(FRONTEND_JOB, "success", 600),
            status(FRONTEND_CHECK, "failure", 600),
        ]])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_deploy_job_failure_stops(self):
        result, _, _, _ = self.wait([[status(AGENT_JOB, "failure"), status(FRONTEND_JOB, "pending")]])
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED .gitea/workflows/agent.yml failure", result.stdout)

    def serve_dev(self):
        """把当前提交放到远端的 dev 上，让 git fetch 从本地裸仓库取。返回要加的环境变量。"""
        remote = self.root / "remote.git"
        self.assertEqual(run(["git", "init", "-q", "--bare", str(remote)]).returncode, 0)
        self.git("push", "-q", str(remote), "HEAD:refs/heads/dev")
        self.git("remote", "set-url", "origin", "git@git.example.com:team/demo-app.git")
        ssh = self.root / "fake-ssh"
        ssh.write_text(f"#!/bin/sh\nexec git upload-pack '{remote}'\n")
        ssh.chmod(0o755)
        return {"GIT_SSH_COMMAND": str(ssh), "GIT_SSH_VARIANT": "simple"}

    def test_cancelled_pipeline_follows_the_newer_push(self):
        sha = self.commit("apps/agent-server/a.ts")
        newer = self.commit("apps/agent-server/b.ts")
        docs_only = self.commit("README.md")
        # 更新的推送又在构建了，不能把已经成功的结果顶掉。
        latest = self.commit("apps/agent-server/c.ts")
        env = self.serve_dev()
        result, _, fake, _ = self.wait({
            sha: [
                {**status(AGENT_JOB, "failure", 60), "description": "Has been cancelled"},
                status(FRONTEND_JOB, "success", 60),
            ],
            newer: [status(AGENT_JOB, "success", 60)],
            latest: [status(AGENT_JOB, "pending")],
        }, sha=sha, **env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"SUPERSEDED .gitea/workflows/agent.yml {sha[:12]} -> {newer[:12]}", result.stdout)
        self.assertTrue(any(docs_only in path for path in fake.paths))

    def test_cancelled_pipeline_without_newer_push_fails_after_a_while(self):
        sha = self.commit("apps/agent-server/a.ts")
        env = self.serve_dev()

        def cancelled(seconds_ago):
            return {sha: [
                {**status(AGENT_JOB, "failure", seconds_ago), "description": "Has been cancelled"},
                status(FRONTEND_JOB, "success", 60),
            ]}

        result, _, _, _ = self.wait(cancelled(0), sha=sha, DEV_FLOW_CALL_SECONDS="0.3", **env)
        self.assertEqual(result.returncode, 75, result.stdout + result.stderr)
        result, _, _, _ = self.wait(cancelled(600), sha=sha, **env)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAILED .gitea/workflows/agent.yml cancelled", result.stdout)

    def test_returns_keep_waiting_when_call_budget_runs_out(self):
        result, _, _, _ = self.wait([[status(AGENT_JOB, "pending"), status(FRONTEND_JOB, "pending")]],
                                    DEV_FLOW_CALL_SECONDS="0.3")
        self.assertEqual(result.returncode, 75)

    def test_gives_up_when_pipeline_never_appears(self):
        result, _, _, _ = self.wait([[status(FRONTEND_JOB, "pending")]], DEV_FLOW_START_SECONDS="0")
        self.assertEqual(result.returncode, 4)
        self.assertIn("GIVEUP .gitea/workflows/agent.yml", result.stdout)

    def test_gives_up_when_nothing_changes_for_too_long(self):
        stuck = [status(AGENT_JOB, "pending", 5), status(FRONTEND_JOB, "pending", 5)]
        result, _, _, _ = self.wait([stuck], DEV_FLOW_TOTAL_SECONDS="3")
        self.assertEqual(result.returncode, 4)

    def test_one_failed_request_is_not_a_timeout(self):
        # 提交早就过了总时限，只是这一次 Gitea 没应答。
        result, _, _, _ = self.wait([None, *self.built()], DEV_FLOW_TOTAL_SECONDS="0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WAITING Gitea 暂时没有响应", result.stdout)

    def test_rerun_counts_as_progress(self):
        # 主人在 Gitea 上重跑后状态刚变回 pending，即使提交是很久以前推的，也接着等。
        rerun = [status(AGENT_JOB, "pending", 0), status(FRONTEND_JOB, "success", 0)]
        result, _, _, _ = self.wait([rerun], DEV_FLOW_TOTAL_SECONDS="3", DEV_FLOW_CALL_SECONDS="0.3")
        self.assertEqual(result.returncode, 75)

    def serve_versions(self, live_commits, build_times):
        """假的测试环境：每次访问依次返回一个版本，None 是打不开；最后一个一直重复。返回要加的环境变量。"""
        hits = {"/app": 0, "/ready": 0}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                values = live_commits if self.path == "/app" else build_times
                value = values[min(hits[self.path], len(values) - 1)]
                hits[self.path] += 1
                body = f'<html data-dpl-id="{value}">' if self.path == "/app" else json.dumps({"buildTime": value})
                self.send_response(503 if value is None else 200)
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        project = json.loads(json.dumps(PROJECTS["demo-app"]))
        project["devUrls"] = {"site": f"http://127.0.0.1:{server.server_address[1]}"}
        project["pipelines"][0]["liveVersion"] = {"kind": "buildTime", "site": "site", "path": "/ready"}
        project["pipelines"][1]["liveVersion"] = {"kind": "commit", "site": "site", "path": "/app"}
        path = self.root / "projects-live.json"
        path.write_text(json.dumps({"demo-app": project}))
        return {"DEV_FLOW_PROJECTS": str(path)}

    def built(self, seconds_ago=60):
        return [[
            {**status(AGENT_JOB, "success", seconds_ago), "description": "Successful in 1m30s"},
            status(FRONTEND_JOB, "success", seconds_ago),
        ]]

    @staticmethod
    def utc(seconds_ago):
        return time.strftime("%Y-%m-%dT%H:%M:%S.123Z", time.gmtime(time.time() - seconds_ago))

    def test_keeps_waiting_until_the_environment_runs_the_new_version(self):
        old = self.git("rev-parse", "HEAD")
        sha = self.commit("apps/agent-server/a.ts")
        # 前端第三次才换上；agent-server 的镜像在流水线开始之后构建，一开始就是新的。
        env = self.serve_versions([old, old, sha], [self.utc(100)])
        result, _, _, _ = self.wait(self.built(), sha=sha, **env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"WAITING 构建成功了，环境还没有换上：.gitea/workflows/frontend.yml（现在是 {old[:12]}）", result.stdout)
        self.assertNotIn("UNVERIFIED", result.stdout)

    def test_environment_running_a_later_commit_counts_as_new(self):
        sha = self.commit("apps/agent-server/a.ts")
        later = self.commit("apps/frontend/b.tsx")
        result, _, _, _ = self.wait(self.built(), sha=sha, **self.serve_versions([later], [self.utc(100)]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_reports_an_environment_that_never_gets_the_new_version(self):
        sha = self.commit("apps/agent-server/a.ts")
        for build_time, detail in ((self.utc(3600), "现在的镜像是"), (None, "打不开 http://127.0.0.1")):
            env = self.serve_versions([sha], [build_time])
            result, _, _, _ = self.wait(self.built(), sha=sha, DEV_FLOW_VERIFY_SECONDS="10", **env)
            self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
            self.assertIn(f"STALE .gitea/workflows/agent.yml（{detail}", result.stdout)

    def test_unverifiable_version_is_said_out_loud(self):
        result, _, _, _ = self.wait(self.built())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UNVERIFIED .gitea/workflows/agent.yml", result.stdout)

    def serve_control(self, reply):
        """假的运行时：收一条指令，回 reply。返回它给外部会话的事件文件路径和收到的指令。"""
        # macOS 的套接字路径最长 104 个字符，临时目录太深。
        folder = tempfile.TemporaryDirectory(prefix="df-", dir="/tmp")
        self.addCleanup(folder.cleanup)
        events, received = f"{folder.name}/external/events/demo.jsonl", []
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(f"{folder.name}/control.sock")
        server.listen(1)
        self.addCleanup(server.close)

        def serve():
            client, _ = server.accept()
            with client:
                received.append(json.loads(client.makefile("r").readline()))
                client.sendall((json.dumps({"id": 1, **reply}) + "\n").encode())

        threading.Thread(target=serve, daemon=True).start()
        return events, received

    def test_hands_the_wait_to_the_runtime_inside_an_external_session(self):
        events, received = self.serve_control({"ok": True, "result": {"ok": True, "text": "已登记"}})
        result, _, fake, sha = self.wait([[]], PA_EXTERNAL_SESSION="demo", PA_EXTERNAL_EVENTS=events)
        self.assertEqual(result.returncode, 76, result.stdout + result.stderr)
        self.assertEqual(fake.paths, [])
        self.assertEqual(received[0]["name"], "external.wait")
        self.assertEqual(received[0]["params"]["session"], "demo")
        *look_args, since = received[0]["params"]["args"][1:]
        self.assertEqual(look_args, [sha, ".gitea/workflows/agent.yml", ".gitea/workflows/frontend.yml", "--since"])
        self.assertAlmostEqual(float(since), time.time(), delta=30)

    def test_waits_locally_when_the_runtime_does_not_take_it(self):
        # 旧版本的运行时不认识这条指令；没在跑时套接字连不上。
        old_runtime, _ = self.serve_control({"ok": False, "error": "没有这个指令"})
        for events in (old_runtime, "/tmp/df-no-such/external/events/demo.jsonl"):
            result, _, _, _ = self.wait(self.built(), PA_EXTERNAL_SESSION="demo", PA_EXTERNAL_EVENTS=events)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("LOCAL 没有交给运行时等", result.stdout)

    def test_look_answers_once_with_json(self):
        sha = self.commit("apps/agent-server/a.ts")
        for responses, extra, state, text in (
            ([[status(AGENT_JOB, "pending")]], [], "waiting", "WAITING"),
            (self.built(), [], "finished", "退出码 0"),
            ([[]], [], "finished", "退出码 4"),
            # 提交是早就写好的，刚刚才推上去。
            ([[]], ["--since", str(time.time() + 60)], "waiting", "WAITING"),
        ):
            fake = FakeGitea(responses)
            self.addCleanup(fake.close)
            env = {
                **self.env, "DEV_FLOW_GITEA_API": fake.api, "DEV_FLOW_GITEA_ANONYMOUS": "1", "DEV_FLOW_START_SECONDS": "0",
            }
            result = self.deploy("look", str(self.repo), sha, ".gitea/workflows/agent.yml", *extra, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            answer = json.loads(result.stdout)
            self.assertEqual(answer["state"], state)
            self.assertIn(text, answer["text"])


class LaneRunTests(unittest.TestCase):
    def test_run_renders_given_template_without_loading_a_skill(self):
        with tempfile.TemporaryDirectory(prefix="lane-run-") as name:
            workdir = Path(name)
            (workdir / "repo.txt").write_text("/some/repo\n")
            template = workdir / "tpl.md"
            template.write_text("审 {{WORKDIR}}/spec.md，仓库 {{REPO}}，我是 {{AGENT}}\n")
            result = run(["bash", str(LANE), "claude", "run", "review-claude-x", str(template), str(workdir)])
            self.assertEqual(result.returncode, 0, result.stderr)
            prompt = workdir / "prompts/review-claude-x.md"
            kind, printed = result.stdout.strip().split(" ", 1)
            self.assertEqual((kind, Path(printed).resolve()), ("PROMPT", prompt.resolve()))
            rendered = prompt.read_text()
            self.assertEqual(rendered.replace(str(workdir.resolve()), "W").replace(str(workdir), "W"),
                             "审 W/spec.md，仓库 /some/repo，我是 claude\n")
            bad = run(["bash", str(LANE), "claude", "run", "a/b", str(template), str(workdir)])
            self.assertEqual(bad.returncode, 2)


# 假的 pi、agy：第 n 次被调用时照 replies.json 的第 n 项回答，提示词记进 asked.txt。
FAKE_AGENT = """#!/usr/bin/env python3
import json, pathlib, sys, time
here = pathlib.Path(__file__).parent
asked = here / "asked.txt"
count = len(asked.read_text().splitlines()) if asked.exists() else 0
text = " ".join(sys.argv[1:])
with asked.open("a") as log:
    log.write(("连通测试" if "只回复 OK" in text else "审查") + "\\n")
reply = json.loads((here / "replies.json").read_text())[count]
time.sleep(reply.get("sleep", 0))
sys.stdout.write(reply.get("out", ""))
sys.stderr.write(reply.get("err", ""))
sys.exit(reply.get("code", 0))
"""
OK = {"out": "OK"}
FOUND = '{"findings":[{"title":"问题"}]}'


class LaneAgentTests(unittest.TestCase):
    def lane(self, agent, replies, **env):
        with tempfile.TemporaryDirectory(prefix="lane-agent-") as name:
            root = Path(name)
            for fake in ("pi", "agy"):
                (root / fake).write_text(FAKE_AGENT)
                (root / fake).chmod(0o755)
            (root / "replies.json").write_text(json.dumps(replies))
            (root / "repo.txt").write_text(f"{root}\n")
            (root / "tpl.md").write_text("审一审\n")
            result = run(
                ["bash", str(LANE), agent, "run", "review-x", str(root / "tpl.md"), str(root)],
                env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}", **env},
            )
            return result.returncode, result.stdout, (root / "asked.txt").read_text().split(), (root / "out/review-x.json").read_text()

    def test_unreachable_service_is_reported_without_running_the_review(self):
        # 卡着不回的只试一次；马上报错的再试一次。
        for replies, probe_timeout, asked, status in (
            ([{"sleep": 30}], "5", 1, 124),
            ([{"err": "Connection error.", "code": 1}] * 2, "20", 2, 1),
        ):
            code, printed, calls, _ = self.lane("pi", replies, CROSS_REVIEW_PROBE_TIMEOUT=probe_timeout)
            self.assertEqual((code, calls), (5, ["连通测试"] * asked), printed)
            self.assertIn("UNAVAILABLE review-x", printed)
            self.assertIn(f"exit={status}", printed)
        code, _, calls, _ = self.lane("pi", [{"code": 1}, OK, {"out": FOUND}])
        self.assertEqual((code, calls), (0, ["连通测试", "连通测试", "审查"]))

    def test_quota_is_waited_for_only_when_it_resets_soon(self):
        def quota(left):
            return {"err": f"error: Individual quota reached. Resets in {left}.", "code": 3}

        code, printed, calls, out = self.lane("agy", [OK, quota("0m1s"), OK, {"out": FOUND}])
        self.assertEqual((code, calls), (0, ["连通测试", "审查"] * 2), printed)
        self.assertEqual(out, FOUND)
        code, printed, calls, _ = self.lane("agy", [quota("1h2m3s")])
        self.assertEqual((code, calls), (5, ["连通测试"]), printed)

    def test_failed_review_can_be_rerun_and_leaves_no_result(self):
        code, printed, _, out = self.lane("pi", [OK, {"err": "Connection error.", "code": 1}])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("FAILED review-x exit=1", printed)
        code, _, _, _ = self.lane("agy", [OK, {"err": "Verification Required https://accounts.google.com/x", "code": 3}])
        self.assertEqual(code, 3)

    def test_output_is_reduced_to_the_json_or_rejected(self):
        code, _, _, out = self.lane("pi", [OK, {"out": f"审完了，改动 {{很小}}：\n```json\n{FOUND}\n```"}])
        self.assertEqual((code, json.loads(out)), (0, json.loads(FOUND)))
        code, _, _, out = self.lane("pi", [OK, {"out": FOUND + '\n没有问题时才输出 {"findings":[]}'}])
        self.assertEqual((code, json.loads(out)), (0, json.loads(FOUND)))
        # 第二个的正文里引用了空结果，不能把它当成这次的结果。
        for broken in (FOUND[:-3], '{"findings":[{"title":"输出 {"findings":[]} 时会丢"}]}', "没有问题"):
            code, printed, _, out = self.lane("pi", [OK, {"out": broken}])
            self.assertEqual((code, out), (4, broken))
            self.assertIn("BAD_OUTPUT review-x", printed)


if __name__ == "__main__":
    unittest.main()
