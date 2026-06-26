"""
engine/rating.py
─────────────────
Post-match player rating engine (6.0 – 10.0 scale).

Rating feeds directly into player_dynamic_state.form via the EWMA update
described in ARCHITECTURE §7.5 (formdan düşme mekaniği).

Key design rules (no hidden global multipliers, ARCHITECTURE §3E):
  • Every point added or subtracted corresponds to a LOGGED in-match event.
  • The formula is inspectable: "why did form drop?" → rating history shows it.
  • A player's rating is the ENGINE's output; the EWMA is the APPLICATION layer's job.
"""

from __future__ import annotations

from .models import (
    DEF_POSITIONS,
    FWD_POSITIONS,
    GK_POSITIONS,
    MID_POSITIONS,
    MatchPlayerStat,
    MatchTeam,
    PlayerSnapshot,
)


# ═══════════════════════════════════════════════════════════════════════════════
# RATING WEIGHTS (documented separately so they are easy to tune)
# ═══════════════════════════════════════════════════════════════════════════════

_BASE_OUTFIELD = 6.0
_BASE_GK       = 6.2    # slight GK base bonus (evaluated on fewer observable actions)

# Positive contributions
_GOAL_BONUS          = 1.50
_ASSIST_BONUS        = 0.65
_KEY_PASS_BONUS      = 0.18    # capped at 5 key passes
_TACKLE_WON_BONUS    = 0.12
_INTERCEPTION_BONUS  = 0.10
_CLEARANCE_BONUS     = 0.06
_BLOCK_BONUS         = 0.15

# Passing accuracy bonuses/penalties
_PASS_ACC_GREAT_BONUS = 0.25   # ≥ 88% accuracy
_PASS_ACC_GOOD_BONUS  = 0.12   # ≥ 80% accuracy
_PASS_ACC_POOR_PEN    = 0.25   # < 65% accuracy (penalty)
_PASS_ACC_BAD_PEN     = 0.10   # < 72% accuracy (penalty)

# Defender-specific
_DEF_CLEAN_SHEET_BONUS   = 0.70
_DEF_ONE_GOAL_BONUS      = 0.15
_MID_HIGH_PASS_BONUS     = 0.20   # applied if midfielder > 85% passing

# Forward-specific
_FWD_BIG_CHANCE_MISSED   = 0.50   # penalty per big chance missed (xG > 0.35)
_DEF_BIG_CHANCE_MISSED   = 0.30

# Shot on target credit (small for non-strikers)
_SOT_FWD_BONUS  = 0.08
_SOT_DEF_BONUS  = 0.05

# xG wasted penalty (3+ shots, 0 goals, xG total > 0.80)
_XG_WASTED_PEN  = 0.30

# Disciplinary
_FOUL_PEN       = 0.10
_YELLOW_PEN     = 0.40
_RED_PEN        = 1.50

# Minutes adjustment: players with < 45 mins are normalized toward 6.0
_MINUTES_FULL    = 70     # "full game" threshold
_MINUTES_PARTIAL = 45

# GK-specific
_GK_SAVE_BONUS       = 0.32
_GK_BUSY_BONUS_1     = 0.30    # 5+ saves
_GK_BUSY_BONUS_2     = 0.50    # 8+ saves
_GK_GOAL_PEN         = 0.45    # per goal conceded
_GK_CLEAN_SHEET      = 1.00    # for full (≥70 min) clean sheet
_GK_ONE_GOAL_BONUS   = 0.25    # held opponent to 1 goal
_GK_PASS_FACTOR      = 0.40    # slope for distribution accuracy bonus/penalty


# ═══════════════════════════════════════════════════════════════════════════════
# CORE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def _minutes_played(player: PlayerSnapshot, total_minutes: int) -> int:
    """
    Return how many minutes this player was on the pitch.
    slot_index < 11 → started the game (subbed off if sub_minute is set).
    slot_index ≥ 11 → came from bench (subbed on at sub_minute).
    """
    if player.slot_index < 11:
        # Starter
        if player.sub_minute is not None:
            return player.sub_minute         # subbed off at this minute
        return total_minutes                 # played full game
    else:
        # Bench player
        if player.is_on_pitch and player.sub_minute is not None:
            return total_minutes - player.sub_minute
        return 0                             # never subbed on


def _gk_rating(
    player: PlayerSnapshot,
    goals_conceded: int,
    minutes: int,
) -> float:
    """Dedicated rating formula for goalkeepers."""
    rating = _BASE_GK

    # Saves
    rating += player.saves * _GK_SAVE_BONUS
    if player.saves >= 5:
        rating += _GK_BUSY_BONUS_1
    if player.saves >= 8:
        rating += _GK_BUSY_BONUS_2

    # Goals conceded
    rating -= goals_conceded * _GK_GOAL_PEN

    # Clean sheet
    if goals_conceded == 0 and minutes >= _MINUTES_FULL:
        rating += _GK_CLEAN_SHEET
    elif goals_conceded == 1 and minutes >= _MINUTES_FULL:
        rating += _GK_ONE_GOAL_BONUS

    # Distribution
    if player.passes_attempted >= 5:
        acc = player.passes_completed / player.passes_attempted
        rating += (acc - 0.70) * _GK_PASS_FACTOR    # ±bonus at extremes

    # Disciplinary
    rating -= player.fouls_committed * _FOUL_PEN
    rating -= player.yellow_cards    * _YELLOW_PEN
    rating -= player.red_cards       * _RED_PEN

    # Partial-game normalization
    if minutes < _MINUTES_PARTIAL:
        rating = _BASE_GK + (rating - _BASE_GK) * (minutes / 60.0)

    return round(max(4.0, min(10.0, rating)), 1)


def _outfield_rating(
    player: PlayerSnapshot,
    position: str,
    goals_conceded: int,    # team goals conceded (for defenders)
    minutes: int,
) -> float:
    """Rating formula for all outfield players."""
    rating = _BASE_OUTFIELD

    # ── Goals & Assists ───────────────────────────────────────────────────
    rating += player.goals   * _GOAL_BONUS
    rating += player.assists * _ASSIST_BONUS

    # ── Key passes (creative credit) ──────────────────────────────────────
    rating += min(player.key_passes, 5) * _KEY_PASS_BONUS

    # ── Passing accuracy (outfield context) ────────────────────────────────
    if player.passes_attempted >= 10:
        acc = player.passes_completed / player.passes_attempted
        if acc >= 0.88:
            rating += _PASS_ACC_GREAT_BONUS
        elif acc >= 0.80:
            rating += _PASS_ACC_GOOD_BONUS
        elif acc < 0.65:
            rating -= _PASS_ACC_POOR_PEN
        elif acc < 0.72:
            rating -= _PASS_ACC_BAD_PEN

    # ── Defensive contributions ────────────────────────────────────────────
    is_defender = position in DEF_POSITIONS or position == "DM"

    rating += player.tackles_won       * _TACKLE_WON_BONUS
    rating += player.interceptions_made* _INTERCEPTION_BONUS

    if is_defender:
        rating += player.clearances * _CLEARANCE_BONUS
        rating += player.blocks     * _BLOCK_BONUS
        # Clean sheet bonus (defenders share the collective reward)
        if goals_conceded == 0 and minutes >= _MINUTES_FULL:
            rating += _DEF_CLEAN_SHEET_BONUS
        elif goals_conceded == 1 and minutes >= _MINUTES_FULL:
            rating += _DEF_ONE_GOAL_BONUS

    # ── Midfielder passing bonus ───────────────────────────────────────────
    if position in MID_POSITIONS and player.passes_attempted >= 15:
        acc = player.passes_completed / player.passes_attempted
        if acc >= 0.85:
            rating += _MID_HIGH_PASS_BONUS

    # ── Attacking contributions ────────────────────────────────────────────
    is_forward = position in FWD_POSITIONS or position in {"AM", "SS"}
    if is_forward:
        rating -= player.big_chances_missed * _FWD_BIG_CHANCE_MISSED
        rating += player.shots_on_target    * _SOT_FWD_BONUS
    else:
        rating -= player.big_chances_missed * _DEF_BIG_CHANCE_MISSED
        rating += player.shots_on_target    * _SOT_DEF_BONUS

    # xG wasted: shot a lot, should have scored, didn't
    if player.shots >= 3 and player.goals == 0 and player.xg_sum > 0.80:
        rating -= _XG_WASTED_PEN

    # ── Disciplinary ──────────────────────────────────────────────────────
    rating -= player.fouls_committed * _FOUL_PEN
    rating -= player.yellow_cards    * _YELLOW_PEN
    rating -= player.red_cards       * _RED_PEN

    # ── Partial-game normalization ─────────────────────────────────────────
    if minutes < _MINUTES_PARTIAL:
        rating = _BASE_OUTFIELD + (rating - _BASE_OUTFIELD) * (minutes / 60.0)

    return round(max(4.5, min(10.0, rating)), 1)


def calculate_all_ratings(
    home_team:     MatchTeam,
    away_team:     MatchTeam,
    total_minutes: int,
) -> dict[int, float]:
    """
    Compute post-match ratings for every player who appeared.
    Returns {player_id: rating} dict consumed by MatchEngine._compile_stats().
    """
    ratings: dict[int, float] = {}

    home_conceded = away_team.goals_scored
    away_conceded = home_team.goals_scored

    for team, conceded in ((home_team, home_conceded), (away_team, away_conceded)):
        for player in team.players:
            mins = _minutes_played(player, total_minutes)
            if mins <= 0:
                continue   # never touched the pitch

            if player.is_gk:
                r = _gk_rating(player, conceded, mins)
            else:
                r = _outfield_rating(player, player.position, conceded, mins)

            ratings[player.player_id] = r

    return ratings
