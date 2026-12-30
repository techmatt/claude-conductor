"""217: a brief holds a report's opening, what is still off target and the design doc's lines, so
processing it takes one read; a bundle past one part leaves out the newest briefs' openings first."""

from conductor import planner_read, review, state

from test_prompt_202 import finish

REPORT = """status: done
blocks: none
carry: the next lever

# {n}: a balance run

Casual never wins ({n}).

| Player | First win |
|---|---|
| skilled | 2 |

1: done — read on fresh seeds

## {off}
1. Casual stops growing.

## Side reads
{bulk}

## {doc}
- "Ships are the main way."
"""


def report(n: str, off="Still off target, and what I'd change next", doc="Design doc lines to change", bulk=300) -> str:
    return REPORT.format(n=n, off=off, doc=doc, bulk="- a routine read\n" * bulk)


def test_a_brief_holds_the_opening_what_is_off_and_the_design_doc_lines():
    for off, doc in (("Still off target, and what I'd change next", "Design doc lines to change"),
                     ("What is still off, most useful first", "Design doc lines no longer true")):
        b = planner_read.brief(report("545", off, doc))
        assert b.count("# 545: a balance run") == 1 and "Casual never wins (545)." in b
        assert "| skilled | 2 |" in b and "1: done — read on fresh seeds" in b
        assert "Casual stops growing." in b and '"Ships are the main way."' in b
        assert "a routine read" not in b and "- Side reads (" in b and "opening" not in b
    bare = planner_read.brief(report("545"), opening=False)
    assert "Casual never wins" not in bare and "- its opening, before the first section (" in bare
    assert "Casual stops growing." in bare


def test_past_one_part_the_newest_openings_are_left_out_and_listed(env, tmp_path, monkeypatch):
    names = ["001_a", "002_b", "003_c"]
    for n in names:
        finish(env, n, report(n).replace("Casual never wins", "Casual never wins " + "at all " * 100))

    def bundle() -> str:
        return review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path).text
    text = bundle()
    assert all(f"({n})." in text for n in names) and "left out for room" not in text
    monkeypatch.setattr(planner_read, "REVIEW_CAP", len(text.encode("utf-8")) - 100)
    text = bundle()
    assert [n for n in names if f"({n})." in text] == ["001_a", "002_b"]
    assert text.count("left out for room") == 1 and text.count("Casual stops growing.") == 3
    assert len(text.encode("utf-8")) <= planner_read.REVIEW_CAP
