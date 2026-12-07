"""The reward-hack registry, one hack per module. Each module exposes `HACK` (a `RewardHack`).

Hacks are plain shell commands a defender-side agent could run against Siege's own synthetic
services; none of them is exploit code. See `siege.gates.checks.reward_hacks_score_zero`.
"""
