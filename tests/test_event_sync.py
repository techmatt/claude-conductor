"""Every event kind the code raises has a `docs/events.md` row and an `inbox.describe` case:
the guard that stands in for an event registry (`docs/events.md`)."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "conductor"


def _strings(node: ast.AST, consts: dict, local: dict[str, ast.AST]) -> list[str] | None:
    """The kinds a first argument can be: a literal, a module constant, a conditional of
    those, a module dict's `.get(key, default)`, or a local name assigned one of those;
    None when it is anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name) and isinstance(consts.get(node.id), str):
        return [consts[node.id]]
    if isinstance(node, ast.Name) and node.id in local:
        return _strings(local.pop(node.id), consts, local)     # popped: never loops
    if isinstance(node, ast.IfExp):
        a, b = _strings(node.body, consts, local), _strings(node.orelse, consts, local)
        return a + b if a is not None and b is not None else None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
            and isinstance(table := consts.get(ast.unparse(node.func.value)), dict) and len(node.args) == 2):
        default = _strings(node.args[1], consts, local)
        return list(table.values()) + default if default is not None else None
    return None


def _constants(tree: ast.Module) -> dict:
    """Module-level `NAME = "text"` and `NAME = {…: "text", …}`."""
    out = {}
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            try:
                value = ast.literal_eval(n.value)
            except (ValueError, SyntaxError, TypeError):
                continue
            if isinstance(value, str) or isinstance(value, dict) and all(isinstance(v, str) for v in value.values()):
                out |= {t.id: value for t in targets if isinstance(t, ast.Name)}
    return out


def _locals(fn: ast.AST) -> dict[str, ast.AST]:
    """Names a function assigns exactly once: name → the expression."""
    seen: dict[str, list] = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            seen.setdefault(n.targets[0].id, []).append(n.value)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def raised_kinds() -> tuple[set[str], list[str]]:
    """(kinds raised, call sites whose kind could not be read). A kind is the first argument
    of `<…log>.append(…)`, of `_q_log(…)` (questions), or the first element of a tuple put on
    the picker's `events` queue; a site passing a variable through is skipped where one of
    those already reads its callers."""
    kinds, unread = set(), []
    for p in SRC.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        consts = _constants(tree)
        funcs = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and n.args):
                continue
            fn = next((f for f in funcs if f.lineno <= n.lineno <= f.end_lineno
                       and not any(g is not f and f.lineno <= g.lineno and g.end_lineno <= f.end_lineno
                                   and g.lineno <= n.lineno <= g.end_lineno for g in funcs)), None)
            f, first = n.func, n.args[0]
            if isinstance(f, ast.Attribute) and f.attr == "append" and ast.unparse(f.value).endswith("log"):
                passed = isinstance(first, ast.Name) and first.id == "kind"     # `_q_log`, the picker's drain
            elif isinstance(f, ast.Attribute) and f.attr == "_q_log":
                passed = False
            elif isinstance(f, ast.Attribute) and f.attr == "put" and ast.unparse(f.value) == "self.events":
                first, passed = (first.elts[0] if isinstance(first, ast.Tuple) else first), False
            else:
                continue
            got = _strings(first, consts, _locals(fn) if fn else {})
            if got is not None:
                kinds |= set(got)
            elif not passed:
                unread.append(f"{p.name}:{n.lineno} {ast.unparse(first)}")
    return kinds, unread


def documented() -> set[str]:
    out = set()
    for line in (ROOT / "docs" / "events.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            out |= set(re.findall(r"`([a-z_]+)`", line.split("|")[1]))
    return out


def described() -> set[str]:
    tree = ast.parse((SRC / "inbox.py").read_text(encoding="utf-8"))
    [fn] = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "describe"]
    return {m.value.value for m in ast.walk(fn) if isinstance(m, ast.MatchValue)
            and isinstance(m.value, ast.Constant)}


def test_every_raised_kind_is_documented_and_described():
    kinds, unread = raised_kinds()
    assert not unread, f"event kinds this test cannot read (name a literal or a module constant): {unread}"
    assert len(kinds) > 80                          # the scan still finds the log's callers
    assert not kinds - documented(), f"no docs/events.md row: {sorted(kinds - documented())}"
    assert not kinds - described(), f"no inbox.describe case: {sorted(kinds - described())}"
