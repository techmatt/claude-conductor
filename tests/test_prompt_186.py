"""186: where a run's dollars went (tokens by part, subagents' share), the yield of the
safety work (`findings:`, `Diff review:`), and conductor's own prompts' cost (docs/stats.md)."""

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

from conductor import report_header, spend, stats

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import prompts  # noqa: E402

# helium-hustle 393's result, Dec 17: Fable led, an Opus Explore subagent ran beside it.
H393 = {
    "total_cost_usd": 18.0894094,
    "usage": {"input_tokens": 240, "output_tokens": 91536, "cache_read_input_tokens": 28700024,
              "cache_creation_input_tokens": 337164,
              "cache_creation": {"ephemeral_1h_input_tokens": 337164, "ephemeral_5m_input_tokens": 0}},
    "modelUsage": {
        "claude-fable-5-2": {"inputTokens": 240, "outputTokens": 91536, "cacheReadInputTokens": 28700024,
                             "cacheCreationInputTokens": 337164, "cacheCreationEphemeral5mInputTokens": 0,
                             "cacheCreationEphemeral1hInputTokens": 337164, "costUSD": 14.7979888},
        "claude-opus-5-5": {"inputTokens": 116, "outputTokens": 32501, "cacheReadInputTokens": 8100308,
                            "cacheCreationInputTokens": 204175, "cacheCreationEphemeral5mInputTokens": 204175,
                            "cacheCreationEphemeral1hInputTokens": 0, "costUSD": 3.2914206}},
}


def test_a_real_result_splits_into_parts_that_sum_to_its_cost():
    b = spend.breakdown(H393, "claude-fable-5-2")
    assert sum(b["usd"].values()) == pytest.approx(18.0894094, abs=1e-3)
    assert b["usd"]["cache_read"] == pytest.approx(5.7400048 + 1.6200616, abs=1e-3)
    assert b["sub_usd"] == pytest.approx(3.2914206, abs=1e-3)       # the Opus subagent
    assert b["tokens"]["cache_write"] == 337164 + 204175 and "unpriced_usd" not in b
    half = spend.breakdown(H393, "claude-fable-5-2", own=9.0447047)  # a fork's own share
    assert sum(half["usd"].values()) == pytest.approx(9.0447, abs=1e-3)


def test_a_model_without_prices_is_left_unsplit_and_no_model_usage_is_unrecorded():
    r = json.loads(json.dumps(H393))
    r["modelUsage"]["claude-new-6"] = r["modelUsage"].pop("claude-opus-5-5")
    b = spend.breakdown(r, "claude-fable-5-2")
    assert b["unpriced_usd"] == pytest.approx(3.2914, abs=1e-3)
    assert spend.breakdown({"total_cost_usd": 1.0}, None) is None


def test_a_transcript_is_priced_once_per_message_from_a_time(tmp_path):
    main = tmp_path / "s1.jsonl"
    u = {"input_tokens": 10, "output_tokens": 1000, "cache_read_input_tokens": 100_000,
         "cache_creation_input_tokens": 1000, "cache_creation": {"ephemeral_1h_input_tokens": 1000}}

    def line(mid, ts, model="claude-opus-5-5"):
        return json.dumps({"type": "assistant", "timestamp": ts,
                           "message": {"id": mid, "model": model, "usage": u}}) + "\n"
    main.write_text(line("m0", "2026-12-17T10:00:00Z") + line("m1", "2026-12-17T12:00:00Z")
                    + line("m1", "2026-12-17T12:00:01Z"), encoding="utf-8")       # m1: two blocks, one message
    wf = tmp_path / "s1" / "subagents" / "workflows" / "wf_1"
    wf.mkdir(parents=True)
    (wf / "agent-a.jsonl").write_text(line("m2", "2026-12-17T12:05:00Z", "claude-mystery"), encoding="utf-8")
    one = (10 * 4 + 1000 * 20 + 100_000 * 0.2 + 1000 * 8) / 1e6
    since = datetime.fromisoformat("2026-12-17T11:00:00+00:00")
    assert spend.transcript_cost(spend.transcript_files(main), since) == (round(one, 4), ["claude-mystery"])
    assert spend.transcript_cost([main])[0] == round(2 * one, 4)


def test_report_counts_read_the_findings_header_and_the_diff_review_line(tmp_path):
    rep = tmp_path / "r.md"
    rep.write_text("status: done\nblocks: none\ncarry: none\nfindings: 7 found, 4 fixed (3 deferred)\n\n"
                   "# x\n\nfindings: 99 found, 99 fixed\n**Diff review:** 2 found, 1 fixed, 1 rejected (style)\n",
                   encoding="utf-8")
    assert report_header.counts(rep) == {"findings": [7, 4], "diff_review": [2, 1, 1]}
    rep.write_text("status: done\n\nDiff review: none\n", encoding="utf-8")
    assert report_header.counts(rep) == {}


OPUS_USAGE = {"usage": {"input_tokens": 100, "output_tokens": 10_000, "cache_read_input_tokens": 1_000_000,
                        "cache_creation_input_tokens": 50_000},
              "modelUsage": {"claude-opus-5-5": {"inputTokens": 200, "outputTokens": 20_000,
                                                 "cacheReadInputTokens": 2_000_000, "cacheCreationInputTokens": 100_000,
                                                 "costUSD": 1.3008}}}


@pytest.mark.slow
def test_a_finish_records_its_spend_and_counts_and_stats_shows_them(env):
    env.queue("001_bug_hunt", "FAKE cost 1.3008\nFAKE usage " + json.dumps(OPUS_USAGE)
              + "\nFAKE header status: done\\nblocks: none\\ncarry: none\\nfindings: 6 found, 4 fixed"
              + "\nFAKE note Diff review: 3 found, 2 fixed, 1 rejected (a false alarm)", template="bug_hunt")
    env.queue("002_plain", "FAKE note Diff review: 0 found, 0 fixed, 0 rejected")
    env.tick_until(lambda: env.finished("code/002_plain"))
    fin = env.finished("code/001_bug_hunt")
    assert fin.detail["findings"] == [6, 4] and fin.detail["diff_review"] == [3, 2, 1]
    sp = fin.detail["spend"]
    assert sum(sp["usd"].values()) == pytest.approx(1.3008, abs=1e-3)
    assert sp["sub_usd"] == pytest.approx(0.6504, abs=1e-3)         # the lead was half of it
    assert "spend" not in env.finished("code/002_plain").detail       # no modelUsage: unrecorded
    text = stats.report(env.d.log, "test", 1)
    tokens = text.split("Where the $ went")[1].splitlines()[1]
    assert "1 of 2, $1:" in tokens and "sub 50%" in tokens and "read 31%" in tokens
    yld = text.split("Yield of the safety work")[1].splitlines()[1]
    assert "bug hunts 1: 6 found 4 fixed, $0/fix" in yld
    assert "diff review 2 items: 3 found 2 fixed 1 rejected, found nothing 50%" in yld


def test_done_puts_the_sessions_cost_on_its_ledger_line(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "prompts").mkdir(parents=True)
    now = datetime.now()
    (root / "prompts" / "ledger.md").write_text(
        f"1:00am start 300_x (at {now:%Y-%m-%dT%H:%M:%S})\n", encoding="utf-8")
    projects = tmp_path / "claude" / "projects" / "C--repo"
    projects.mkdir(parents=True)
    msg = {"type": "assistant", "timestamp": now.astimezone().isoformat(),
           "message": {"id": "m", "model": "claude-opus-5-5", "usage": {"output_tokens": 100_000}}}
    (projects / "sid-1.jsonl").write_text(json.dumps(msg) + "\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid-1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    assert prompts.main(["done", "300_x", "reports/300_x_report.md"], root=root) == 0
    last = (root / "prompts" / "ledger.md").read_text(encoding="utf-8").splitlines()[-1]
    assert last.endswith(f"done 300_x → reports/300_x_report.md [$2.00, {now:%Y-%m-%d}]")
    own = stats.conductor_lines([stats.week_of(now.astimezone())], str, ledger=root / "prompts" / "ledger.md")
    assert "$2 (1)" in own[0]
    assert prompts.session_cost(root, "300_x", {}).startswith("[$?: no CLAUDE_CODE_SESSION_ID")
