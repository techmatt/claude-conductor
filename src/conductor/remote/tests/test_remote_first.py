"""Remote first under load (181; `docs/remote-placement.md`): while the main box is loaded and
a worker will take a job, the main box takes none of its free shards, a second job's included;
each report carries the remote/local split."""

import json

from conductor import daemon_merge
from conductor.remote import record
from conductor.remote.board import Board, write_who

HIGH = {"cpu": 92, "top": [], "text": "CPU 92%", "high": {"since": "x", "free": 1.0}}


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _board(tmp_path, main_slots=6):
    clock = Clock()
    return Board(tmp_path, fresh_seconds=30, native_argv=["sim"], clock=clock, main_slots=main_slots), clock


def _job(b, n=4):
    jid = b.add_job("k1", "fp", [], [(i * 2, 2) for i in range(n)], ".")
    b.set_bundle("k1", "ready", wasm="wfp")
    return jid


def _tab(b, wid="bl", cores_=2):
    return b.hello(wid, "browser", cores_, "Work laptop", hw=8)


def _claims(b, jid) -> list[int]:
    got = []
    while "shard" in (c := b.claim(jid)):
        got.append(c["shard"])
    return got


def test_a_loaded_box_puts_no_shard_of_two_jobs_on_the_main_box_while_a_worker_is_joined(tmp_path):
    b, clock = _board(tmp_path)
    b.load = HIGH
    j1, j2 = _job(b), _job(b)
    for j in (j1, j2):
        b.jobs[j].rates.update({"main": 1_000, "bl": 50_000})   # the main box measured far faster
    _tab(b)
    assert b.claim(j1) == {"wait": True}                # gate pending: the shards still wait for it
    assert b.poll("bl")["task"] == "gate"
    assert b.gate("bl", "k1", "wfp")
    ran = []
    for _ in range(4):                                  # the laptop's 2 cores work through both jobs
        assert all("shard" not in b.claim(j) for j in (j1, j2))   # never a shard on the main box
        for _ in range(2):
            t = b.poll("bl")
            ran.append((t["job"], t["shard"]))
        for job, shard in ran[-2:]:
            assert b.result("bl", job, shard, True, b"x\n", ms=1000)
        _tab(b)
    assert sorted(ran) == sorted([(j, s) for j in (j1, j2) for s in range(4)])
    assert b.jobs[j1].complete and b.jobs[j2].complete


def test_the_main_box_takes_the_shards_once_the_worker_is_gone_or_the_load_clears(tmp_path):
    b, clock = _board(tmp_path)
    b.load = HIGH
    jid = _job(b)
    _tab(b)
    assert b.claim(jid) == {"wait": True}
    clock.t += 31                                       # not heard from: gone
    assert _claims(b, jid) == [0, 1, 2, 3]
    b2, _ = _board(tmp_path / "b2")
    b2.load = HIGH
    jid = _job(b2)
    _tab(b2)
    assert b2.claim(jid) == {"wait": True}
    b2.load = {**HIGH, "high": None}                    # the stretch ended: the deal as before
    assert "shard" in b2.claim(jid)


def test_a_worker_that_cannot_take_the_job_leaves_it_to_the_main_box_under_load(tmp_path):
    b, _ = _board(tmp_path)
    b.load = HIGH
    jid = _job(b)
    _tab(b)
    assert b.poll("bl")["task"] == "gate"
    assert not b.gate("bl", "k1", "wrong")              # failed its gate: it will never serve this key
    assert "shard" in b.claim(jid)
    b2, _ = _board(tmp_path / "b2")
    b2.load = HIGH
    jid = b2.add_job("k1", "fp", [], [(0, 2)], ".", native_only=True)   # no browser takes it
    _tab(b2)
    assert "shard" in b2.claim(jid)


def test_under_load_a_stalled_worker_is_still_copied_but_the_tail_race_is_not(tmp_path):
    b, clock = _board(tmp_path)
    b.load = HIGH
    jid = _job(b, n=2)
    b.jobs[jid].rates.update({"main": 45_000, "bl": 40_000})   # 90 s a shard here, 80 s on the laptop
    _tab(b)
    assert b.poll("bl")["task"] == "gate" and b.gate("bl", "k1", "wfp")
    assert [b.poll("bl")["shard"] for _ in range(2)] == [0, 1]
    clock.t += 10
    _tab(b)
    b.jobs[jid].rates["bl"] = 200_000                   # 400 s a shard now: unloaded, the tail would copy
    assert b.claim(jid) == {"wait": True}
    clock.t += 601                                      # past 1.5 times its 400 s: stalled
    _tab(b)
    b.renew("bl", [[jid, 0], [jid, 1]])
    assert b.claim(jid)["rerun"]


def test_the_split_counts_kept_shards_by_who_ran_them_and_whole_local_runs(tmp_path):
    for jid, item, who in (("j1", "code/001_a", ["bl", "bl", "main"]), ("j2", "code/001_a", ["bl"]),
                           ("j3", "code/002_b", ["main"])):
        folder = tmp_path / "jobs" / jid
        (folder / "shards").mkdir(parents=True)
        record.start(folder, item=item)
        for i, w in enumerate(who):
            out = record.shard_path(folder, i * 10)
            out.write_bytes(b"x\n")
            write_who(out, {"worker": w})
    (record.shard_path(tmp_path / "jobs" / "j2", 99)).write_bytes(b"y\n")   # no note: run here after the broker went
    record.note_local(tmp_path, "code/001_a", 0, 5)
    record.note_local(tmp_path, "", 0, 5)                                    # no item: not noted
    s = record.split(tmp_path, "code/001_a")
    assert s == {"remote": 3, "local": 3, "jobs": 2, "whole": 1}
    assert record.split_text(s) == "3 remote, 3 local shards (2 jobs; 1 run whole on the main box)"
    assert record.split(tmp_path, "code/003_c") is None
    assert len((tmp_path / record.LOCAL_RUNS).read_text().splitlines()) == 1


def test_the_report_header_gets_the_farm_line(tmp_path):
    control = tmp_path / "ctl"
    folder = control / ".conductor" / "remote" / "jobs" / "j1"
    (folder / "shards").mkdir(parents=True)
    record.start(folder, item="code/001_a")
    write_who(record.shard_path(folder, 0), {"worker": "bl"})
    record.shard_path(folder, 0).write_bytes(b"x\n")
    text = daemon_merge.farm_split(control, "code/001_a")
    assert text == "1 remote, 0 local shards (1 job)"
    report = tmp_path / "r.md"
    report.write_text("status: done\nblocks: none\ncarry: none\nslow: none\n\nBody: here\n", encoding="utf-8")
    assert daemon_merge.stamp_header(report, daemon_merge.FARM_KEY, text)
    assert daemon_merge.stamp_header(report, daemon_merge.FARM_KEY, text)   # replaced, not doubled
    lines = report.read_text(encoding="utf-8").splitlines()
    assert lines[4] == "farm: 1 remote, 0 local shards (1 job)" and lines.count(lines[4]) == 1
    assert json.loads((folder / "job.json").read_text())["item"] == "code/001_a"
