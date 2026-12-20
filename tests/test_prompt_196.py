"""196: Red shows only what is red now. A `memory_critical` clears once a later `memory` event is
back under critical; a `request_failed` once a later request on one of its files applied."""

from conductor import inbox, reds, state


def red_section(env) -> tuple[str, str]:
    text = inbox.render(env.d.cfg, env.d.log, state.scan(env.d.cfg, env.d.log))
    return text.split("## Red", 1)[1].split("\n## ", 1)[0] if "## Red" in text else "", text


def test_cleared_reds_leave_red_and_say_so_on_one_line(env):
    log = env.d.log
    crit = log.append("memory_critical", level="critical", was="pressure", commit=48, limit=53, percent=90, free=1.4)
    fail = log.append("request_failed", request="r1", error="run.deploy.url must be an http(s) URL",
                      targets=["conductor.toml"])
    other = log.append("request_failed", request="r2", error="targets missing", targets=["state.md"])
    red, _ = red_section(env)
    assert f"#{crit.id}" in red and f"#{fail.id}" in red and f"#{other.id}" in red      # nothing cleared yet

    down = log.append("memory", level="ok", was="critical", commit=40, limit=46, percent=86, free=8)
    ok = log.append("request", request="r3", message="run target: deploy", targets=["conductor.toml"])
    red, text = red_section(env)
    assert f"#{crit.id}" not in red and f"#{fail.id}" not in red
    assert f"#{other.id}" in red                         # its file (state.md) saw no later request
    [line] = [ln for ln in text.splitlines() if ln.startswith("Cleared reds:")]
    assert f"#{crit.id} memory critical" in line and f"by #{down.id}" in line and f"by #{ok.id}" in line
    assert "2 reds since cleared" in text


def test_an_older_failed_request_reads_its_targets_from_its_failed_folder(env):
    folder = env.control / "requests" / "r9.failed"
    folder.mkdir(parents=True)
    (folder / "request.md").write_text("---\ntargets: [conductor.toml]\n---\nrun target\n", encoding="utf-8")
    ev = env.d.log.append("request_failed", request="r9", error="would not load")     # before 196: no targets
    assert reds.failed_targets(env.d.cfg, ev) == {"conductor.toml"}
