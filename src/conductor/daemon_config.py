"""The daemon's `conductor.toml`: loading a changed one, and an item's `config:` set as it lands
(`repo_config`, docs/items.md)."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

from . import config as config_mod
from . import git, guard, repo_config, request
from .util import stamp

if TYPE_CHECKING:
    from .daemon import Run


class ConfigMixin:
    def _reload_config(self) -> None:
        """Take up a conductor.toml just committed; one that won't do keeps the previous config."""
        try:
            new = config_mod.load(self.cfg.control)
            busy = {r.rec["repo"] for r in [*self.runs.values(), *self.stages.values()]}
            busy |= {p.parent.name for p in self.cfg.path("running").glob("*/*.json")}
            busy |= {r.rec["repo"] for r in self.landings.values()}   # a pending `land:`
            if gone := sorted(busy - set(new.repos)):
                raise config_mod.ConfigError(f"repos {gone} still have items in running/")
            self.cfg = self.runner.cfg = self.tools.cfg = self.picker.cfg = self.opener.cfg = new
            self.on_pick.repos = new.repos
            self.log.append("config_reload", paths=["conductor.toml"])
            self._check_shared()
        except config_mod.ConfigError as exc:
            self.log.append("invalid", paths=["conductor.toml"], path="conductor.toml",
                            error=f"{exc}; still using the previous config")

    def _apply_item_config(self, run: Run) -> None:
        """A landed item's `config:` set in conductor.toml, committed and loaded before its repo's
        next item is looked at. Safe to repeat after a restart (it is all there: nothing to do).
        What can't be set is a warning: the item landed all the same."""
        rec, name = run.rec, config_mod.CONFIG_NAME
        if not rec.get("config"):
            return
        self._guard_check(f"before the config of {rec['item']}")
        try:
            text = repo_config.new_text(self.cfg.control, rec["repo"], rec["config"])
            if text is None:
                return
            message = f"{name}: {', '.join(rec['config'])} for {rec['repo']}, landed with {rec['item']}"
            sha = request.apply(self.cfg, request.Request(self.cfg.control, message, [name], edits={name: []},
                                                          edited={name: text}))
        except (config_mod.ConfigError, tomllib.TOMLDecodeError, git.GitError, OSError, UnicodeDecodeError,
                KeyError) as exc:
            if self.snapshot:
                self._restore()             # half applied: back to what was committed
            self.log.append("warning", item=rec["item"], paths=[name],
                            note=f"its `config` was not set in {name}: {exc}; set it with `edit_state`")
            return
        if sha:
            self.log.append("commit", paths=[name], scope="control", sha=sha, subject=message)
            self.control_committed()
        self.snapshot = guard.take(self.cfg.control, self.cfg.state_dir, stamp())
        self._reload_config()
