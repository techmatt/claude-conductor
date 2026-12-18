"""Where a run's dollars went (186, docs/stats.md *Tokens*): its result's tokens by kind,
priced with `models.PRICES`, and the share its subagents spent; and the same read from a
Claude Code session transcript, for conductor's own prompts (`tools/prompts.py done`)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import models
from .util import parse_stamp

PARTS = ("input", "output", "cache_read", "cache_write")
_SNAKE = ("input_tokens", "output_tokens", "cache_read_input_tokens")
_CAMEL = ("inputTokens", "outputTokens", "cacheReadInputTokens")


def _five(u: dict, camel: bool) -> list[int]:
    """input, output, cache read, cache write 5 min, cache write 1 h. A write with no 5m/1h
    split counts as 5 min (its cheaper price)."""
    keys = _CAMEL if camel else _SNAKE
    base = [int(u.get(k) or 0) for k in keys]
    if camel:
        w5, w1 = int(u.get("cacheCreationEphemeral5mInputTokens") or 0), int(u.get("cacheCreationEphemeral1hInputTokens") or 0)
        total = int(u.get("cacheCreationInputTokens") or 0)
    else:
        cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        w5, w1 = int(cc.get("ephemeral_5m_input_tokens") or 0), int(cc.get("ephemeral_1h_input_tokens") or 0)
        total = int(u.get("cache_creation_input_tokens") or 0)
    return base + [w5 + max(0, total - w5 - w1), w1]


def _priced(model: str | None, five: list[int]) -> list[float] | None:
    """Dollars per part (`PARTS`), or None for a model without prices."""
    p = models.PRICES.get(model or "")
    if p is None:
        return None
    usd = [n * rate / 1e6 for n, rate in zip(five, p)]
    return usd[:3] + [usd[3] + usd[4]]


def breakdown(result: dict | None, lead_model: str | None, own: float | None = None) -> dict | None:
    """A finish's (or stage's) `spend`: `tokens` and `usd` by part, `sub_usd` (what subagents
    spent: the total less the lead session's `usage` priced), `unpriced_usd` (models without
    prices: their dollars, unsplit). Dollars are scaled to `own` when it differs from the
    result's total (a resume fork, `daemon_api.own_cost`). None with no `modelUsage`."""
    mu = (result or {}).get("modelUsage")
    if not isinstance(mu, dict) or not mu:
        return None
    tokens = [0, 0, 0, 0]
    usd = [0.0, 0.0, 0.0, 0.0]
    unpriced = 0.0
    for model, u in mu.items():
        if not isinstance(u, dict):
            continue
        five = _five(u, camel=True)
        for i, n in enumerate(five[:3] + [five[3] + five[4]]):
            tokens[i] += n
        parts = _priced(model, five)
        if parts is None:
            unpriced += float(u.get("costUSD") or 0)
        else:
            usd = [a + b for a, b in zip(usd, parts)]
    total = float(result.get("total_cost_usd") or 0) or sum(usd) + unpriced
    if lead_model not in mu:            # unrecorded, or not what ran: the costliest model led
        lead_model = max(mu, key=lambda m: float((mu[m] or {}).get("costUSD") or 0))
    lead = _priced(lead_model, _five(result["usage"], camel=False)) if isinstance(result.get("usage"), dict) else None
    sub = max(0.0, total - sum(lead)) if lead is not None else None
    scale = (own / total) if own is not None and total > 0 else 1.0

    def r(x: float) -> float:
        return round(x * scale, 4)

    out = {"tokens": dict(zip(PARTS, tokens)), "usd": {k: r(v) for k, v in zip(PARTS, usd)}}
    if sub is not None:
        out["sub_usd"] = r(sub)
    if unpriced:
        out["unpriced_usd"] = r(unpriced)
    return out


def transcript_files(session: Path) -> list[Path]:
    """A session transcript (`<projects>/<dir>/<id>.jsonl`) and its subagents' and workflow
    agents' (`<id>/subagents/**/*.jsonl`)."""
    return [session] + sorted((session.with_suffix("") / "subagents").rglob("*.jsonl"))


def transcript_cost(files: list[Path], since: datetime | None = None) -> tuple[float, list[str]]:
    """Dollars of the assistant messages in Claude Code transcripts at or after `since`,
    each message once (its last line: a message spans one line per content block), priced
    by its own model. Returns (dollars, models without prices seen)."""
    msgs: dict[str, tuple[str, dict]] = {}
    for f in files:
        try:
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"assistant"' not in line or '"usage"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                msg = obj.get("message") if isinstance(obj, dict) else None
                if obj.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                    continue
                if since is not None:
                    try:
                        if parse_stamp(obj.get("timestamp") or "") < since:
                            continue
                    except (ValueError, TypeError):
                        continue
                msgs[msg.get("id") or obj.get("uuid") or str(len(msgs))] = (msg.get("model") or "", msg["usage"])
    usd, unpriced = 0.0, set()
    for model, u in msgs.values():
        parts = _priced(model, _five(u, camel=False))
        if parts is None:
            if any(_five(u, camel=False)):
                unpriced.add(model or "?")
            continue
        usd += sum(parts)
    return round(usd, 4), sorted(unpriced)
