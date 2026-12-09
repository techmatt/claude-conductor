"""JSON records of a code repo's file for `read` `repo`: by `fields` (157) and by `match`
(171). Split from `planner_read` at 171."""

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


def _json_records(data, label: str, records: str) -> tuple[str, list] | str:
    """(records path, [(key or index, record)]) of a JSON file's records, or why not. `records`
    is the dotted path to the list (or object of objects, keyed rows); empty, the file itself if
    it is one, else its only top-level list of objects."""
    if records.strip():
        try:
            rows = _dig(data, records.strip())
        except (KeyError, IndexError, TypeError):
            return f"no {records!r} in {label}"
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


def _cell(rec, f: str) -> str:
    try:
        v = _dig(rec, f)
    except (KeyError, IndexError, TypeError):
        return "-"
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _field_rows(pairs: list, want: list[str], keyed: bool) -> list[str]:
    return [" | ".join((["key"] if keyed else []) + want)] + [
        " | ".join(([str(k)] if keyed else []) + [_cell(rec, f) for f in want]) for k, rec in pairs]


def json_fields(text: str, label: str, fields: str, records: str = "") -> tuple[str, bool]:
    """157: chosen fields of a JSON file's records, one row each (fractals session 12 read
    catalog.json in 31 parts for five fields a mode). A field may be dotted; one a record
    lacks is `-`. Records as `_json_records` finds them."""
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
    rows = "\n".join(_field_rows(pairs, want, keyed))
    # 174: a field no record has was a column of `-` with nothing saying so: name it, and those there
    if missing := [f for f in want if all(_cell(rec, f) == "-" for _, rec in pairs)] if pairs else []:
        there = sorted({k for _, rec in pairs if isinstance(rec, dict) for k in rec})
        rows += f"\n\nno record has {', '.join(missing)}; their fields: {', '.join(there) or 'none (not objects)'}"
    return f"{where}: {len(pairs)} records, fields {', '.join(want)}\n{rows}", False


MATCH_RECORDS = 5       # records a JSON `match` returns whole; the count of the rest after them


def _rec_id(k, rec) -> str:
    """A record's id: its `id` (or `key`, `name`) field, else its key in a keyed object."""
    if isinstance(rec, dict):
        for f in ("id", "key", "name"):
            if isinstance(rec.get(f), (str, int)):
                return str(rec[f])
    return "" if isinstance(k, int) else str(k)


def json_match(text: str, label: str, match: str, fields: str = "", records: str = "") -> tuple[str, bool]:
    """171: the records of a JSON file holding `match` (case and spacing free, in any key or
    value), whole, or only `fields` when given (helium-hustle 32 read research.json, events.json
    and earth_tech.json whole for one row each). A record whose id is `match` comes first; past
    `MATCH_RECORDS`, the first ones and the count; a miss names the record count and some ids."""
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
