"""187: `friction:` carries what it cost (`~N min`); a loss under 15 minutes or 10% of the
item's time reads `none`; `stats` shows the share over that bar and the minutes summed."""

import pytest

from conductor import report_header, stats


def test_friction_minutes_sum_parts_and_read_hours():
    assert report_header.friction_minutes("flaky test ~20 min; docs ~1.5 h") == (110, True)
    assert report_header.friction_minutes("flaky test ~20 min; stale docs") == (20, False)
    assert report_header.friction_minutes("stale docs") is None


def test_judge_friction_applies_the_bar():
    j = report_header.judge_friction
    assert j("flaky test ~20 min", 60) == {"friction": "flaky test ~20 min", "friction_min": 20, "friction_over": True}
    assert j("slow build ~5 min", 60) == {"friction": "none", "friction_min": 5, "friction_was": "slow build ~5 min"}
    assert j("redo ~20 min", 300)["friction"] == "none"            # under 10% of a 5 h item
    assert j("stale docs", 60) == {"friction": "stale docs"}        # old line: as written
    assert j("a ~5 min; stale docs", 60) == {"friction": "a ~5 min; stale docs", "friction_min": 5}
    assert j("none", 60) == {"friction": "none"} and j(None, 60) == {"friction": None}


@pytest.mark.slow
def test_a_finish_carries_friction_minutes_and_stats_shows_the_share(env):
    env.queue("001_lossy", "FAKE header status: done\\nblocks: none\\ncarry: none\\nfriction: flaky fixture ~20 min")
    env.queue("002_routine", "FAKE header status: done\\nblocks: none\\ncarry: none\\nfriction: slow build ~5 min")
    env.queue("003_old", "FAKE header status: done\\nblocks: none\\ncarry: none\\nfriction: stale docs")
    env.tick_until(lambda: env.finished("code/003_old"))
    lossy, routine = env.finished("code/001_lossy").detail, env.finished("code/002_routine").detail
    assert lossy["friction_over"] and lossy["friction_min"] == 20
    assert routine["friction"] == "none" and routine["friction_was"] == "slow build ~5 min"
    assert env.finished("code/003_old").detail["friction"] == "stale docs"
    text = stats.report(env.d.log, "test", 1)
    line = text.split("Friction over the bar")[1].splitlines()[1]
    assert "33% over the bar (1 of 3), ~20 min summed (rough); 1 without minutes" in line
