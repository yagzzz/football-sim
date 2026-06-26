"""
career/development.py
──────────────────────
Player development & aging-decline backend service.

For each player, run once per season (end-of-season):
  1. Growth pass  — each of the 43 attributes may increase by +1
  2. Decline pass — aging players lose physical attributes first, then technical
  3. Recalculate current_overall from updated attributes
  4. Recalculate market value
  5. Log every change to player_attribute_history

All probability formulas are fully documented and tunable.
No hidden global multipliers — every delta has a logged reason.

Design (ARCHITECTURE.md §3E, RESEARCH §3B):
  • Growth is inspectable: "why did attribute grow?" → history reason='training' or 'match_growth'
  • Decline is inspectable: reason='aging_decline' or 'injury'
  • DevelopmentEngine.run_end_of_season() is the single public entry point.

Recommended usage (inside a transaction):
    engine = DevelopmentEngine()
    changes = engine.run_end_of_season(
        cur=cur, save_id=1, player_id=1001,
        season_label='2025/26', game_date=date(2026, 5, 30),
        season_avg_rating=7.2, matches_played=34,
        injury_weeks_missed=0, facility_level=18,
        training_focus_attr='finishing',
    )
"""

from __future__ import annotations

import math
import random
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

DBCursor = Any


# ═══════════════════════════════════════════════════════════════════════════════
# ATTRIBUTE TAXONOMY (43 attributes matched 1-to-1 with player_attributes table)
# ═══════════════════════════════════════════════════════════════════════════════

PHYSICAL_ATTRS: Set[str] = {
    "acceleration", "sprint_speed",
    "strength", "stamina", "jumping", "aggression", "natural_fitness",
}

TECHNICAL_ATTRS: Set[str] = {
    "finishing", "shot_power", "long_shots", "penalties", "volleys",
    "short_passing", "long_passing", "vision", "crossing", "curve",
    "dribbling", "ball_control", "agility", "balance", "first_touch",
    "marking", "standing_tackle", "sliding_tackle", "interceptions", "heading",
}

MENTAL_ATTRS: Set[str] = {
    "positioning", "composure", "work_rate_att", "work_rate_def",
    "decisions", "anticipation", "concentration", "leadership", "flair", "teamwork",
}

GK_ATTRS: Set[str] = {
    "gk_diving", "gk_handling", "gk_kicking",
    "gk_reflexes", "gk_positioning", "gk_one_on_one",
}

ALL_ATTRS: Set[str] = PHYSICAL_ATTRS | TECHNICAL_ATTRS | MENTAL_ATTRS | GK_ATTRS
assert len(ALL_ATTRS) == 43, f"Expected 43 attributes, got {len(ALL_ATTRS)}"


# ── Position-primary attributes (1.35× growth probability bonus) ─────────────
POSITION_PRIMARY: Dict[str, Set[str]] = {
    "GK":  {"gk_reflexes", "gk_diving", "gk_positioning", "gk_one_on_one",
             "gk_handling", "gk_kicking", "composure", "concentration"},
    "CB":  {"marking", "standing_tackle", "heading", "strength", "positioning",
             "anticipation", "concentration", "short_passing"},
    "LB":  {"marking", "crossing", "sprint_speed", "stamina", "standing_tackle",
             "first_touch", "acceleration"},
    "RB":  {"marking", "crossing", "sprint_speed", "stamina", "standing_tackle",
             "first_touch", "acceleration"},
    "LWB": {"crossing", "sprint_speed", "stamina", "dribbling", "standing_tackle",
             "acceleration", "agility"},
    "RWB": {"crossing", "sprint_speed", "stamina", "dribbling", "standing_tackle",
             "acceleration", "agility"},
    "DM":  {"standing_tackle", "positioning", "work_rate_def", "concentration",
             "strength", "interceptions", "short_passing"},
    "CM":  {"short_passing", "vision", "stamina", "decisions", "work_rate_att",
             "work_rate_def", "first_touch"},
    "AM":  {"vision", "short_passing", "decisions", "dribbling", "finishing",
             "first_touch", "flair"},
    "LM":  {"crossing", "sprint_speed", "dribbling", "stamina",
             "short_passing", "first_touch"},
    "RM":  {"crossing", "sprint_speed", "dribbling", "stamina",
             "short_passing", "first_touch"},
    "LW":  {"dribbling", "sprint_speed", "finishing", "crossing",
             "acceleration", "first_touch", "agility"},
    "RW":  {"dribbling", "sprint_speed", "finishing", "crossing",
             "acceleration", "first_touch", "agility"},
    "SS":  {"finishing", "short_passing", "composure", "positioning",
             "vision", "dribbling", "decisions"},
    "ST":  {"finishing", "shot_power", "positioning", "composure",
             "heading", "sprint_speed", "strength"},
}


# ── Overall calculation weights per position ──────────────────────────────────
# Defines which attributes contribute to current_overall and with what weight.
# Weights in each dict must sum to 1.0.
OVERALL_WEIGHTS: Dict[str, Dict[str, float]] = {
    "GK": {
        "gk_reflexes": 0.20, "gk_diving": 0.15, "gk_positioning": 0.15,
        "gk_one_on_one": 0.12, "gk_handling": 0.12, "gk_kicking": 0.08,
        "composure": 0.06, "concentration": 0.07, "decisions": 0.05,
    },
    "CB": {
        "marking": 0.14, "standing_tackle": 0.13, "heading": 0.11,
        "strength": 0.09, "positioning": 0.12, "anticipation": 0.10,
        "concentration": 0.09, "composure": 0.07, "stamina": 0.06,
        "sprint_speed": 0.05, "short_passing": 0.04,
    },
    "LB": {
        "marking": 0.10, "crossing": 0.12, "sprint_speed": 0.10,
        "stamina": 0.09, "standing_tackle": 0.10, "first_touch": 0.08,
        "short_passing": 0.08, "acceleration": 0.08, "work_rate_att": 0.07,
        "work_rate_def": 0.08, "positioning": 0.05, "vision": 0.05,
    },
    "RB": {
        "marking": 0.10, "crossing": 0.12, "sprint_speed": 0.10,
        "stamina": 0.09, "standing_tackle": 0.10, "first_touch": 0.08,
        "short_passing": 0.08, "acceleration": 0.08, "work_rate_att": 0.07,
        "work_rate_def": 0.08, "positioning": 0.05, "vision": 0.05,
    },
    "LWB": {
        "crossing": 0.13, "sprint_speed": 0.11, "stamina": 0.10,
        "dribbling": 0.10, "standing_tackle": 0.09, "acceleration": 0.09,
        "first_touch": 0.08, "work_rate_att": 0.08, "work_rate_def": 0.07,
        "agility": 0.08, "short_passing": 0.07,
    },
    "RWB": {
        "crossing": 0.13, "sprint_speed": 0.11, "stamina": 0.10,
        "dribbling": 0.10, "standing_tackle": 0.09, "acceleration": 0.09,
        "first_touch": 0.08, "work_rate_att": 0.08, "work_rate_def": 0.07,
        "agility": 0.08, "short_passing": 0.07,
    },
    "DM": {
        "standing_tackle": 0.13, "positioning": 0.12, "work_rate_def": 0.11,
        "concentration": 0.10, "strength": 0.09, "interceptions": 0.10,
        "short_passing": 0.08, "stamina": 0.09, "anticipation": 0.09,
        "composure": 0.06, "vision": 0.03,
    },
    "CM": {
        "short_passing": 0.13, "vision": 0.11, "stamina": 0.10,
        "decisions": 0.10, "work_rate_att": 0.08, "work_rate_def": 0.08,
        "first_touch": 0.08, "composure": 0.07, "long_passing": 0.07,
        "anticipation": 0.07, "concentration": 0.07, "teamwork": 0.04,
    },
    "AM": {
        "vision": 0.13, "short_passing": 0.11, "decisions": 0.10,
        "dribbling": 0.10, "finishing": 0.09, "first_touch": 0.09,
        "flair": 0.07, "composure": 0.08, "ball_control": 0.08,
        "work_rate_att": 0.07, "agility": 0.05, "teamwork": 0.03,
    },
    "LM": {
        "crossing": 0.12, "sprint_speed": 0.11, "dribbling": 0.11,
        "stamina": 0.10, "short_passing": 0.09, "first_touch": 0.09,
        "acceleration": 0.08, "work_rate_att": 0.08, "finishing": 0.07,
        "agility": 0.07, "ball_control": 0.05, "vision": 0.03,
    },
    "RM": {
        "crossing": 0.12, "sprint_speed": 0.11, "dribbling": 0.11,
        "stamina": 0.10, "short_passing": 0.09, "first_touch": 0.09,
        "acceleration": 0.08, "work_rate_att": 0.08, "finishing": 0.07,
        "agility": 0.07, "ball_control": 0.05, "vision": 0.03,
    },
    "LW": {
        "dribbling": 0.13, "sprint_speed": 0.11, "finishing": 0.11,
        "crossing": 0.09, "acceleration": 0.10, "first_touch": 0.08,
        "agility": 0.08, "ball_control": 0.08, "composure": 0.07,
        "flair": 0.06, "work_rate_att": 0.05, "positioning": 0.04,
    },
    "RW": {
        "dribbling": 0.13, "sprint_speed": 0.11, "finishing": 0.11,
        "crossing": 0.09, "acceleration": 0.10, "first_touch": 0.08,
        "agility": 0.08, "ball_control": 0.08, "composure": 0.07,
        "flair": 0.06, "work_rate_att": 0.05, "positioning": 0.04,
    },
    "SS": {
        "finishing": 0.14, "short_passing": 0.10, "composure": 0.11,
        "positioning": 0.11, "vision": 0.09, "dribbling": 0.09,
        "decisions": 0.09, "first_touch": 0.08, "shot_power": 0.07,
        "work_rate_att": 0.06, "sprint_speed": 0.04, "anticipation": 0.02,
    },
    "ST": {
        "finishing": 0.17, "shot_power": 0.10, "positioning": 0.12,
        "composure": 0.11, "heading": 0.09, "sprint_speed": 0.08,
        "strength": 0.07, "first_touch": 0.07, "decisions": 0.07,
        "anticipation": 0.06, "work_rate_att": 0.04, "volleys": 0.02,
    },
}
# Fallback for unknown positions
OVERALL_WEIGHTS["DEFAULT"] = {
    "short_passing": 0.10, "vision": 0.09, "finishing": 0.09,
    "decisions": 0.09, "composure": 0.08, "positioning": 0.08,
    "stamina": 0.07, "concentration": 0.07, "work_rate_att": 0.07,
    "sprint_speed": 0.07, "marking": 0.06, "standing_tackle": 0.06,
    "first_touch": 0.07,
}


# ═══════════════════════════════════════════════════════════════════════════════
# DEVELOPMENT ENGINE
# ═══════════════════════════════════════════════════════════════════════════════

class DevelopmentEngine:
    """
    Runs end-of-season development and aging for a single player.

    Mathematical model:
    ──────────────────
    P(attribute grows by 1) =
        base_rate × age_growth_factor × rating_quality_factor
        × facility_factor × potential_headroom_factor
        × position_primary_bonus × training_focus_bonus

    P(attribute declines by 1) = age_decline_factor(attr_type)
        × injury_weakness_factor

    With base_rate = 0.18, a typical 21-year-old at a top-20 facility
    with a 7.5 season average rating and 20 OVR points of headroom has:
        P(grow) ≈ 0.18 × 1.38 × 1.4 × (0.5+1.0) × 0.80 × 1.0 ≈ 0.42 per attribute
    Over 43 attributes: ~18 attribute points per season → matches FM/EA rates for
    elite young prospects.

    An average 28-year-old (attr=75, potential=77) at a mid facility:
        P(grow) ≈ 0.18 × 0.32 × 1.0 × 0.75 × 0.60 ≈ 0.026 per attr → ~1 growth point/season
    Physical decline for same player (29, physical attrs): ~8% each → 7 × 0.08 = ~0.56 declines
    Net: roughly plateau at age 28–30.
    """

    def run_end_of_season(
        self,
        cur:                   DBCursor,
        save_id:               int,
        player_id:             int,
        season_label:          str,
        game_date:             date,
        season_avg_rating:     float,   # average match_player_stat.rating for season
        matches_played:        int,     # number of appearances
        injury_weeks_missed:   int,     # injury disruption (reduces facility effect)
        facility_level:        int,     # 1–20 from club_facility('training').level
        training_focus_attr:   Optional[str] = None,   # optional focused attribute
        rng_seed:              Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Apply one season's worth of development + decline to a player.
        Returns list of attribute-change dicts (ready for player_attribute_history insert).

        All changes are applied to player_attributes immediately.
        player.current_overall is recalculated at the end.
        """
        rng = random.Random(rng_seed)

        # ── Fetch player data ─────────────────────────────────────────────
        cur.execute(
            """
            SELECT p.current_overall, p.potential, p.consistency,
                   p.injury_proneness, p.status,
                   per.birth_date,
                   pa.*
            FROM   player      p
            JOIN   person      per ON per.person_id = p.player_id
            JOIN   player_attributes pa ON pa.player_id = p.player_id
            WHERE  p.player_id = %s AND p.save_id = %s
            """,
            (player_id, save_id),
        )
        row = dict(cur.fetchone())

        birth_date: date = row["birth_date"]
        age = (
            game_date.year - birth_date.year
            - ((game_date.month, game_date.day) < (birth_date.month, birth_date.day))
        )

        overall   = row["current_overall"]
        potential = row["potential"]
        consistency = row["consistency"]

        # Determine player position for primary-attr bonus
        cur.execute(
            """
            SELECT position_code
            FROM   player_position
            WHERE  player_id = %s
            ORDER  BY proficiency DESC
            LIMIT  1
            """,
            (player_id,),
        )
        pos_row = cur.fetchone()
        position = pos_row["position_code"] if pos_row else "CM"
        primary_attrs = POSITION_PRIMARY.get(position, set())
        is_gk = (position == "GK")

        # Factor: how many matches played (< 10 appearances → reduced benefit)
        activity_factor = min(1.0, matches_played / 25.0)

        changes: List[Dict[str, Any]] = []

        # ── Growth pass ───────────────────────────────────────────────────
        for attr in ALL_ATTRS:
            current_val = row.get(attr, 50)
            if not isinstance(current_val, (int, float)):
                continue
            current_val = int(current_val)

            # GK attributes only grow for GKs (and vice versa for outfield)
            if attr in GK_ATTRS and not is_gk:
                continue   # outfield players don't develop GK attributes
            if attr not in GK_ATTRS and is_gk and attr in PHYSICAL_ATTRS:
                # GKs still develop physical attrs, but at half rate
                pass  # handled by lower base rate in _growth_probability

            prob = self._growth_probability(
                attr=attr,
                current_val=current_val,
                age=age,
                potential=potential,
                season_avg_rating=season_avg_rating,
                facility_level=facility_level,
                activity_factor=activity_factor,
                consistency=consistency,
                is_primary=(attr in primary_attrs),
                is_training_focus=(attr == training_focus_attr),
                is_gk=is_gk,
            )

            if prob > 0.0 and rng.random() < prob:
                new_val = min(99, current_val + 1)
                if new_val != current_val:
                    reason = "training" if attr == training_focus_attr else "match_growth"
                    changes.append(self._make_change(
                        player_id, save_id, game_date,
                        attr, current_val, new_val, reason,
                    ))

        # ── Decline pass ──────────────────────────────────────────────────
        for attr in ALL_ATTRS:
            current_val = int(row.get(attr, 50) or 50)
            if attr in GK_ATTRS and not is_gk:
                continue

            prob = self._decline_probability(
                attr=attr,
                age=age,
                injury_weeks_missed=injury_weeks_missed,
            )

            if prob > 0.0 and rng.random() < prob:
                # Check: don't decline below the attribute's "floor" (1)
                new_val = max(1, current_val - 1)
                if new_val != current_val:
                    changes.append(self._make_change(
                        player_id, save_id, game_date,
                        attr, current_val, new_val, "aging_decline",
                    ))

        # ── Apply all changes in one bulk update ──────────────────────────
        if changes:
            self._apply_attribute_changes(cur, player_id, changes)
            self._log_attribute_history(cur, changes)

        # ── Recalculate overall ───────────────────────────────────────────
        new_overall = self.recalculate_overall(cur, save_id, player_id, position)

        # ── Recalculate market value ──────────────────────────────────────
        from .transfer_manager import update_player_value
        update_player_value(cur, save_id, player_id, position)

        return changes

    # ─────────────────────────────────────────────────────────────────────
    # GROWTH PROBABILITY FORMULA
    # ─────────────────────────────────────────────────────────────────────

    def _growth_probability(
        self,
        attr:               str,
        current_val:        int,
        age:                int,
        potential:          int,
        season_avg_rating:  float,
        facility_level:     int,
        activity_factor:    float,  # 0.0–1.0 based on matches played
        consistency:        int,    # 1–99; inconsistent players show more variance
        is_primary:         bool,   # position-primary attribute bonus
        is_training_focus:  bool,   # active training plan
        is_gk:              bool,
        injury_weeks_missed: int = 0,   # weeks missed due to injury this season
    ) -> float:
        """
        P(attribute grows by +1 this season).

        base_rate = 0.18  (18% under perfectly average conditions)
        """
        # Hard cap: cannot grow above potential
        if current_val >= potential:
            return 0.0
        # Nearly there: slow dramatically (within 3 points of potential)
        if current_val >= potential - 3:
            headroom_factor = 0.15
        elif current_val >= potential - 8:
            headroom_factor = 0.35 + (potential - current_val - 3) / 5.0 * 0.45
        else:
            headroom_factor = 0.80 + min(0.20, (potential - current_val - 8) / 30.0 * 0.20)

        # ── Age factor (RESEARCH §3D: ground initial attributes in data) ──
        age_factor = _age_growth_factor(age)

        # ── Rating quality factor ─────────────────────────────────────────
        rating_factor = _rating_quality_factor(season_avg_rating)

        # ── Facility factor: level 1 → 0.50, level 10 → 1.00, level 20 → 1.50 ──
        facility_factor = 0.50 + (facility_level / 20.0) * 1.00

        # ── Injury penalty: missing weeks reduces development ─────────────
        injury_penalty = max(0.0, 1.0 - (injury_weeks_missed / 35.0) * 0.40)

        # ── Position bonus ────────────────────────────────────────────────
        pos_factor = 1.35 if is_primary else 1.00

        # ── Training focus bonus (attribute targeted in training_plan) ────
        train_factor = 1.60 if is_training_focus else 1.00

        # ── Mental attributes can grow slightly even in older players ──────
        if attr in MENTAL_ATTRS and age >= 28:
            age_factor = max(age_factor, 0.18)  # leadership/decisions resist aging

        # ── GK specific: non-pace physical attrs at half rate for GKs ─────
        if is_gk and attr in {"sprint_speed", "acceleration", "jumping"}:
            pos_factor *= 0.50

        # ── Consistency modulates variance (not mean) — but high consistency
        # means the player reliably gets near their best → slight growth bonus
        consistency_factor = 0.90 + (consistency / 99.0) * 0.20   # 0.90–1.10

        base_rate = 0.18

        prob = (
            base_rate
            * age_factor
            * rating_factor
            * facility_factor
            * headroom_factor
            * activity_factor
            * injury_penalty
            * pos_factor
            * train_factor
            * consistency_factor
        )

        return max(0.0, min(0.92, prob))

    # ─────────────────────────────────────────────────────────────────────
    # DECLINE PROBABILITY FORMULA
    # ─────────────────────────────────────────────────────────────────────

    def _decline_probability(
        self,
        attr:                str,
        age:                 int,
        injury_weeks_missed: int,
    ) -> float:
        """
        P(attribute declines by -1 this season).

        Physical attributes decline from age 29.
        Technical attributes decline from age 32.
        Mental attributes decline from age 35 (and grow until then).

        Injury-prone seasons accelerate physical decline.
        """
        if attr in PHYSICAL_ATTRS:
            base = _physical_decline(age)
            # Each injury week adds slight extra physical decay
            injury_boost = min(0.15, injury_weeks_missed * 0.008)
            return min(0.80, base + injury_boost)

        elif attr in TECHNICAL_ATTRS:
            return _technical_decline(age)

        elif attr in MENTAL_ATTRS:
            return _mental_decline(age)

        elif attr in GK_ATTRS:
            # GK reflex-based attrs decline like physical; technique-based like technical
            if attr in {"gk_reflexes", "gk_diving"}:
                return _physical_decline(age)
            else:
                return _technical_decline(age)

        return 0.0

    # ─────────────────────────────────────────────────────────────────────
    # RECALCULATE OVERALL
    # ─────────────────────────────────────────────────────────────────────

    def recalculate_overall(
        self,
        cur:       DBCursor,
        save_id:   int,
        player_id: int,
        position:  str,
    ) -> int:
        """
        Compute and persist current_overall from weighted attribute composite.
        Returns the new overall value.
        """
        cur.execute(
            "SELECT * FROM player_attributes WHERE player_id = %s",
            (player_id,),
        )
        attrs = dict(cur.fetchone())

        weights = OVERALL_WEIGHTS.get(position) or OVERALL_WEIGHTS["DEFAULT"]
        weighted_sum = sum(
            attrs.get(attr, 50) * w for attr, w in weights.items()
        )
        new_overall = max(1, min(99, round(weighted_sum)))

        cur.execute(
            "UPDATE player SET current_overall = %s WHERE player_id = %s AND save_id = %s",
            (new_overall, player_id, save_id),
        )
        return new_overall

    # ─────────────────────────────────────────────────────────────────────
    # INJURY-BASED TEMPORARY DECLINE
    # ─────────────────────────────────────────────────────────────────────

    def apply_injury_attribute_impact(
        self,
        cur:          DBCursor,
        save_id:      int,
        player_id:    int,
        severity:     str,   # 'minor' | 'moderate' | 'severe' | 'career'
        game_date:    date,
        rng_seed:     Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Severe or career-ending injuries reduce physical attributes permanently.
        Minor/moderate injuries do NOT cause permanent attribute loss
        (temporary form/condition drops are handled in player_dynamic_state).

        Probabilities of permanent decline per physical attribute:
          minor:    0%
          moderate: 2%
          severe:   12%
          career:   35%
        """
        decline_prob = {
            "minor":    0.00,
            "moderate": 0.02,
            "severe":   0.12,
            "career":   0.35,
        }.get(severity, 0.0)

        if decline_prob == 0.0:
            return []

        rng = random.Random(rng_seed)
        changes: List[Dict[str, Any]] = []

        cur.execute(
            "SELECT * FROM player_attributes WHERE player_id = %s",
            (player_id,),
        )
        attrs = dict(cur.fetchone())

        # Only physical attributes are at risk from injury
        for attr in PHYSICAL_ATTRS:
            current_val = int(attrs.get(attr, 50) or 50)
            if current_val <= 1:
                continue
            if rng.random() < decline_prob:
                new_val = max(1, current_val - 1)
                changes.append(self._make_change(
                    player_id, save_id, game_date,
                    attr, current_val, new_val, "injury",
                ))

        if changes:
            self._apply_attribute_changes(cur, player_id, changes)
            self._log_attribute_history(cur, changes)

        return changes

    # ─────────────────────────────────────────────────────────────────────
    # BULK SEASON PROCESSING  (process multiple players at once)
    # ─────────────────────────────────────────────────────────────────────

    def run_squad_development(
        self,
        cur:           DBCursor,
        save_id:       int,
        club_id:       int,
        season_label:  str,
        game_date:     date,
    ) -> Dict[int, List[Dict[str, Any]]]:
        """
        Run development for all players currently at club_id.
        Fetches per-player average rating, matches played, and training focus
        from the season's match_player_stat + training_plan tables automatically.

        Returns {player_id: [changes]} dict.
        """
        # Training facility level for this club
        cur.execute(
            """
            SELECT level FROM club_facility
            WHERE  club_id = %s AND type = 'training'
            """,
            (club_id,),
        )
        fac_row = cur.fetchone()
        facility_level = int(fac_row["level"]) if fac_row else 5

        # All active players at this club
        cur.execute(
            """
            SELECT p.player_id,
                   pp.position_code     AS position,
                   COUNT(mps.match_id)  AS matches_played,
                   COALESCE(AVG(mps.rating), 6.0) AS avg_rating
            FROM   player             p
            JOIN   player_position    pp ON pp.player_id = p.player_id
            LEFT   JOIN match_player_stat mps ON mps.player_id = p.player_id
            WHERE  p.current_club_id = %s
              AND  p.save_id         = %s
              AND  p.status NOT IN ('retired')
            GROUP  BY p.player_id, pp.position_code
            ORDER  BY pp.proficiency DESC
            """,
            (club_id, save_id),
        )
        squad_rows = cur.fetchall()

        # Dedup: keep highest-proficiency position per player
        seen: Dict[int, dict] = {}
        for row in squad_rows:
            pid = row["player_id"]
            if pid not in seen:
                seen[pid] = dict(row)

        # Training plan focus attributes per player
        cur.execute(
            """
            SELECT player_id, focus_attr
            FROM   training_plan
            WHERE  save_id  = %s
              AND  club_id  = %s
              AND  end_date >= %s
            """,
            (save_id, club_id, game_date),
        )
        training_focus: Dict[int, str] = {
            row["player_id"]: row["focus_attr"] for row in cur.fetchall()
            if row["player_id"] is not None
        }

        results: Dict[int, List[Dict[str, Any]]] = {}
        for pid, pdata in seen.items():
            changes = self.run_end_of_season(
                cur=cur,
                save_id=save_id,
                player_id=pid,
                season_label=season_label,
                game_date=game_date,
                season_avg_rating=float(pdata["avg_rating"] or 6.0),
                matches_played=int(pdata["matches_played"] or 0),
                injury_weeks_missed=0,   # caller can pre-populate from injury table
                facility_level=facility_level,
                training_focus_attr=training_focus.get(pid),
                rng_seed=pid ^ hash(season_label),   # deterministic per player per season
            )
            results[pid] = changes

        return results

    # ─────────────────────────────────────────────────────────────────────
    # PRIVATE HELPERS
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _make_change(
        player_id: int, save_id: int, game_date: date,
        attr: str, old_val: int, new_val: int, reason: str,
    ) -> Dict[str, Any]:
        return {
            "save_id":        save_id,
            "player_id":      player_id,
            "game_date":      game_date,
            "attribute_name": attr,
            "old_value":      old_val,
            "new_value":      new_val,
            "reason":         reason,
        }

    @staticmethod
    def _apply_attribute_changes(
        cur: DBCursor, player_id: int, changes: List[Dict[str, Any]]
    ) -> None:
        """
        Bulk-update player_attributes for all changed attributes.
        Uses a CASE expression so all changes land in a single SQL round-trip.
        """
        set_clauses = []
        params: List[Any] = []
        for ch in changes:
            set_clauses.append(f"{ch['attribute_name']} = %s")
            params.append(ch["new_value"])

        if not set_clauses:
            return

        params.append(player_id)
        sql = (
            "UPDATE player_attributes SET "
            + ", ".join(set_clauses)
            + ", updated_at = NOW() WHERE player_id = %s"
        )
        cur.execute(sql, params)

    @staticmethod
    def _log_attribute_history(
        cur: DBCursor, changes: List[Dict[str, Any]]
    ) -> None:
        """
        Bulk-insert into player_attribute_history.
        Every change is logged (ARCHITECTURE §3E: no hidden mechanics).
        """
        if not changes:
            return
        values_clauses = []
        params: List[Any] = []
        for ch in changes:
            values_clauses.append("(%s, %s, %s, %s, %s, %s, %s)")
            params.extend([
                ch["save_id"], ch["player_id"], ch["game_date"],
                ch["attribute_name"], ch["old_value"], ch["new_value"],
                ch["reason"],
            ])
        sql = (
            "INSERT INTO player_attribute_history "
            "(save_id, player_id, game_date, attribute_name, old_value, new_value, reason) "
            "VALUES " + ", ".join(values_clauses)
        )
        cur.execute(sql, params)


# ═══════════════════════════════════════════════════════════════════════════════
# PURE MATH HELPERS  (module-level for testability)
# ═══════════════════════════════════════════════════════════════════════════════

def _age_growth_factor(age: int) -> float:
    """
    How fast does a player of this age absorb training?

    Age curve (peak ~20–21):
      16 → 1.07   rising phase
      20 → 1.35   peak
      21 → 1.42   absolute peak
      24 → 1.18   still good
      26 → 0.76   declining
      28 → 0.36   slow
      30 → 0.10   very slow
      33 → 0.025  minimal
      35+ → ≈0   almost none
    """
    if age <= 16:
        return 1.07
    elif age <= 21:
        return 1.07 + (age - 16) * 0.07       # 1.07 → 1.42
    elif age <= 24:
        return 1.42 - (age - 21) * 0.08       # 1.42 → 1.18
    elif age <= 28:
        return 1.18 - (age - 24) * 0.205      # 1.18 → 0.36
    elif age <= 30:
        return 0.36 - (age - 28) * 0.13       # 0.36 → 0.10
    elif age <= 33:
        return 0.10 - (age - 30) * 0.025      # 0.10 → 0.025
    else:
        return max(0.0, 0.025 - (age - 33) * 0.006)


def _rating_quality_factor(avg_rating: float) -> float:
    """
    How well did the player perform this season?

    Exceptional ratings (8.0+) mean the player is playing at the top of their
    ability → fastest growth.  Poor seasons (< 5.5) → barely grows.
    """
    if avg_rating >= 8.0:
        return 1.85
    elif avg_rating >= 7.5:
        return 1.45
    elif avg_rating >= 7.0:
        return 1.10
    elif avg_rating >= 6.5:
        return 0.85
    elif avg_rating >= 6.0:
        return 0.62
    elif avg_rating >= 5.5:
        return 0.42
    else:
        return 0.25    # very poor season — almost no development


def _physical_decline(age: int) -> float:
    """
    P(physical attribute declines −1 this season).

    Starts at 29, accelerates past 32, rapid past 35.
    """
    if age < 29:
        return 0.0
    elif age <= 31:
        return 0.08 + (age - 29) * 0.05     # 0.08 → 0.18
    elif age <= 33:
        return 0.18 + (age - 31) * 0.07     # 0.18 → 0.32
    elif age <= 36:
        return 0.32 + (age - 33) * 0.08     # 0.32 → 0.56
    else:
        return min(0.82, 0.56 + (age - 36) * 0.065)


def _technical_decline(age: int) -> float:
    """
    P(technical attribute declines −1 this season).

    Starts at 32, slower than physical.
    """
    if age < 32:
        return 0.0
    elif age <= 34:
        return 0.04 + (age - 32) * 0.03     # 0.04 → 0.10
    elif age <= 36:
        return 0.10 + (age - 34) * 0.05     # 0.10 → 0.20
    else:
        return min(0.60, 0.20 + (age - 36) * 0.05)


def _mental_decline(age: int) -> float:
    """
    P(mental attribute declines −1 this season).

    Mental attributes (leadership, decisions, composure) are the most
    durable — many players continue improving mentally until mid-30s.
    Decline starts only at 35.
    """
    if age < 35:
        return 0.0
    elif age <= 37:
        return 0.02 + (age - 35) * 0.02     # 0.02 → 0.06
    else:
        return min(0.45, 0.06 + (age - 37) * 0.04)
