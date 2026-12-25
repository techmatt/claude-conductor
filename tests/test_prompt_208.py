"""Prompt 208 (mathwarriors session 5): one `edit_state` call carries `sections`, `bullets`,
`edits` and `append` together: one request, one commit, one receipt, all or nothing."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_planner_mcp import alive, call  # noqa: E402

from conductor import request  # noqa: E402
from conductor.planner_edit import Refused, state_edits  # noqa: E402
from conductor.util import read_text  # noqa: E402

STATE = ("# state\n\n## Now\n\n- 004 queued\n\n## Open\n\n- **alpha**: old\n  - a note\n- **beta**: waits for 004\n\n"
         "## Later\n\n- gamma, see alpha\n")
MIX = {"sections": [{"op": "replace", "section": "Now", "body": "- 005 runs"}],
       "bullets": [{"op": "delete", "match": "alpha", "section": "Open"}],
       "edits": [{"old": "waits for 004", "new": "waits for 005"}],
       "append": "- delta"}
AFTER = ("# state\n\n## Now\n\n- 005 runs\n\n## Open\n\n- **beta**: waits for 005\n\n"
         "## Later\n\n- gamma, see alpha\n- delta\n")




def mix(text=STATE, append=None, section="", **parts):
    """The text after `parts`, applied as the daemon applies the request."""
    if append is not None:
        parts["append"] = [{"body": append, "section": section}]
    pairs, whole, said, pieces = state_edits("state.md", text, parts, lambda to: (to, ""))
    return whole.get("state.md") or request.apply_edits(text, "state.md", pairs["state.md"])


def test_four_kinds_land_as_one_request_and_one_commit(env):
    (env.control / "state.md").write_text(STATE, encoding="utf-8", newline="\n")
    git(env.control, "commit", "-qam", "state")
    alive(env)
    before = int(git(env.control, "rev-list", "--count", "HEAD"))
    bad = {**MIX, "bullets": [{"op": "delete", "match": "alhpa"}]}
    text, is_error = call(env, "edit_state", {"file": "state.md", **bad})
    assert is_error and "1 part(s) of this call failed, so nothing was written" in text, text
    assert "\nbullet op 1: " in text and "edit 1" not in text and "section op" not in text
    assert read_text(env.control / "state.md") == STATE and not env.events("request")
    text, is_error = call(env, "edit_state", {"file": "state.md", **MIX})
    assert not is_error and text.startswith("accepted: committed "), text
    assert text.count("committed ") == 1
    assert read_text(env.control / "state.md") == AFTER
    assert len(env.events("request")) == 1
    assert int(git(env.control, "rev-list", "--count", "HEAD")) == before + 1
    text, is_error = call(env, "edit_state", {"file": "state.md", "content": "x", "append": "- d"})
    assert is_error and "each go alone in a call" in text


def test_a_refusal_names_every_part_that_failed():
    with pytest.raises(Refused) as exc:
        mix(sections=[{"op": "delete", "section": "Nowhere"}], bullets=[{"op": "delete", "match": "zeta"}],
            edits=[{"old": "beta", "new": "BETA"}, {"old": "gama, see", "new": "x"}, {"old": "- ", "new": "b"}],
            append="- d", section="Lost")
    said = str(exc.value)
    assert "5 part(s)" in said and "edit 1:" not in said
    for part in ("section op 1: no `## ` section 'Nowhere'", "bullet op 1: ", "edit 2: its old text is not in",
                 "edit 3: its old text occurs", "append: no `## ` section 'Lost'"):
        assert f"\n{part}" in said, said
    assert "| - gamma, see alpha" in said          # the lines near the miss


@pytest.mark.parametrize("parts, first, second", [
    # text an earlier part removed, or wrote
    ({"sections": [{"op": "delete", "section": "Open"}], "edits": [{"old": "waits for 004", "new": "x"}]},
     "section op 1", "edit 1"),
    ({"sections": [{"op": "replace", "section": "Open", "body": "- eta"}], "bullets": [{"op": "delete", "match": "eta"}]},
     "section op 1", "bullet op 1"),
    ({"bullets": [{"op": "replace", "match": "beta", "body": "- **beta**: done"}], "edits": [{"old": "**beta**", "new": "x"}]},
     "bullet op 1", "edit 1"),
    # the bullet meant is gone and the phrase now fits another: never settled by the order
    ({"sections": [{"op": "delete", "section": "Open"}], "bullets": [{"op": "delete", "match": "alpha"}]},
     "section op 1", "bullet op 1"),
    ({"sections": [{"op": "delete", "section": "Later"}], "append": "- d", "section": "Later"},
     "section op 1", "append"),
])
def test_two_kinds_touching_the_same_text_are_refused(parts, first, second):
    with pytest.raises(Refused) as exc:
        mix(**parts)
    assert f"{second}: it touches text that {first} of this call changes" in str(exc.value)


def test_each_part_sees_the_result_of_the_one_before():
    # one kind's own operations still build on each other, and an append may follow new text
    out = mix(edits=[{"old": "004 queued", "new": "004 runs"}, {"old": "004 runs", "new": "004 done"}],
              append="- 006 queued", section="Now")
    assert out == STATE.replace("- 004 queued\n", "- 004 done\n- 006 queued\n")
    # a phrase held twice until a section goes is unique after it
    text = STATE + "\n## Old\n\n- 004 queued\n"
    assert mix(text, sections=[{"op": "delete", "section": "Old"}], edits=[{"old": "004 queued", "new": "004 done"}]) \
        == STATE.replace("004 queued", "004 done") + "\n"
    # a file with no last newline, and a move beside an edit
    assert mix(STATE.rstrip("\n"), **{**MIX}) == AFTER
    pairs, whole, said, _ = state_edits("state.md", STATE, {
        "sections": [{"op": "move", "section": "Later", "to": "later.md"}],
        "edits": [{"old": "004 queued", "new": "004 done"}]}, lambda to: (to, "# Later\n"))
    assert whole == {"later.md": "# Later\n\n## Later\n\n- gamma, see alpha\n"} and len(pairs["state.md"]) == 2
    assert said == "move *Later* to later.md; edit 1"
