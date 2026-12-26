"""A JSON file for `read` `repo` and `data`: its records by `fields` and by `match`, or the
value at `records` alone."""

from __future__ import annotations

import json


def _squash(s: str) -> str:
    return " ".join(s.split()).lower()


def _dig(value, path: str):
    """`value` at a dotted `path` (`modes`, `a.b`, `show.0.keep`); KeyError when it isn't there."""
    for key in [k for k in path.split(".") if k]:
        if isinstance(value, list) and key.lstrip("-").isdigit():
            value = value[int(key)]
        elif isinstance(value, dict) and key in value:
            value = value[key]
        else:
            raise KeyError(key)
    return value


MISS = (KeyError, IndexError, TypeError, ValueError)     # `_dig` where the path isn't there
KEYS_SHOWN = 40


def _missing(data, path: str, label: str) -> str:
    """Why `path` isn't in `data`: the first level that lacks it, with what that level has."""
    at: list[str] = []
    for key in [k for k in path.split(".") if k]:
        try:
            data = _dig(data, key)
        except MISS:
            break
        at.append(key)
    if isinstance(data, dict):
        keys = list(data)
        more = f" … and {len(keys) - KEYS_SHOWN} more" if len(keys) > KEYS_SHOWN else ""
        has = f"has keys: {', '.join(keys[:KEYS_SHOWN]) or 'none'}{more}"
    elif isinstance(data, list):
        has = f"is a list of {len(data)}" + (f", 0 to {len(data) - 1}" if data else "")
    else:
        has = f"is one value ({type(data).__name__}), nothing under it"
    return f"no {path!r} in {label}; {'.'.join(at) or 'its top level'} {has}"


def _line(v) -> str:
    """A value on one line: a string bare, unless that would be blank or several lines."""
    return v if isinstance(v, str) and v.strip() and len(v.splitlines()) == 1 else json.dumps(v, ensure_ascii=False)


def json_value(text: str, label: str, records: str) -> tuple[str, bool]:
    """The value at the dotted path `records`, alone: a list a record a line, an object a
    `key: value` line per key, a scalar as itself."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        return f"{label} is not JSON ({exc}): `records` reads a JSON file's value", True
    try:
        value = _dig(data, records.strip())
    except MISS:
        return _missing(data, records.strip(), label), True
    if isinstance(value, dict) and value:
        return "\n".join(f"{k}: {_line(v)}" for k, v in value.items()), False
    if isinstance(value, list) and value:
        return "\n".join(map(_line, value)), False
    return (value if isinstance(value, str) and value.strip() else json.dumps(value, ensure_ascii=False)), False


def _json_records(data, label: str, records: str) -> tuple[str, list] | str:
    """(records path, [(key or index, record)]) of a JSON file's records, or why not. `records`
    is the dotted path to the list (or object of objects, keyed rows); empty, the file itself if
    it is one, else its only top-level list of objects."""
    if records.strip():
        try:
            rows = _dig(data, records.strip())
        except MISS:
            return _missing(data, records.strip(), label)
    elif isinstance(data, list) or not isinstance(data, dict):
        rows = data
    else:
        lists = [k for k, v in data.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
        if not lists and data and all(isinstance(v, dict) for v in data.values()):
            return records, list(data.items())         # the file is an object of records, keyed
        if len(lists) != 1:
            return (f"name the records in {label} with `records` (a dotted path); its top-level keys: "
                    f"{', '.join(f'{k} ({type(v).__name__})' for k, v in data.items())}")
        records, rows = lists[0], data[lists[0]]
    if isinstance(rows, dict):
        return records, list(rows.items())
    if isinstance(rows, list):
        return records, list(enumerate(rows))
    return f"{records or label} is a {type(rows).__name__}, not a list of records"


def _has(rec, f: str) -> bool:
    try:
        _dig(rec, f)
    except MISS:
        return False
    return True


def _cell(rec, f: str) -> str:
    if not _has(rec, f):
        return "-"
    v = _dig(rec, f)
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _field_rows(pairs: list, want: list[str], keyed: bool) -> list[str]:
    return [" | ".join((["key"] if keyed else []) + want)] + [
        " | ".join(([str(k)] if keyed else []) + [_cell(rec, f) for f in want]) for k, rec in pairs]


def json_fields(text: str, label: str, fields: str, records: str = "") -> tuple[str, bool]:
    """Chosen fields of a JSON file's records, one row each, so a few fields cost no read of
    the whole file. A field may be dotted; one a record lacks is `-`; those no record has are
    named before the rows, and with no other field there are no rows. Records as
    `_json_records` finds them."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        return f"{label} is not JSON ({exc}): `fields` reads a JSON file's records", True
    want = [f.strip() for f in fields.split(",") if f.strip()]
    if not want:
        return "name the fields: `fields: \"style, score\"`", True
    if isinstance(got := _json_records(data, label, records), str):
        return got, True
    records, pairs = got
    keyed = bool(pairs) and not isinstance(pairs[0][0], int)
    where = f"{label}" + (f" → {records}" if records else "")
    note = ""
    # A field no record has would be a silent column of `-`: name it, and those there
    if missing := [f for f in want if not any(_has(rec, f) for _, rec in pairs)] if pairs else []:
        there = sorted({k for _, rec in pairs if isinstance(rec, dict) for k in rec})
        note = f"no record has {', '.join(missing)}; their fields: {', '.join(there) or 'none (not objects)'}"
        if missing == want:
            return f"{where}: {len(pairs)} records; {note}", False
    return "\n".join([f"{where}: {len(pairs)} records, fields {', '.join(want)}", *([note] if note else []),
                      *_field_rows(pairs, want, keyed)]), False


MATCH_RECORDS = 5       # records a JSON `match` returns whole; the count of the rest after them


def _rec_id(k, rec) -> str:
    """A record's id: its `id` (or `key`, `name`) field, else its key in a keyed object."""
    if isinstance(rec, dict):
        for f in ("id", "key", "name"):
            if isinstance(rec.get(f), (str, int)):
                return str(rec[f])
    return "" if isinstance(k, int) else str(k)


def json_match(text: str, label: str, match: str, fields: str = "", records: str = "") -> tuple[str, bool]:
    """The records of a JSON file holding `match` (case and spacing free, in any key or
    value), whole, or only `fields` when given, so one row costs no read of the whole file.
    A record whose id is `match` comes first; past `MATCH_RECORDS`, the first ones and the
    count; a miss names the record count and some ids."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        return f"{label} is not JSON ({exc})", True
    if isinstance(got := _json_records(data, label, records), str):
        return got, True
    records, pairs = got
    keyed = bool(pairs) and not isinstance(pairs[0][0], int)
    want = _squash(match)
    hits = [(k, rec) for k, rec in pairs
            if want in _squash(json.dumps(rec, ensure_ascii=False)) or (keyed and want in _squash(str(k)))]
    where = f"{label}" + (f" → {records}" if records else "")
    if not hits:
        ids = [i for i in (_rec_id(k, r) for k, r in pairs) if i][:8]
        return (f"no record of {len(pairs)} in {where} holds {match!r}"
                + (f"; ids include: {', '.join(ids)}" if ids else "")), True
    hits.sort(key=lambda kr: _squash(_rec_id(*kr)) != want)        # stable: an exact id first
    shown = hits[:MATCH_RECORDS]
    more = f" (the first {len(shown)} shown: give a longer phrase)" if len(hits) > len(shown) else ""
    head = f"{where}: {len(hits)} of {len(pairs)} records hold {match!r}{more}"
    if want_f := [f.strip() for f in fields.split(",") if f.strip()]:
        return "\n".join([head, *_field_rows(shown, want_f, keyed)]), False
    body = [(f"{k}: " if keyed else "") + json.dumps(rec, ensure_ascii=False) for k, rec in shown]
    return "\n".join([head, *body]), False
