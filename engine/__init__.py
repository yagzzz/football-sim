"""
engine/__init__.py
Public API surface for the Football-Sim Match Engine.

from engine import MatchEngine, MatchResult, MatchTeam, PlayerSnapshot, ...
"""

from .match_engine import MatchEngine
from .models import (
    DynamicState,
    EventType,
    MatchEvent,
    MatchPlayerStat,
    MatchResult,
    MatchTeam,
    PlayerAttributes,
    PlayerSnapshot,
    TacticSnapshot,
)
from .probability import (
    adjusted_xg,
    base_xg_from_position,
    effective_attr,
    generate_shot_position,
)
from .rating import calculate_all_ratings

__all__ = [
    "MatchEngine",
    "MatchResult",
    "MatchTeam",
    "PlayerSnapshot",
    "PlayerAttributes",
    "DynamicState",
    "TacticSnapshot",
    "MatchEvent",
    "MatchPlayerStat",
    "EventType",
    "effective_attr",
    "base_xg_from_position",
    "adjusted_xg",
    "generate_shot_position",
    "calculate_all_ratings",
]
