"""Conductor 175, part 3: helium-hustle 306 and 309's scripted edits (`sed -i`, `python -c`
writing a file, a heredoc appending a test line) stay refused in the item's own worktree,
each with one line naming the form that works."""

from conductor import rules

ITEM = "helium-hustle/309_x"


def denied(cmd: str) -> str | None:
    return rules.check({"tool_name": "Bash", "tool_input": {"command": cmd}}, item=ITEM)


def test_each_refused_form_names_its_accepted_form_in_one_line():
    sed = denied("sed -i 's/a/b/' crates/sim/src/lib.rs")
    assert "Instead: Edit the file (one Edit per change)" in sed and "`python out/309_x/edit.py`" in sed
    py = denied("python -c \"open('crates/a.rs','w').write('x')\"")
    assert "Instead: Write the script to `out/309_x/edit.py`, then run `python out/309_x/edit.py`" in py
    doc = denied("cat >> crates/sim/tests/t.rs <<'EOF'\n#[test] fn t() {}\nEOF")
    assert "Instead: Write the file (new or whole), or Edit it (to append a line, Edit its last line)." in doc
    for why in (sed, py, doc):
        assert "\n" not in why and "shell edits stay refused, worktree or not" in why
    assert denied("git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\"") is None
