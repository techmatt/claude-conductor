status: partial
partial: one done-when line is unmet: from the regenerated `run3_telescope` no strategy earns 16,000 (stored: 5,320; best tried: 10,600). Matt's answers 6233 and 6235 say to ship it so and report it. Everything else in the prompt is done.
blocks: none
carry: the skilled player is `agents::skilled` + `configs/sim/strategies.json` only; the oracle, arc-plan search, old skilled tiers, farm and `size.py` are gone. New strategy field `goal_from`. Re-search recipe: `experiments/results/199_skilled_player_bake_in/search.sh`. A new career never researches Propellant Synthesis (cause below): the next player item. Seeds 3527 to 3542 are spent; next free 3543.
slow: the goal-growth projection was wrong twice; each fix cost a 17-minute re-search of the two strategies that use it
friction: a helper and I edited one worktree at once, so one fix was built from a `git archive` copy; the summary of the first diff review did not survive a context compaction (see Diff review)
warnings: checks: unchanged from main: `search::tests::the_casual_plan_gets_past_the_blueprints` red (the plain author's one red test, left as the prompt says). `python scripts/warning_checks.py`: `no warnings`.

parked P1: done

# 199: the search-then-play skilled player, baked in

No rule changed (`RULES_REVISION` stays 63, golden game unmoved). Write-up with all tables:
`experiments/results/199_skilled_player_bake_in/README.md`. Commits: 3fe4ac6, 2329d9a, a8525f9.

## Done-when, line by line

- **Run 3 from `run3_telescope`, held-out seeds 3527 to 3534 (confirm 3535 to 3542: the same within 1%).**
  Least-paid share: **3.9%** stored, against **0.0%** for 197's sum-objective strategy (it paid no science). Met.
  Credits earned: **5,320** stored; 9,196 for 197's strategy; 10,597 for the best by-hand one
  (`--try '3={"shortcuts":false,"pay_from":40,"fit":85,"margin":50,"procs":0,"goal_from":40}'`, 1.2% least-paid). **16,000 is not reached by any strategy from this save.**
- **Why:** the regenerated save is a poorer start than the one Matt played. His came from the pre-197 player, whose career bought Propellant Synthesis in runs 1 and 2, so run 3 could research it at once, make ice and run simulations for credits. The new player's career never buys it.
- **Nationalist arc from a new game:** rank 5 in run 2 and the Telescope in run 3 on **15 of 16** held-out seeds (8 of 8 on the read, 7 of 8 on the confirm). The miss is seed 3540: run 1 ran to day 1257 and run 2 was forced out at 77% of the rank. The Nationalist strategies are 197's unchanged, so this is that player on a seed nobody had read. Not chased.
- **Checkpoints fresh in the page:** all six Act 1 checkpoints and "Run 3: Telescope" load from a `vite preview` with no stale mark (193's `check.mjs`, all ok). Seed 193001 still completes the arc.
- **Removed / kept / play advice:** below and in the write-up.
