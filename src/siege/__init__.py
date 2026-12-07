"""Siege: a reinforcement-learning environment for incident response.

A defender agent is placed on a small live server fleet where a scripted attacker is already
inside. The agent must remove every foothold, close the way in and keep the service working.
Reward is binary and computed by a verifier outside the fleet, which fails closed. There is no
LLM judge in the reward path.
"""

__version__ = "0.0.1"
