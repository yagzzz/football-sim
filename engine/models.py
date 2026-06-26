"""
engine/models.py
─────────────────
All input/output data-models for the Football-Sim Match Engine.

Design rules (ARCHITECTURE.md §1 / RESEARCH §3):
  • No DB calls — pure Python dataclasses.
  • Each PlayerSnapshot carries exactly the data the engine needs:
    43 sub-attributes (PlayerAttributes), live dynamic state (DynamicState),
    and accumulates in-match stats during simulation.
  • MatchResult is a ready-to-persist bundle returned by MatchEngine.simulate().
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


# ── Position groups (used for tactical role decisions throughout engine) ──────
GK_POSITIONS   = frozenset({"GK"})
DEF_POSITIONS  = frozenset({"CB", "LB", "RB", "LWB", "RWB"})
MID_POSITIONS  = frozenset({"DM", "CM", "AM", "LM", "RM"})
FWD_POSITIONS  = frozenset({"LW", "RW", "SS", "ST"})
ALL_POSITIONS  = GK_POSITIONS | DEF_POSITIONS | MID_POSITIONS | FWD_POSITIONS


# ── Enums ────────────────────────────────────────────────────────────────────

class EventType(str, Enum):
    PASS         = "pass"
    SHOT         = "shot"
    GOAL         = "goal"
    TACKLE       = "tackle"
    FOUL         = "foul"
    CARD         = "card"
    SAVE         = "save"
    HEADER       = "header"
    DRIBBLE      = "dribble"
    INTERCEPTION = "interception"
    CORNER       = "corner"
    OFFSIDE      = "offside"
    SUB          = "sub"
    INJURY       = "injury"


class Mentality(str, Enum):
    VERY_DEFENSIVE = "very_defensive"
    DEFENSIVE      = "defensive"
    BALANCED       = "balanced"
    ATTACKING      = "attacking"
    VERY_ATTACKING = "very_attacking"


# ── Core attribute model ──────────────────────────────────────────────────────

@dataclass
class PlayerAttributes:
    """
    43 sub-attributes matching the player_attributes DB table.
    All values in range [1, 99].  GK attributes default to 10 for outfield players.
    """
    # ── Pace (2) ───────────────────────────────────────────────────────────
    acceleration:    int = 50
    sprint_speed:    int = 50
    # ── Shooting (5) ──────────────────────────────────────────────────────
    finishing:       int = 50
    shot_power:      int = 50
    long_shots:      int = 50
    penalties:       int = 50
    volleys:         int = 50
    # ── Passing (5) ───────────────────────────────────────────────────────
    short_passing:   int = 50
    long_passing:    int = 50
    vision:          int = 50
    crossing:        int = 50
    curve:           int = 50
    # ── Dribbling / Technical (5) ─────────────────────────────────────────
    dribbling:       int = 50
    ball_control:    int = 50
    agility:         int = 50
    balance:         int = 50
    first_touch:     int = 50
    # ── Defending (5) ─────────────────────────────────────────────────────
    marking:         int = 50
    standing_tackle: int = 50
    sliding_tackle:  int = 50
    interceptions:   int = 50
    heading:         int = 50
    # ── Physical (5) ──────────────────────────────────────────────────────
    strength:        int = 50
    stamina:         int = 50
    jumping:         int = 50
    aggression:      int = 50
    natural_fitness: int = 50
    # ── Mental (10) ───────────────────────────────────────────────────────
    positioning:     int = 50
    composure:       int = 50
    work_rate_att:   int = 50
    work_rate_def:   int = 50
    decisions:       int = 50
    anticipation:    int = 50
    concentration:   int = 50
    leadership:      int = 50
    flair:           int = 50
    teamwork:        int = 50
    # ── Goalkeeper (6) ────────────────────────────────────────────────────
    gk_diving:       int = 10
    gk_handling:     int = 10
    gk_kicking:      int = 10
    gk_reflexes:     int = 10
    gk_positioning:  int = 10
    gk_one_on_one:   int = 10


@dataclass
class DynamicState:
    """
    Live player state — sourced from player_dynamic_state DB table.
    form / morale affect execution-stage probability (RESEARCH §3B).
    condition / fatigue_accumulated are pre-match values; in-match
    fatigue is tracked separately in PlayerSnapshot._match_fatigue.
    """
    form:                int = 0    # −100 … +100  → ±15% attribute multiplier
    morale:              int = 0    # −100 … +100  → ±10% attribute multiplier
    match_sharpness:     int = 70   # 0–100 (training/match rhythm) → 0.80–1.05×
    condition:           int = 95   # 0–100 (physical fitness entering match)
    fatigue_accumulated: int = 5    # 0–100 (general tiredness, pre-match)


@dataclass
class TacticSnapshot:
    """
    Club tactic parameters — sourced from club_tactic DB table.
    Boolean instruction flags come from tactic.instructions JSONB.
    """
    mentality:          str  = "balanced"   # Mentality enum string
    tempo:              int  = 50           # 0–100
    width:              int  = 50           # 0–100
    pressing_intensity: int  = 50           # 0–100
    defensive_line:     int  = 50           # 0–100
    formation_code:     str  = "4-3-3"
    # Instruction flags (from JSONB instructions column)
    high_press:         bool = False
    offside_trap:       bool = False
    counter_attack:     bool = False
    wide_play:          bool = False
    low_block:          bool = False

    # ── Mentality-derived multipliers ────────────────────────────────────
    @property
    def attack_mult(self) -> float:
        """Scales attacking probability calculations."""
        return {
            "very_defensive": 0.70,
            "defensive":      0.86,
            "balanced":       1.00,
            "attacking":      1.15,
            "very_attacking": 1.30,
        }[self.mentality]

    @property
    def defense_mult(self) -> float:
        """Scales defensive probability calculations."""
        return {
            "very_defensive": 1.30,
            "defensive":      1.15,
            "balanced":       1.00,
            "attacking":      0.86,
            "very_attacking": 0.70,
        }[self.mentality]


# ── Player in the engine ──────────────────────────────────────────────────────

@dataclass
class PlayerSnapshot:
    """
    One player as presented to the engine at kick-off.
    In-match stats accumulate here during simulation; they are
    converted to MatchPlayerStat at the end for DB persistence.

    player_id corresponds to the player.player_id PK in the DB.
    """
    player_id:  int
    name:       str
    position:   str          # primary position code
    slot_index: int          # 0–10 = starting XI;  11–15 = bench
    attributes: PlayerAttributes
    dynamic:    DynamicState
    dirtiness:   int  = 30   # 1–99, from player table (not player_attributes)
    is_on_pitch: bool = True
    sub_minute:  Optional[int] = None  # minute subbed on/off (set by engine)

    # ── In-match accumulated stats ─────────────────────────────────────────
    passes_attempted:    int   = 0
    passes_completed:    int   = 0
    shots:               int   = 0
    shots_on_target:     int   = 0
    goals:               int   = 0
    assists:             int   = 0
    key_passes:          int   = 0
    big_chances_missed:  int   = 0
    tackles_attempted:   int   = 0
    tackles_won:         int   = 0
    interceptions_made:  int   = 0
    clearances:          int   = 0
    blocks:              int   = 0
    fouls_committed:     int   = 0
    yellow_cards:        int   = 0
    red_cards:           int   = 0
    saves:               int   = 0
    gk_goals_conceded:   int   = 0
    xg_sum:              float = 0.0   # cumulative xG on shots taken
    xa_sum:              float = 0.0   # cumulative xG on shots assisted
    distance_covered_km: float = 0.0

    # Internal in-match fatigue (grows each minute, reduced at HT)
    _match_fatigue: float = field(default=0.0, repr=False)

    # ── Computed helpers ──────────────────────────────────────────────────
    @property
    def is_gk(self)       -> bool: return self.position in GK_POSITIONS
    @property
    def is_defender(self) -> bool: return self.position in DEF_POSITIONS
    @property
    def is_midfielder(self)->bool: return self.position in MID_POSITIONS
    @property
    def is_forward(self)  -> bool: return self.position in FWD_POSITIONS
    @property
    def is_dismissed(self)-> bool: return self.red_cards > 0
    @property
    def is_active(self)   -> bool: return self.is_on_pitch and not self.is_dismissed


# ── Team container ────────────────────────────────────────────────────────────

@dataclass
class MatchTeam:
    """
    Team bundle presented to the engine.
    players[0–10] = starting XI, players[11–15] = bench.
    Mutable during simulation (goals, subs, tactic adjustments).
    """
    club_id:   int
    club_name: str
    is_home:   bool
    tactic:    TacticSnapshot
    players:   List[PlayerSnapshot]   # ordered: starter 0..10, bench 11+

    # Mutable in-match state
    goals_scored: int = 0
    subs_made:    int = 0
    max_subs:     int = 5

    # ── Active squad helpers ──────────────────────────────────────────────
    @property
    def on_pitch(self) -> List[PlayerSnapshot]:
        return [p for p in self.players if p.is_active]

    @property
    def gk(self) -> PlayerSnapshot:
        """Returns active goalkeeper (falls back to any GK if starter dismissed)."""
        for p in self.on_pitch:
            if p.is_gk:
                return p
        # Should never happen in a legal match
        raise RuntimeError(f"{self.club_name} has no active goalkeeper.")

    @property
    def outfield(self) -> List[PlayerSnapshot]:
        return [p for p in self.on_pitch if not p.is_gk]

    @property
    def defenders(self) -> List[PlayerSnapshot]:
        return [p for p in self.on_pitch if p.is_defender]

    @property
    def midfielders(self) -> List[PlayerSnapshot]:
        return [p for p in self.on_pitch if p.is_midfielder]

    @property
    def forwards(self) -> List[PlayerSnapshot]:
        return [p for p in self.on_pitch if p.is_forward]

    @property
    def bench(self) -> List[PlayerSnapshot]:
        return [p for p in self.players if p.slot_index >= 11 and not p.is_on_pitch]

    def weighted_choice(self, rng, weight_fn) -> PlayerSnapshot:
        """
        Weighted random selection from active outfield players.
        weight_fn(PlayerSnapshot) → float > 0
        """
        pool = self.outfield or self.on_pitch
        weights = [max(1e-6, weight_fn(p)) for p in pool]
        total = sum(weights)
        r = rng.random() * total
        cumul = 0.0
        for p, w in zip(pool, weights):
            cumul += w
            if r <= cumul:
                return p
        return pool[-1]


# ── Engine output types ────────────────────────────────────────────────────────

@dataclass
class MatchEvent:
    """
    Single match event — maps directly to a match_event table row.
    All events from one simulation are bulk-inserted by the application layer.
    """
    match_id:            int
    minute:              int
    second:              int
    team_club_id:        int
    event_type:          str               # EventType string value
    player_id:           Optional[int] = None
    secondary_player_id: Optional[int] = None
    x:                   Optional[int] = None   # 0–100 normalized
    y:                   Optional[int] = None   # 0–100 normalized
    xg:                  Optional[float] = None
    outcome:             Optional[str] = None   # 'success'/'fail'/'saved'/'wide'/'over'/'goal'
    detail:              Dict[str, Any] = field(default_factory=dict)


@dataclass
class MatchPlayerStat:
    """
    Per-player statistics — maps to match_player_stat table row.
    rating (6.0–10.0) is filled by RatingEngine after simulation.
    """
    match_id:            int
    player_id:           int
    rating:              float = 6.0
    goals:               int   = 0
    assists:             int   = 0
    shots:               int   = 0
    shots_on_target:     int   = 0
    passes:              int   = 0
    passes_completed:    int   = 0
    tackles:             int   = 0
    interceptions:       int   = 0
    xg:                  float = 0.000
    xa:                  float = 0.000
    distance_covered_km: float = 0.00
    yellow:              bool  = False
    red:                 bool  = False


@dataclass
class MatchResult:
    """
    Complete output of one MatchEngine.simulate() call.
    The application layer is responsible for persisting:
      events       → match_event (bulk INSERT)
      player_stats → match_player_stat (bulk INSERT)
      home_goals / away_goals / xg / shots / possession → match_result (UPDATE)
    """
    fixture_id:          int
    home_goals:          int
    away_goals:          int
    home_xg:             float
    away_xg:             float
    home_shots:          int
    away_shots:          int
    possession_home_pct: int     # 0–100; derived from pass event counts
    attendance:          Optional[int]
    extra_time:          bool
    seed:                int     # RNG seed for deterministic replay
    events:              List[MatchEvent]
    player_stats:        List[MatchPlayerStat]
