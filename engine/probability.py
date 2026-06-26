"""
engine/probability.py
──────────────────────
Pure-function probability library for the Match Engine.

Every function here corresponds to a clearly documented real-world model:
  • Possession  — midfield attribute composite (RESEARCH §3B)
  • Pass success — two-stage attempt/execution model (RESEARCH §3B)
  • Chance creation — attack vs defence attribute ratio
  • xG base model  — logistic regression calibrated to StatsBomb open-play data (RESEARCH §5)
  • xG adjustment  — attacker quality × keeper quality × pressure (RESEARCH §3B)
  • Shot position   — position-role Gaussian distributions
  • Foul/card       — aggression × dirtiness probability curves

No global state; pass an rng instance explicitly for deterministic replay.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Tuple

from .models import (
    DEF_POSITIONS,
    FWD_POSITIONS,
    GK_POSITIONS,
    MID_POSITIONS,
    DynamicState,
    MatchTeam,
    PlayerSnapshot,
    TacticSnapshot,
)

# ═══════════════════════════════════════════════════════════════════════════════
# 1.  HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _wmean(values_weights: List[Tuple[float, float]]) -> float:
    """Weighted arithmetic mean.  values_weights = [(value, weight), ...]"""
    total_w = sum(w for _, w in values_weights)
    if total_w == 0:
        return 0.0
    return sum(v * w for v, w in values_weights) / total_w


def _sigmoid(x: float) -> float:
    """Standard logistic function, numerically stable."""
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    ex = math.exp(x)
    return ex / (1.0 + ex)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


# ═══════════════════════════════════════════════════════════════════════════════
# 2.  EFFECTIVE ATTRIBUTE
#     Applies form / morale / condition / in-match fatigue to a raw attribute.
#     This is the gateway for ALL attribute reads inside the engine.
#     Formula (RESEARCH §3B two-stage model, §3E no hidden global multipliers):
#         eff = base × form_mult × morale_mult × condition_mult
#                    × sharpness_mult × fatigue_mult
# ═══════════════════════════════════════════════════════════════════════════════

def effective_attr(
    base: int,
    dynamic: DynamicState,
    match_fatigue: float,
    stamina: int,
) -> float:
    """
    Return the effective value of `base` during a match, accounting for:
      form           −100 → 0.85×,   0 → 1.00×,  +100 → 1.15×
      morale         −100 → 0.90×,   0 → 1.00×,  +100 → 1.10×
      condition        0  → 0.85×, 100 → 1.05×
      match_sharpness  0  → 0.80×, 100 → 1.05×
      in-match fatigue grows after minute 55; stamina resists it.
    """
    form_mult      = 1.0 + dynamic.form    * 0.0015   # ±15 %
    morale_mult    = 1.0 + dynamic.morale  * 0.0010   # ±10 %
    cond_mult      = 0.85 + dynamic.condition      * 0.0020   # 0.85–1.05
    sharp_mult     = 0.80 + dynamic.match_sharpness * 0.0025  # 0.80–1.05

    # In-match fatigue penalty — resisted by stamina (1-99) and natural_fitness
    stamina_norm   = _clamp(stamina / 99.0, 0.01, 1.0)
    # Maximum fatigue penalty at match_fatigue=100: 5% (high stamina) to 15% (low stamina)
    max_penalty    = 0.15 - 0.10 * stamina_norm       # 0.05–0.15
    fatigue_mult   = _clamp(1.0 - (match_fatigue / 100.0) * max_penalty, 0.70, 1.0)

    result = base * form_mult * morale_mult * cond_mult * sharp_mult * fatigue_mult
    return _clamp(result, 1.0, 99.0)


def _eff(player: PlayerSnapshot, attr_name: str) -> float:
    """Shorthand: effective attribute for a player using current in-match state."""
    base = getattr(player.attributes, attr_name)
    return effective_attr(
        base,
        player.dynamic,
        player._match_fatigue,
        player.attributes.stamina,
    )


def _avg(players: List[PlayerSnapshot], attr_name: str) -> float:
    """Average effective attribute across a list of players."""
    if not players:
        return 50.0
    return sum(_eff(p, attr_name) for p in players) / len(players)


# ═══════════════════════════════════════════════════════════════════════════════
# 3.  POSSESSION WEIGHT
#     Returns a scalar "weight" (not a probability) representing a team's
#     tendency to retain the ball this sequence.
#     P(team_a has possession) = w_a / (w_a + w_b)
#     Calibration: average possession ~50% for equally rated teams.
#     RESEARCH §3B: midfield composite drives possession.
# ═══════════════════════════════════════════════════════════════════════════════

def possession_weight(team: MatchTeam, minute: int) -> float:
    """
    Scalar possession tendency for one team.
    Inputs: midfield attributes + tactic tempo + mentality + home advantage.
    """
    mid = team.midfielders if team.midfielders else team.outfield[:4]
    if not mid:
        return 0.1

    # Midfield attribute composite (normalized 0–1)
    mid_score = _wmean([
        (_avg(mid, "short_passing"),  0.22),
        (_avg(mid, "vision"),          0.18),
        (_avg(mid, "ball_control"),    0.12),
        (_avg(mid, "first_touch"),     0.10),
        (_avg(mid, "decisions"),       0.15),
        (_avg(mid, "work_rate_att"),   0.10),
        (_avg(mid, "stamina"),         0.08),
        (_avg(mid, "dribbling"),       0.05),
    ]) / 99.0                                      # 0.0 – 1.0

    # Tactic adjustments
    # tempo:  high tempo teams press higher, gain ball more often
    tempo_factor   = 0.88 + team.tactic.tempo / 100.0 * 0.24   # 0.88–1.12
    # mentality: very attacking teams push forward → more possession attempts
    mentality_mult = team.tactic.attack_mult                    # 0.70–1.30

    # Home advantage: ~6 % boost in possession weight (crowd, familiarity)
    home_bonus = 1.06 if team.is_home else 1.00

    weight = mid_score * tempo_factor * mentality_mult * home_bonus
    return _clamp(weight, 0.08, 1.50)


# ═══════════════════════════════════════════════════════════════════════════════
# 4.  PASS COMPLETION PROBABILITY
#     Two-stage model (RESEARCH §3B):
#       Attempt stage:  does passer choose the right pass? (vision + decisions)
#       Execution stage: does the pass arrive? (passing + first_touch)
#     Both stages are collapsed into one probability for efficiency.
#     Opponent pressing_intensity (0–1) acts as an external difficulty modifier.
# ═══════════════════════════════════════════════════════════════════════════════

def pass_completion_prob(
    passer: PlayerSnapshot,
    pressing_intensity_norm: float,   # 0–1 from defending tactic
    is_long: bool,
    minute: int,
) -> float:
    """
    Probability (0–1) that a pass attempt is completed.

    Calibration targets:
      Average short pass (attr≈70) vs moderate press → ~82% completion
      Average long  pass (attr≈60) vs moderate press → ~65% completion
      Elite short pass (attr≈90) vs low press        → ~93%
      Poor  long  pass (attr≈40) vs heavy press       → ~42%
    """
    if is_long:
        skill = _wmean([
            (_eff(passer, "long_passing"),  0.45),
            (_eff(passer, "vision"),         0.25),
            (_eff(passer, "decisions"),      0.20),
            (_eff(passer, "composure"),      0.10),
        ])
        base_completion = 0.63    # raw long ball completion before skill adjustment
    else:
        skill = _wmean([
            (_eff(passer, "short_passing"), 0.40),
            (_eff(passer, "vision"),         0.20),
            (_eff(passer, "first_touch"),    0.20),
            (_eff(passer, "decisions"),      0.15),
            (_eff(passer, "composure"),      0.05),
        ])
        base_completion = 0.85    # raw short pass completion before skill adjustment

    # Skill modifier: +12% at attr=99, -13% at attr=1, neutral at attr≈55
    skill_adj = (skill - 55.0) / 99.0 * 0.25

    # Pressing penalty: heavy press (1.0) reduces completion by up to 18%
    press_penalty = pressing_intensity_norm * 0.18

    prob = base_completion + skill_adj - press_penalty
    return _clamp(prob, 0.28, 0.97)


# ═══════════════════════════════════════════════════════════════════════════════
# 5.  CHANCE CREATION PROBABILITY
#     Probability that a successful possession sequence produces a shooting chance.
#     Calibration: ~13–17 chances per team per 90 min at neutral quality.
#     Formula: base × (0.5 + atk_composite) / (0.5 + def_composite)
# ═══════════════════════════════════════════════════════════════════════════════

def chance_creation_prob(
    attacking: MatchTeam,
    defending: MatchTeam,
    minute: int,
    desperation_bonus: float = 0.0,   # injected by engine when team is losing late
) -> float:
    """
    Probability (0–1) that a build-up sequence ends in a shot opportunity.
    """
    fwd = attacking.forwards or attacking.outfield[-3:]
    mid = attacking.midfielders or attacking.outfield
    def_p = defending.defenders or defending.outfield[:4]

    # ── Attacking composite (normalized 0–1) ─────────────────────────────
    atk = _wmean([
        (_avg(fwd, "positioning"),     0.20),
        (_avg(fwd, "finishing"),        0.12),
        (_avg(fwd, "dribbling"),        0.12),
        (_avg(fwd, "sprint_speed"),     0.08),
        (_avg(mid, "vision"),           0.18),
        (_avg(mid, "short_passing"),    0.14),
        (_avg(mid, "decisions"),        0.10),
        (_avg(attacking.on_pitch, "teamwork"), 0.06),
    ]) / 99.0

    # ── Defensive composite (normalized 0–1) ──────────────────────────────
    press_attr = defending.tactic.pressing_intensity   # 0–100
    def_ = _wmean([
        (_avg(def_p, "marking"),            0.22),
        (_avg(def_p, "concentration"),      0.18),
        (_avg(def_p, "positioning"),        0.18),
        (_avg(def_p, "anticipation"),       0.15),
        (_avg(def_p, "standing_tackle"),    0.12),
        (float(press_attr),                 0.15),    # pressing intensity acts like an attr
    ]) / 99.0

    # Tactic modifiers
    atk_mult = attacking.tactic.attack_mult * (0.85 + attacking.tactic.width / 100.0 * 0.30)
    def_mult = defending.tactic.defense_mult

    # Base ~8.5% per sequence → ~13 chances/team/game (4 seq × 45 poss-min × 8.5%)
    base = 0.085 + desperation_bonus
    ratio = (0.50 + atk * atk_mult) / (0.50 + def_ * def_mult)
    prob = base * ratio

    return _clamp(prob, 0.03, 0.28)


# ═══════════════════════════════════════════════════════════════════════════════
# 6.  SHOT POSITION GENERATION
#     Gaussian distributions per position role, calibrated to tracking-data
#     shot location distributions (FoT / Metrica, RESEARCH §5).
#     Returns (distance_m, angle_deg):
#       distance_m — metres from centre of goal
#       angle_deg  — total opening angle to the goal
# ═══════════════════════════════════════════════════════════════════════════════

def generate_shot_position(
    shooter_position: str,
    tactic_width: int,
    rng: random.Random,
) -> Tuple[float, float]:
    """
    Sample (distance_m, angle_deg) from a position-specific distribution.

    Reference distribution (all open-play, two-foot):
      ST  : distance ~ N(12.5, 3.5),  angle ~ N(29°, 9°)
      SS  : distance ~ N(15.0, 4.0),  angle ~ N(25°, 9°)
      LW/RW : distance ~ N(16.5, 4.5), angle ~ N(17°, 7°)
      LM/RM : distance ~ N(17.5, 4.0), angle ~ N(17°, 6°)
      AM/CM : distance ~ N(20.5, 5.0), angle ~ N(21°, 8°)
      DM    : distance ~ N(24.0, 4.5), angle ~ N(17°, 6°)
      CB/FB : distance ~ N(22.0, 5.0), angle ~ N(17°, 7°)
    """
    width_factor = tactic_width / 100.0   # 0–1; wider → more angled shots

    params: Dict[str, Tuple[float, float, float, float]] = {
        # position : (dist_mu, dist_sigma, angle_mu, angle_sigma)
        "ST":  (12.5, 3.5, 29.0 - width_factor * 4,  9.0),
        "SS":  (15.0, 4.0, 25.0,                       9.0),
        "LW":  (16.5, 4.5, 17.0 + width_factor * 5,   7.0),
        "RW":  (16.5, 4.5, 17.0 + width_factor * 5,   7.0),
        "LM":  (17.5, 4.0, 17.0 + width_factor * 4,   6.0),
        "RM":  (17.5, 4.0, 17.0 + width_factor * 4,   6.0),
        "AM":  (19.0, 5.0, 22.0,                       8.0),
        "CM":  (21.5, 5.0, 20.0,                       8.0),
        "DM":  (24.0, 4.5, 16.0,                       6.0),
        "CB":  (23.0, 5.5, 16.0,                       7.0),
        "LB":  (21.0, 5.0, 16.0,                       7.0),
        "RB":  (21.0, 5.0, 16.0,                       7.0),
        "LWB": (20.0, 4.5, 17.0,                       7.0),
        "RWB": (20.0, 4.5, 17.0,                       7.0),
        "GK":  (25.0, 5.0, 14.0,                       5.0),
    }
    d_mu, d_sig, a_mu, a_sig = params.get(
        shooter_position, (20.0, 5.0, 20.0, 8.0)
    )

    distance_m = _clamp(rng.gauss(d_mu, d_sig), 4.0, 35.0)
    angle_deg  = _clamp(rng.gauss(a_mu, a_sig), 4.0, 58.0)

    return round(distance_m, 1), round(angle_deg, 1)


# ═══════════════════════════════════════════════════════════════════════════════
# 7.  BASE xG FROM POSITION
#     Logistic regression model — coefficients calibrated to StatsBomb open-play
#     shot data (RESEARCH §5: "A simple distance+angle+body-part model gets
#     ~0.89 correlation with StatsBomb's own xG").
#
#     Model:  log-odds = β0 + β1·distance + β2·angle
#             β0 = −0.80,  β1 = −0.15,  β2 = +0.060
#             is_header adds −1.10 to log-odds
#
#     Calibration checks (open-play):
#       Close range  d=7m,  a=40°:  xG ≈ 0.63
#       Central box  d=11m, a=37°:  xG ≈ 0.44
#       Edge of box  d=18m, a=23°:  xG ≈ 0.11
#       Long shot    d=25m, a=15°:  xG ≈ 0.03
#       Header       d=8m,  a=35°:  xG ≈ 0.27
# ═══════════════════════════════════════════════════════════════════════════════

def base_xg_from_position(
    distance_m: float,
    angle_deg:  float,
    is_header:  bool = False,
) -> float:
    """
    Position-only xG.  Returns probability in [0.02, 0.93].
    Player quality is NOT applied here — see adjusted_xg().
    """
    log_odds = -0.80 - 0.15 * distance_m + 0.060 * angle_deg
    if is_header:
        log_odds -= 1.10   # headers ~55% harder to convert (body-part factor)

    return _clamp(_sigmoid(log_odds), 0.02, 0.93)


# ═══════════════════════════════════════════════════════════════════════════════
# 8.  ADJUSTED xG
#     Applies shooter quality + pressure + goalkeeper quality
#     to the position-only base xG (RESEARCH §3B execution-stage formula).
#
#     Design: all three factors are multiplicative, centered at 1.0 for
#     "average" players (attributes ≈ 50).  Each factor allows ±25%
#     swing so the total swing is ±75% in extreme cases — enough to
#     differentiate elite finisher vs weak keeper without making physics
#     irrelevant (RESEARCH §2: guard against attribute dominance).
# ═══════════════════════════════════════════════════════════════════════════════

def adjusted_xg(
    base_xg:        float,
    shooter:        PlayerSnapshot,
    goalkeeper:     PlayerSnapshot,
    under_pressure: bool,
    is_long_shot:   bool,
) -> float:
    """
    Final per-shot goal probability, ready for a Bernoulli trial.

    Attacker factor (0.75–1.25):
      long shots: long_shots(0.50) + composure(0.25) + shot_power(0.25)
      otherwise:  finishing(0.55)  + composure(0.30) + shot_power(0.15)

    Goalkeeper factor (0.75–1.25):  high keeper REDUCES xG.
      gk_reflexes(0.45) + gk_positioning(0.30) + gk_one_on_one(0.25)

    Pressure multiplier (0.73 if under pressure, 1.0 otherwise).
    """
    # ── Attacker quality ─────────────────────────────────────────────────
    if is_long_shot:
        atk_composite = _wmean([
            (_eff(shooter, "long_shots"),  0.50),
            (_eff(shooter, "composure"),   0.25),
            (_eff(shooter, "shot_power"),  0.25),
        ])
    else:
        atk_composite = _wmean([
            (_eff(shooter, "finishing"),   0.55),
            (_eff(shooter, "composure"),   0.30),
            (_eff(shooter, "shot_power"),  0.15),
        ])
    # Factor: 0.75 at attr=1, 1.00 at attr~50, 1.25 at attr=99
    atk_factor = 0.75 + (atk_composite / 99.0) * 0.50

    # ── Goalkeeper quality (inverted: higher keeper → lower xG) ──────────
    gk_composite = _wmean([
        (_eff(goalkeeper, "gk_reflexes"),    0.45),
        (_eff(goalkeeper, "gk_positioning"), 0.30),
        (_eff(goalkeeper, "gk_one_on_one"),  0.25),
    ])
    # Factor: 1.25 at gk=1, 1.00 at gk~50, 0.75 at gk=99
    gk_factor = 1.25 - (gk_composite / 99.0) * 0.50

    # ── Pressure ─────────────────────────────────────────────────────────
    pressure_mult = 0.73 if under_pressure else 1.00

    xg = base_xg * atk_factor * pressure_mult * gk_factor
    return _clamp(round(xg, 3), 0.01, 0.97)


# ═══════════════════════════════════════════════════════════════════════════════
# 9.  COORDINATE CONVERSION
#     Convert (distance_m, angle_deg) → normalized pitch (x, y) in 0–100.
#     x=100 = opponent goal line;  y=50 = longitudinal centerline.
#     PITCH_LENGTH = 105m, PITCH_WIDTH = 68m (FIFA standard).
# ═══════════════════════════════════════════════════════════════════════════════

_PITCH_LENGTH = 105.0
_PITCH_WIDTH  =  68.0

def coords_from_shot(
    distance_m: float,
    angle_deg:  float,
    rng:        random.Random,
) -> Tuple[int, int]:
    """
    Convert shot position to normalized pitch coordinates.
    Shot side (left/right of center) is sampled uniformly.
    """
    # x: how far from own goal line?  opponent goal = x_real = PITCH_LENGTH
    x_real = _PITCH_LENGTH - distance_m
    x_norm = int(round(x_real / _PITCH_LENGTH * 100))
    x_norm = _clamp(x_norm, 60, 100)

    # y: lateral position.  max_lateral at this distance+angle
    half_angle = math.radians(angle_deg / 2.0)
    max_lateral = distance_m * math.tan(half_angle)       # metres from centre
    lateral = rng.uniform(-max_lateral * 0.7, max_lateral * 0.7)
    y_real = _PITCH_WIDTH / 2.0 + lateral
    y_norm = int(round(y_real / _PITCH_WIDTH * 100))
    y_norm = _clamp(y_norm, 5, 95)

    return int(x_norm), int(y_norm)


def random_midfield_coords(rng: random.Random) -> Tuple[int, int]:
    """Random coordinates in the midfield/build-up zone (x: 35–75, y: 15–85)."""
    return rng.randint(35, 75), rng.randint(15, 85)


def random_defensive_coords(rng: random.Random) -> Tuple[int, int]:
    """Coordinates in the defensive third (x: 15–45)."""
    return rng.randint(15, 45), rng.randint(10, 90)


# ═══════════════════════════════════════════════════════════════════════════════
# 10. FOUL & CARD PROBABILITY
#     Aggressive / dirty players foul more.
#     Cards become more likely late in the game (pressure, fatigue).
# ═══════════════════════════════════════════════════════════════════════════════

def foul_prob(
    defender: PlayerSnapshot,
    attacker: PlayerSnapshot,
    minute:   int,
) -> float:
    """
    Probability that a defensive challenge results in a foul.

    Base 7.5%.  Rises with:
      • defender aggression
      • defender dirtiness
      • attacker agility / balance (harder to foul cleanly)
      • later in the match (tired legs, desperation)
    """
    agg_factor   = _eff(defender, "aggression") / 99.0
    dirty_factor = defender.dirtiness            / 99.0   # from PlayerSnapshot, not attributes
    # Agile attackers draw more fouls
    atk_agility = _eff(attacker, "agility") / 99.0
    atk_balance = _eff(attacker, "balance") / 99.0

    time_mult = 0.90 + minute / 90.0 * 0.22   # 0.90 at min 0, ~1.12 at min 90

    prob = (0.055
            + 0.060 * agg_factor
            + 0.025 * dirty_factor
            + 0.015 * atk_agility
            + 0.010 * atk_balance) * time_mult
    return _clamp(prob, 0.02, 0.30)


def yellow_card_prob(
    fouler:  PlayerSnapshot,
    minute:  int,
) -> float:
    """
    Probability a foul results in a yellow card.
    Late in the game and already on a yellow → higher probability.
    """
    agg   = _eff(fouler, "aggression") / 99.0
    dirty = fouler.dirtiness           / 99.0   # from PlayerSnapshot
    time  = 0.88 + minute / 90.0 * 0.22
    on_one_yellow = 1.40 if fouler.yellow_cards >= 1 else 1.0

    prob = (0.080 + 0.075 * agg + 0.035 * dirty) * time * on_one_yellow
    return _clamp(prob, 0.04, 0.42)


def red_card_prob(
    fouler:  PlayerSnapshot,
    minute:  int,
) -> float:
    """
    Probability a foul results in a straight red card.
    Separate from second-yellow logic (handled in engine).
    """
    agg   = _eff(fouler, "aggression") / 99.0
    dirty = fouler.dirtiness           / 99.0   # from PlayerSnapshot

    prob = 0.006 + 0.016 * agg + 0.010 * dirty
    return _clamp(prob, 0.002, 0.07)


# ═══════════════════════════════════════════════════════════════════════════════
# 11. TACKLE SUCCESS PROBABILITY
# ═══════════════════════════════════════════════════════════════════════════════

def tackle_success_prob(
    tackler:  PlayerSnapshot,
    dribbler: PlayerSnapshot,
    minute:   int,
) -> float:
    """
    Probability a tackle attempt wins the ball cleanly (without foul).
    RESEARCH §3B: RoboCup-style continuous probability shaping.
    """
    tackle_skill = _wmean([
        (_eff(tackler,  "standing_tackle"),  0.40),
        (_eff(tackler,  "anticipation"),      0.25),
        (_eff(tackler,  "positioning"),       0.20),
        (_eff(tackler,  "aggression"),        0.15),
    ]) / 99.0

    dribble_skill = _wmean([
        (_eff(dribbler, "dribbling"),    0.40),
        (_eff(dribbler, "agility"),      0.25),
        (_eff(dribbler, "balance"),      0.20),
        (_eff(dribbler, "acceleration"), 0.15),
    ]) / 99.0

    base = 0.50 + (tackle_skill - dribble_skill) * 0.80
    return _clamp(base, 0.15, 0.88)


# ═══════════════════════════════════════════════════════════════════════════════
# 12. KEEPER DISTRIBUTION / LONG BALL SUCCESS
# ═══════════════════════════════════════════════════════════════════════════════

def keeper_distribution_prob(gk: PlayerSnapshot) -> float:
    """Probability keeper successfully distributes the ball to a teammate."""
    skill = _wmean([
        (_eff(gk, "gk_kicking"),    0.50),
        (_eff(gk, "vision"),         0.30),
        (_eff(gk, "decisions"),      0.20),
    ]) / 99.0
    return _clamp(0.60 + skill * 0.38, 0.50, 0.97)
