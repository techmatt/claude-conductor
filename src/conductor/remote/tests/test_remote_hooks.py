"""The two hooks, and containment: without both opt-ins nothing changes (no broker, no
port, no build; preamble, environment, inbox and digest the same text)."""

import json
import os
import re
import shutil
import subprocess
import time

import psutil
import pytest

from conductor import executor, procs, remote
from conductor.remote import settings

from .conftest import remote_section

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TIME = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+(?:[+-]\d\d:?\d\d|Z)?|\b\d{1,2}:\d\d(?::\d\d)?\s?(?:am|pm)\b", re.I)


@pytest.fixture
def launches(monkeypatch):
    """Each executor launch: its extra environment and the prompt it was sent."""
    seen = []
    real = procs.spawn

    def spawn(cmd, cwd, stdin, stdout, stderr, env=None):
        seen.append({"env": dict(env or {}), "prompt": stdin.read_text(encoding="utf-8")})
        return real(cmd, cwd, stdin, stdout, stderr, env=env)
    monkeypatch.setattr(procs, "spawn", spawn)
    return seen


@pytest.fixture
def no_broker(monkeypatch):
    started = []
    monkeypatch.setattr(procs, "spawn_detached", lambda *a, **k: started.append(a) or procs.Detached(0, None))
    return started


def norm(text: str, p) -> str:
    for root in (str(p.root), p.root.as_posix(), str(p.root).replace("\\", "\\\\")):
        text = text.replace(root, "<ROOT>")
    text = re.sub(r"^- memory .*$", "- memory <M>", text, flags=re.M)      # the box's live reading
    return re.sub(r"\b[0-9a-f]{7,40}\b", "<SHA>", TIME.sub("<T>", UUID.sub("<ID>", text)))


def run_one(p, launches, **meta) -> dict:
    p.queue("001_job", "FAKE note hi", **meta)
    p.tick_until(lambda: p.d.log.last("finish", item="code/001_job"))
    p.d.write_inbox(force=True)
    p.d._session("start", "signals/s")
    port = str(p.d.log.last("start", item="code/001_job").detail["port"])
    got = launches[-1]
    env = {k: (v if k != "CONDUCTOR_PORT" else "<PORT>") for k, v in got["env"].items()}
    return {"env": env, "prompt": norm(got["prompt"].replace(port, "<PORT>"), p),
            "inbox": norm((p.control / "inbox.md").read_text(encoding="utf-8"), p),
            "digest": norm((p.control / "session.md").read_text(encoding="utf-8"), p)}


@pytest.mark.slow
def test_without_both_opt_ins_nothing_changes(project, launches, no_broker):
    plain, flagged = project("plain"), project("flagged")
    base = run_one(plain, launches)
    assert base["env"] == {"CONDUCTOR_PORT": "<PORT>", **executor.SUBAGENT_ENV}   # 188
    flagged.queue("001_job", "FAKE note hi", remote="true")             # the item opts in, the project not:
    flagged.tick_until(lambda: flagged.d.log.last("hold", item="code/001_job"))   # it holds (160)
    assert not no_broker
    configured = project("configured", remote_section())                # the project opts in, the item not
    assert len(no_broker) == 1                                           # (its broker, stood in)
    got = run_one(configured, launches)
    # 184: the only change is a `farm-seeds` stub first on PATH that says it has no farm.
    path_key = next(k for k in got["env"] if k.upper() == "PATH")
    stub = configured.control / ".conductor" / "remote" / "nofarm"
    assert got["env"].pop(path_key).split(os.pathsep)[0] == str(stub)
    assert got == base
    for p in (plain, flagged):                                           # no broker, build or state at all
        assert not (p.control / ".conductor" / "remote").exists()
        assert not (p.control / ".conductor" / "now").exists()
    assert not (configured.control / ".conductor" / "remote" / "bundles").exists()   # no build either


def test_no_section_means_no_broker_no_port_no_files(project, no_broker, tmp_path):
    p = project("plain")
    assert not no_broker
    assert not (p.control / ".conductor" / "remote").exists()
    assert not (p.control / ".conductor" / "now").exists()
    prompt = tmp_path / "prompt.md"
    prompt.write_text("body\n", encoding="utf-8")
    assert remote.item_launch(p.control, prompt) == {}
    assert prompt.read_text(encoding="utf-8") == "body\n"
    assert not (p.control / ".conductor" / "remote").exists()


@pytest.mark.slow
def test_a_remote_item_gets_farm_seeds_on_its_path(project, launches, no_broker):
    p = project("on", remote_section())
    p.queue("001_job", "FAKE note hi", remote="true")
    p.tick_until(lambda: p.d.log.last("finish", item="code/001_job"))
    env, prompt = launches[-1]["env"], launches[-1]["prompt"]
    bin_dir = p.control / ".conductor" / "remote" / "bin"
    path_key = next(k for k in env if k.upper() == "PATH")
    assert env[path_key].split(os.pathsep)[0] == str(bin_dir)
    assert env[settings.CONTROL_VAR] == str(p.control)
    assert env[settings.ITEM_VAR] == "code/001_job"           # the worker page names the item
    assert "Its last stderr line says where\nthe shards ran; its first, the commit the native exe is built from. Commit before you farm" in prompt
    assert "To stop a run, `farm-seeds --cancel`" in prompt                     # 114
    assert "a slower run, not a failure." in prompt                              # 126: no exit 3 any more
    assert "writes nothing in the control folder.\n" in prompt                   # 160: workers are Matt's
    assert "No remote worker had joined at launch" in prompt                     # 184: told
    assert "design: true" not in prompt[prompt.index("## Remote workers"):]      # 200: a notice, never a question
    assert "`farm-seeds <first seed> <count> <out file> [args…]`" in prompt
    # The command on that PATH works: no broker answers, so it runs locally.
    exe = shutil.which(settings.COMMAND, path=env[path_key])
    out = p.root / "seeds.txt"
    done = subprocess.run([exe, "0", "30", str(out)], cwd=p.repo, env={**os.environ, **env}, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert out.read_text(encoding="utf-8").count("\n") == 30
    assert "running locally" in done.stderr


@pytest.mark.slow
def test_the_daemon_starts_one_broker_and_keeps_it_across_a_restart(project):
    p = project("live", remote_section())
    info_path = p.control / ".conductor" / "remote" / "broker.json"
    try:
        end = time.time() + 30
        info = {}
        while "local" not in info and time.time() < end:      # its pid at once, its address once it serves
            time.sleep(0.1)
            try:
                info = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        assert psutil.pid_exists(info["pid"])
        from conductor.remote.client import Broker
        assert Broker(settings.load(p.control).link(info["local"])).call("status", {})["live"] == 0
        remote.start_broker(p.control, lambda n: pytest.fail(n))          # same settings: kept
        assert json.loads(info_path.read_text(encoding="utf-8"))["pid"] == info["pid"]
        toml = p.control / "conductor.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace("shard_seeds = 10", "shard_seeds = 11"),
                        encoding="utf-8")
        remote.start_broker(p.control, lambda n: pytest.fail(n))          # other settings: replaced
        end = time.time() + 30
        while time.time() < end:
            try:
                if json.loads(info_path.read_text(encoding="utf-8"))["pid"] != info["pid"]:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        new = json.loads(info_path.read_text(encoding="utf-8"))["pid"]
        assert new != info["pid"] and not psutil.pid_exists(info["pid"])
    finally:
        for proc in psutil.process_iter(["cmdline"]):
            if str(p.control) in " ".join(proc.info["cmdline"] or []) and proc.pid != os.getpid():
                try:
                    proc.kill()
                except psutil.Error:
                    pass


def test_a_bad_section_warns_and_starts_nothing(project, no_broker):
    p = project("bad", "\n[remote]\nnative = [\"x\"]\nfingerprint = [\"y\"]\n")
    assert not no_broker
    warn = p.d.log.last("warning")
    assert warn and "remote workers off" in warn.detail["note"] and "{out}" in warn.detail["note"]
    q = project("quote", "\n[remote]\nnative = \"sim 'x\"\nfingerprint = [\"y\"]\n")   # shlex can't split it
    assert "No closing quotation" in q.d.log.last("warning").detail["note"]
    assert remote.item_launch(q.control, q.root / "nothing.md") == {}


def test_a_hook_that_breaks_never_stops_the_daemon(project, monkeypatch):
    from conductor.remote import settings as s

    def boom(control):
        raise RuntimeError("boom")
    monkeypatch.setattr(s, "load", boom)
    p = project("boom")
    assert "boom" in p.d.log.last("warning").detail["note"]
    assert remote.item_launch(p.control, p.root / "x.md") == {}


def test_the_now_line_shows_only_while_fresh(project):
    from conductor import inbox
    p = project("now")
    line = p.control / ".conductor" / "now" / "remote.line"
    line.parent.mkdir(parents=True)
    line.write_text("remote workers: 1 connected (1 browser), 7 cores\n", encoding="utf-8")
    assert inbox.now_files(p.d.cfg) == ["remote workers: 1 connected (1 browser), 7 cores"]
    old = time.time() - 60
    os.utime(line, (old, old))
    assert inbox.now_files(p.d.cfg) == []


OLD_TOKEN = "tracked_token_24_chars-x"


def test_a_token_in_the_tracked_config_is_replaced_and_taken_out(project, no_broker):
    """204: it printed in every read of conductor.toml."""
    section = remote_section(token=f'"{OLD_TOKEN}"')
    p = project("retire", section)                     # its start took a new token and asked for the line's removal
    r = settings.load(p.control)
    new = r.secret()
    assert len(new) == len(OLD_TOKEN) == 24 and new != OLD_TOKEN
    p.tick_until(lambda: p.d.log.last("config_reload"))
    toml = (p.control / "conductor.toml").read_text(encoding="utf-8")
    assert OLD_TOKEN not in toml and "token" not in toml and settings.load(p.control).native == r.native
    assert "remote: the worker token out of the tracked config" in subprocess.run(
        ["git", "-C", str(p.control), "log", "-1", "--format=%s"], capture_output=True, text=True).stdout
    remote.start_broker(p.control, lambda n: None)                       # done: no second request, the same token
    assert not list((p.control / "requests").glob("*")) and settings.load(p.control).secret() == new


@pytest.mark.slow
def test_no_file_event_or_read_shows_the_token_and_a_worker_joins_by_its_link(project, tmp_path):
    from conductor import planner_mcp
    from conductor.remote.client import Broker
    p = project("hidden", remote_section())            # a real broker
    try:
        r = settings.load(p.control)
        p.tick_until(lambda: (r.state / "status.json").is_file())
        token = r.secret()
        status = json.loads((r.state / "status.json").read_text(encoding="utf-8"))
        assert settings.HIDDEN in status["url"]
        link = Broker(r.link(json.loads((r.state / "broker.json").read_text(encoding="utf-8"))["local"]))
        link.call("hello", {"worker": "w1", "kind": "browser", "cores": 2, "label": "laptop"})
        link.call("hello", {"worker": "w1", "kind": "browser", "cores": 2, "label": "laptop", "clock": 0,
                            "log": [[0, "page", f"import failed: http://box/w/{token}/bundle/x.js"]]})
        alone = str(remote.alone_news(p.control, {"code/001_x": True}))
        seen = [f for f in p.control.rglob("*") if f.is_file() and f.name != "token" and ".git" not in f.parts
                and token.encode() in f.read_bytes()]
        assert seen == [] and token not in alone
    finally:
        for proc in psutil.process_iter(["cmdline"]):
            if "conductor.remote.broker" in (cmd := " ".join(proc.info["cmdline"] or [])) and str(p.control) in cmd:
                proc.kill()
    old = f'token = "{token}" and http://box:8770/w/{token}/ and token = "short"'
    assert planner_mcp.hide_token(old) == \
        'token = "<token hidden>" and http://box:8770/w/<token hidden>/ and token = "short"'


@pytest.mark.slow
def test_a_remote_item_holds_until_its_project_has_remote(project, no_broker, launches):
    """160 (helium-hustle 184): `remote: true` before `[remote]` held nothing and ran locally."""
    p = project("later")
    p.queue("001_job", "FAKE note hi", remote="true")
    p.tick_until(lambda: p.d.log.last("hold", item="code/001_job"))
    reason = p.d.log.last("hold", item="code/001_job").detail["reason"]
    assert reason.startswith("remote: true, but conductor.toml has no [remote] section")
    assert not launches and "no [remote] section" in (p.control / "inbox.md").read_text(encoding="utf-8")
    toml = p.control / "conductor.toml"                                  # what the planner's request lands
    toml.write_text(toml.read_text(encoding="utf-8") + remote_section(), encoding="utf-8", newline="\n")
    subprocess.run(["git", "-C", str(p.control), "commit", "-qam", "add [remote]"], check=True)
    remote._watch[str(p.control)] = (0.0, True)                          # its broker check is due now
    p.tick_until(lambda: p.d.log.last("finish", item="code/001_job"))
    assert launches[-1]["env"].get(settings.CONTROL_VAR) == str(p.control)   # it farmed
    assert "token" not in toml.read_text(encoding="utf-8")


def test_a_broker_that_died_is_started_again_with_one_warning(project, no_broker):
    p = project("keep", remote_section())
    assert len(no_broker) == 1
    warns: list[str] = []
    remote._watch[str(p.control)] = (0.0, True)
    remote.keep_broker(p.control, warns.append)                          # the stand-in's pid isn't a broker
    assert len(no_broker) == 2 and len(warns) == 1 and "started it again" in warns[0]
    remote._watch[str(p.control)] = (0.0, remote._watch[str(p.control)][1])
    remote.keep_broker(p.control, warns.append)                          # it never came up: no new warning
    assert len(no_broker) == 3 and len(warns) == 1
    remote.keep_broker(p.control, warns.append)                          # not due yet
    assert len(no_broker) == 3
