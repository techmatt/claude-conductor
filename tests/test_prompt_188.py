"""188: every Claude Code session conductor launches pins its subagents to Opus (forced) on the
5-minute prompt cache (209; the lead keeps 1 hour), by environment, so a stage and a merge executor (no --settings) get it too;
the preambles say a long wait belongs to the lead."""

from conductor import executor
from conductor.util import read_text
from conductor.preambles import texts


def test_launch_env_carries_the_subagent_pins_and_the_port_when_given():
    assert executor.launch_env() == {"CLAUDE_CODE_SUBAGENT_MODEL": "opus",
                                     "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
                                     "CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL": "5m"}
    assert executor.launch_env("5180")[executor.PORT_VAR] == "5180"


def test_an_executor_runs_with_the_subagent_pins(env):
    env.queue("001_probe", "FAKE env CLAUDE_CODE_SUBAGENT_MODEL\nFAKE env CLAUDE_CODE_SUBAGENT_MODEL_FORCE\n"
                           "FAKE env CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL\nFAKE env CONDUCTOR_PORT")
    env.tick_until(lambda: env.finished("code/001_probe"))
    text = read_text(env.control / "reports" / "code__001_probe.md")
    assert "CLAUDE_CODE_SUBAGENT_MODEL=opus\n" in text and "CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1\n" in text
    assert "CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=5m\n" in text and "CONDUCTOR_PORT=None" not in text


def test_both_preambles_keep_long_waits_in_the_lead():
    assert "never a subagent's" in texts()["calls"] and "for your `wait_for`" in texts()["calls"]
    light = " ".join(texts()["calls_light"].split())       # 194: the hand-back clause in full, as in `calls`
    assert "A wait over a few minutes is yours, never a subagent's" in light and "for your `wait_for`" in light
