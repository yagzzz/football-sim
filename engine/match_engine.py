"""
engine/match_engine.py
───────────────────────
The Match Engine — headless backend service.

Usage:
    from engine.match_engine import MatchEngine
    from engine.models import MatchTeam, PlayerSnapshot, ...

    engine = MatchEngine()
    result = engine.simulate(home_team, away_team, fixture_id=42, seed=12345)

    # result.events       → bulk-insert into match_event
    # result.player_stats → bulk-insert into match_player_stat
    # result.home_goals, result.away_goals, ... → UPDATE match_result

Design rules (ARCHITECTURE §1, RESEARCH §3):
  ─ 100 % headless: no DB calls, no print/log to stdout.
  ─ Deterministic given the same seed (matches match_result.seed).
  ─ Possession → Chance → Shot (xG) → Goal chain (RESEARCH §3A).
  ─ Two-stage attempt/execution probability per action (RESEARCH §3B).
  ─ Form/morale/fatigue effects via effective_attr(); no hidden multipliers.
  ─ All events are emitted as MatchEvent objects; application layer persists them.

Simulation loop calibration targets (per team, per 90 min):
  Passes       : 280 – 420
  Shots        : 10 – 18
  Goals        : 0 – 4  (avg ≈ 1.3, total ≈ 2.6 — matches real-world μ≈2.5–3.0)
  Fouls        :  8 – 18
  Yellow cards :  0 –  4
  Red cards    :  0 –  1  (rare)
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional, Tuple

from .models import (
    DEF_POSITIONS,
    FWD_POSITIONS,
    GK_POSITIONS,
    MID_POSITIONS,
    EventType,
    MatchEvent,
    MatchPlayerStat,
    MatchResult,
    MatchTeam,
    PlayerSnapshot,
)
from .probability import (
    adjusted_xg,
    base_xg_from_position,
    chance_creation_prob,
    coords_from_shot,
    foul_prob,
    generate_shot_position,
    keeper_distribution_prob,
    pass_completion_prob,
    possession_weight,
    random_defensive_coords,
    random_midfield_coords,
    red_card_prob,
    tackle_success_prob,
    yellow_card_prob,
)
from .rating import calculate_all_ratings


# ═══════════════════════════════════════════════════════════════════════════════
# CALIBRATION CONSTANTS
# Change these to adjust overall match intensity without touching formulas.
# ═══════════════════════════════════════════════════════════════════════════════

_SEQUENCES_PER_MINUTE = 4        # possession sequences per real minute
_HEADER_PROB          = 0.14     # P(shot is a header | chance)
_ON_TARGET_PROB       = 0.39     # P(shot on target | shot missed)
_ASSISTER_PROB        = 0.76     # P(there is an identifiable assister | chance)
_UNDER_PRESSURE_PROB  = 0.54     # P(shooter is under pressure | shot)
_LONG_PASS_PROB       = 0.24     # P(this build-up pass is a long ball)
_CORNER_AFTER_SAVE    = 0.46     # P(corner awarded after keeper save)
_OFFSIDE_PROB         = 0.09     # P(chance flagged offside before shot)
_INJURY_PER_FOUL      = 0.010    # P(injury caused by foul)
_SUB_BASE_PROB        = {        # P(making sub this minute) per window
    "early":  0.10,              # minutes 58–68
    "mid":    0.09,              # minutes 70–80
    "late":   0.07,              # minutes 82–88
}
_LOSING_SUB_BONUS     = 0.10     # extra sub probability when losing ≥2
_GK_KICKOUT_PASS_RATE = 2        # number of pass events per GK distribution
_HOME_ADVANTAGE_CROWD = 0.03     # crowd noise slightly boosts home morale composure
_DESPERATION_FACTOR   = 0.025    # extra chance_prob added per goal deficit after min 70


class MatchEngine:
    """
    Stateless simulation class.  One instance can be reused across many matches.
    All match state lives inside the simulate() call frame — thread-safe.
    """

    # ── Public API ──────────────────────────────────────────────────────────

    def simulate(
        self,
        home_team:  MatchTeam,
        away_team:  MatchTeam,
        fixture_id: int,
        seed:       int,
        attendance: Optional[int] = None,
    ) -> MatchResult:
        """
        Run a full 90-minute (+ stoppage time) simulation.

        Parameters
        ----------
        home_team, away_team : MatchTeam
            Fully-populated team bundles from the application layer.
        fixture_id : int
            Matches fixture.fixture_id in the DB (used as match_id on events).
        seed : int
            RNG seed stored in match_result.seed for deterministic replay.
        attendance : int | None
            Stadium attendance (cosmetic; passed through to MatchResult).

        Returns
        -------
        MatchResult
            All events and per-player stats ready for DB bulk insert.
        """
        rng = random.Random(seed)
        self._fixture_id = fixture_id
        events: List[MatchEvent] = []

        # Stoppage time: 1–4 min in 1st half, 2–7 min in 2nd half.
        # More goals + more subs = more stoppage.
        stoppage_1st = rng.randint(1, 4)
        stoppage_2nd = rng.randint(2, 7)
        total_minutes = 90 + stoppage_2nd

        # ── Minute-by-minute loop ─────────────────────────────────────────
        for minute in range(1, total_minutes + 1):

            # Half-time recovery (applied once at start of 2nd half)
            if minute == 46:
                self._halftime_recovery(home_team)
                self._halftime_recovery(away_team)

            # Tactical desperation: losing team pushes harder after minute 70
            home_desperation = self._desperation(home_team, away_team, minute)
            away_desperation = self._desperation(away_team, home_team, minute)

            # Simulate sequences for this minute
            for _ in range(_SEQUENCES_PER_MINUTE):
                # ── Possession determination ──────────────────────────────
                w_home = possession_weight(home_team, minute)
                w_away = possession_weight(away_team, minute)
                is_home_attack = rng.random() < w_home / (w_home + w_away)

                atk = home_team if is_home_attack else away_team
                dfn = away_team if is_home_attack else home_team
                desp = home_desperation if is_home_attack else away_desperation

                seq_events = self._simulate_sequence(atk, dfn, minute, desp, rng)
                events.extend(seq_events)

            # ── Fatigue accumulation (once per minute for all on-pitch) ───
            self._accumulate_fatigue(home_team, minute)
            self._accumulate_fatigue(away_team, minute)

            # ── Substitutions ─────────────────────────────────────────────
            sub_events = self._check_substitutions(
                home_team, away_team, minute, total_minutes, rng
            )
            events.extend(sub_events)

        # ── Post-match aggregates ────────────────────────────────────────
        home_xg    = sum(
            e.xg or 0.0 for e in events
            if e.team_club_id == home_team.club_id
            and e.event_type in (EventType.SHOT, EventType.HEADER, EventType.GOAL)
        )
        away_xg    = sum(
            e.xg or 0.0 for e in events
            if e.team_club_id == away_team.club_id
            and e.event_type in (EventType.SHOT, EventType.HEADER, EventType.GOAL)
        )
        home_shots = sum(
            1 for e in events
            if e.team_club_id == home_team.club_id
            and e.event_type in (EventType.SHOT, EventType.HEADER, EventType.GOAL)
        )
        away_shots = sum(
            1 for e in events
            if e.team_club_id == away_team.club_id
            and e.event_type in (EventType.SHOT, EventType.HEADER, EventType.GOAL)
        )

        # Possession % from pass event counts
        hp = sum(1 for e in events
                 if e.team_club_id == home_team.club_id and e.event_type == EventType.PASS)
        ap = sum(1 for e in events
                 if e.team_club_id == away_team.club_id and e.event_type == EventType.PASS)
        possession_home_pct = int(100 * hp / (hp + ap)) if (hp + ap) > 0 else 50

        # ── Rating calculation ────────────────────────────────────────────
        ratings = calculate_all_ratings(home_team, away_team, total_minutes)

        # ── Compile MatchPlayerStat objects ───────────────────────────────
        player_stats = self._compile_player_stats(
            fixture_id, home_team, away_team, ratings, total_minutes
        )

        return MatchResult(
            fixture_id=fixture_id,
            home_goals=home_team.goals_scored,
            away_goals=away_team.goals_scored,
            home_xg=round(home_xg, 2),
            away_xg=round(away_xg, 2),
            home_shots=home_shots,
            away_shots=away_shots,
            possession_home_pct=possession_home_pct,
            attendance=attendance,
            extra_time=False,
            seed=seed,
            events=events,
            player_stats=player_stats,
        )

    # ── Sequence simulation ─────────────────────────────────────────────────

    def _simulate_sequence(
        self,
        atk:    MatchTeam,
        dfn:    MatchTeam,
        minute: int,
        desperation_bonus: float,
        rng:    random.Random,
    ) -> List[MatchEvent]:
        """
        One possession sequence (~15–20 s of real time).
        Phases: Pass attempt → Build-up check → Chance creation → Shot → Goal.
        Returns 0–6 events.
        """
        events: List[MatchEvent] = []
        mid = self._fixture_id

        # Offside trap intercepts the chance before it materialises
        if atk.tactic.offside_trap and rng.random() < _OFFSIDE_PROB:
            events.append(MatchEvent(
                match_id=mid, minute=minute, second=rng.randint(0, 59),
                team_club_id=dfn.club_id,
                event_type=EventType.OFFSIDE,
                outcome="offside",
            ))
            return events

        # ── Phase 1: Pass attempt ───────────────────────────────────────────
        passer = atk.weighted_choice(rng, lambda p: (
            p.attributes.short_passing + p.attributes.vision + p.attributes.work_rate_att
        ) / 3.0)

        is_long      = rng.random() < _LONG_PASS_PROB
        press_norm   = dfn.tactic.pressing_intensity / 100.0
        success      = rng.random() < pass_completion_prob(passer, press_norm, is_long, minute)

        px, py = random_midfield_coords(rng)
        events.append(MatchEvent(
            match_id=mid, minute=minute, second=rng.randint(0, 59),
            team_club_id=atk.club_id,
            event_type=EventType.PASS,
            player_id=passer.player_id,
            x=px, y=py,
            outcome="success" if success else "fail",
            detail={"is_long": is_long},
        ))
        passer.passes_attempted += 1
        if success:
            passer.passes_completed += 1

        if not success:
            # Turnover — interception or tackle
            interceptor = self._best_interceptor(dfn)
            if interceptor:
                events.append(MatchEvent(
                    match_id=mid, minute=minute, second=rng.randint(0, 59),
                    team_club_id=dfn.club_id,
                    event_type=EventType.INTERCEPTION,
                    player_id=interceptor.player_id,
                    outcome="success",
                ))
                interceptor.interceptions_made += 1
            # Possible foul during the challenge
            if dfn.outfield:
                fouler = self._pick_potential_fouler(dfn, rng)
                if passer and rng.random() < foul_prob(fouler, passer, minute):
                    foul_ev = self._generate_foul(dfn, atk, fouler, passer, minute, rng)
                    events.extend(foul_ev)
            return events

        # ── Build-up: 1–3 more passes before the chance roll ───────────────
        # This brings match-level pass totals into realistic range (700–900/game).
        extra_passes = rng.randint(1, 3)
        for _ in range(extra_passes):
            extra_passer = atk.weighted_choice(rng, lambda p: (
                p.attributes.short_passing + p.attributes.vision
            ) / 2.0)
            extra_is_long = rng.random() < 0.18
            extra_press   = dfn.tactic.pressing_intensity / 100.0
            extra_ok = rng.random() < pass_completion_prob(
                extra_passer, extra_press, extra_is_long, minute
            )
            epx, epy = random_midfield_coords(rng)
            events.append(MatchEvent(
                match_id=mid, minute=minute, second=rng.randint(0, 59),
                team_club_id=atk.club_id,
                event_type=EventType.PASS,
                player_id=extra_passer.player_id,
                x=epx, y=epy,
                outcome="success" if extra_ok else "fail",
                detail={"is_long": extra_is_long, "build_up": True},
            ))
            extra_passer.passes_attempted += 1
            if extra_ok:
                extra_passer.passes_completed += 1
            # NOTE: failed build-up pass does NOT terminate the sequence.
            # It represents a briefly-lost-but-contested ball, common in real football.
            # Possession truly changes only on the first-pass turnover above.

        # ── Phase 2: Chance creation roll ──────────────────────────────────
        ch_prob = chance_creation_prob(atk, dfn, minute, desperation_bonus)
        if rng.random() >= ch_prob:
            # Build-up stalled — possible defensive action in midfield
            if rng.random() < 0.12 and dfn.outfield:
                # Tackle attempt
                tackler = self._best_tackler(dfn)
                attacker_fwd = atk.weighted_choice(
                    rng, lambda p: p.attributes.dribbling + p.attributes.acceleration
                )
                t_success = rng.random() < tackle_success_prob(tackler, attacker_fwd, minute)
                tx, ty = random_midfield_coords(rng)
                events.append(MatchEvent(
                    match_id=mid, minute=minute, second=rng.randint(0, 59),
                    team_club_id=dfn.club_id,
                    event_type=EventType.TACKLE,
                    player_id=tackler.player_id,
                    secondary_player_id=attacker_fwd.player_id,
                    x=tx, y=ty,
                    outcome="success" if t_success else "fail",
                ))
                tackler.tackles_attempted += 1
                if t_success:
                    tackler.tackles_won += 1
            return events

        # ── Phase 3: Chance created — pick shooter ─────────────────────────
        shooter = atk.weighted_choice(rng, lambda p: (
            p.attributes.positioning
            + p.attributes.finishing
            + p.attributes.sprint_speed
        ) / 3.0 * (2.5 if p.is_forward else 1.2 if p.is_midfielder else 0.8))

        # Assister (key pass credit)
        assister: Optional[PlayerSnapshot] = None
        if rng.random() < _ASSISTER_PROB:
            pool = [p for p in atk.on_pitch if p.player_id != shooter.player_id]
            if pool:
                assister = rng.choice(pool)

        # Shot parameters
        distance_m, angle_deg = generate_shot_position(
            shooter.position, atk.tactic.width, rng
        )
        is_header     = (not shooter.is_gk) and rng.random() < _HEADER_PROB
        is_long_shot  = distance_m > 20.0
        under_pressure= rng.random() < _UNDER_PRESSURE_PROB

        # xG pipeline
        bxg = base_xg_from_position(distance_m, angle_deg, is_header)
        xg  = adjusted_xg(bxg, shooter, dfn.gk, under_pressure, is_long_shot)

        # Coordinates
        sx, sy = coords_from_shot(distance_m, angle_deg, rng)

        # Credit assister with key pass BEFORE resolving goal
        if assister:
            assister.key_passes += 1
            assister.xa_sum     += xg

        # Shot event (type is HEADER or SHOT)
        shot_type = EventType.HEADER if is_header else EventType.SHOT
        shot_second = rng.randint(0, 59)
        events.append(MatchEvent(
            match_id=mid, minute=minute, second=shot_second,
            team_club_id=atk.club_id,
            event_type=shot_type,
            player_id=shooter.player_id,
            secondary_player_id=assister.player_id if assister else None,
            x=sx, y=sy, xg=xg,
            outcome=None,   # set below
            detail={
                "distance_m":    round(distance_m, 1),
                "angle_deg":     round(angle_deg,  1),
                "is_header":     is_header,
                "under_pressure":under_pressure,
                "is_long_shot":  is_long_shot,
                "base_xg":       round(bxg, 3),
            },
        ))
        shooter.shots   += 1
        shooter.xg_sum  += xg

        # ── Phase 4: Goal resolution (Bernoulli trial on xG) ───────────────
        is_goal = rng.random() < xg

        if is_goal:
            events[-1].outcome = "goal"

            events.append(MatchEvent(
                match_id=mid, minute=minute, second=shot_second,
                team_club_id=atk.club_id,
                event_type=EventType.GOAL,
                player_id=shooter.player_id,
                secondary_player_id=assister.player_id if assister else None,
                x=sx, y=sy, xg=xg,
                detail={
                    "distance_m": round(distance_m, 1),
                    "angle_deg":  round(angle_deg,  1),
                    "is_header":  is_header,
                },
            ))
            shooter.goals          += 1
            shooter.shots_on_target += 1
            if assister:
                assister.assists += 1
            atk.goals_scored       += 1
            dfn.gk.gk_goals_conceded += 1

        else:
            # ── Miss: on-target (save) or off-target ─────────────────────
            on_target = rng.random() < _ON_TARGET_PROB
            if on_target:
                events[-1].outcome = "saved"
                shooter.shots_on_target += 1
                dfn.gk.saves += 1

                events.append(MatchEvent(
                    match_id=mid, minute=minute, second=shot_second,
                    team_club_id=dfn.club_id,
                    event_type=EventType.SAVE,
                    player_id=dfn.gk.player_id,
                    x=sx, y=sy,
                    outcome="success",
                    detail={"xg_saved": xg},
                ))

                # Corner after save
                if rng.random() < _CORNER_AFTER_SAVE:
                    events.append(MatchEvent(
                        match_id=mid, minute=minute,
                        second=min(59, shot_second + 5),
                        team_club_id=atk.club_id,
                        event_type=EventType.CORNER,
                        outcome=None,
                    ))
            else:
                # Wide / over
                events[-1].outcome = "wide" if rng.random() < 0.52 else "over"
                # Big chance missed tracking (xG > 0.35)
                if xg > 0.35:
                    shooter.big_chances_missed += 1

        # Possible foul on the shooter during the chance
        if not is_goal and rng.random() < 0.08 and dfn.outfield:
            fouler = self._pick_potential_fouler(dfn, rng)
            foul_ev = self._generate_foul(dfn, atk, fouler, shooter, minute, rng)
            events.extend(foul_ev)

        return events

    # ── Foul & card generation ──────────────────────────────────────────────

    def _generate_foul(
        self,
        fouler_team:  MatchTeam,
        fouled_team:  MatchTeam,
        fouler:       PlayerSnapshot,
        fouled:       PlayerSnapshot,
        minute:       int,
        rng:          random.Random,
    ) -> List[MatchEvent]:
        """Generate foul event + optional yellow/red card event."""
        events: List[MatchEvent] = []
        mid = self._fixture_id
        fx, fy = random_midfield_coords(rng)
        foul_second = rng.randint(0, 59)

        events.append(MatchEvent(
            match_id=mid, minute=minute, second=foul_second,
            team_club_id=fouler_team.club_id,
            event_type=EventType.FOUL,
            player_id=fouler.player_id,
            secondary_player_id=fouled.player_id,
            x=fx, y=fy,
            outcome="foul",
        ))
        fouler.fouls_committed += 1

        # Card decision
        y_prob = yellow_card_prob(fouler, minute)
        r_prob = red_card_prob(fouler, minute)
        roll   = rng.random()

        if fouler.yellow_cards >= 1 and roll < y_prob * 1.5:
            # Second yellow → automatic red
            fouler.yellow_cards += 1
            fouler.red_cards    += 1
            fouler.is_on_pitch   = False
            events.append(MatchEvent(
                match_id=mid, minute=minute,
                second=min(59, foul_second + 1),
                team_club_id=fouler_team.club_id,
                event_type=EventType.CARD,
                player_id=fouler.player_id,
                outcome="red",
                detail={"reason": "second_yellow",
                        "total_yellow": fouler.yellow_cards},
            ))
        elif roll < r_prob:
            # Straight red
            fouler.red_cards  += 1
            fouler.is_on_pitch = False
            events.append(MatchEvent(
                match_id=mid, minute=minute,
                second=min(59, foul_second + 1),
                team_club_id=fouler_team.club_id,
                event_type=EventType.CARD,
                player_id=fouler.player_id,
                outcome="red",
                detail={"reason": "straight_red"},
            ))
        elif roll < y_prob:
            # Yellow card
            fouler.yellow_cards += 1
            events.append(MatchEvent(
                match_id=mid, minute=minute,
                second=min(59, foul_second + 1),
                team_club_id=fouler_team.club_id,
                event_type=EventType.CARD,
                player_id=fouler.player_id,
                outcome="yellow",
                detail={"total_yellow": fouler.yellow_cards},
            ))

        # Rare: injury from foul
        if rng.random() < _INJURY_PER_FOUL and fouled_team.on_pitch:
            events.append(MatchEvent(
                match_id=mid, minute=minute,
                second=min(59, foul_second + 2),
                team_club_id=fouled_team.club_id,
                event_type=EventType.INJURY,
                player_id=fouled.player_id,
                outcome="minor",
                detail={"caused_by": fouler.player_id},
            ))

        return events

    # ── Fatigue management ──────────────────────────────────────────────────

    def _accumulate_fatigue(self, team: MatchTeam, minute: int) -> None:
        """
        Increment in-match fatigue for every active player.
        Rate depends on position and is mitigated by stamina/natural_fitness.
        """
        position_rates: Dict[str, float] = {
            "GK": 0.30,   # lowest: mostly static
            # Defenders: moderate
            "CB": 0.48, "LB": 0.52, "RB": 0.52, "LWB": 0.58, "RWB": 0.58,
            # Midfielders: highest (cover most ground)
            "DM": 0.60, "CM": 0.65, "AM": 0.62, "LM": 0.63, "RM": 0.63,
            # Forwards: moderate (bursts, not constant)
            "LW": 0.55, "RW": 0.55, "SS": 0.53, "ST": 0.50,
        }
        for player in team.on_pitch:
            rate = position_rates.get(player.position, 0.55)

            # Stamina (1–99) reduces fatigue accumulation by up to 40%
            st_norm  = player.attributes.stamina        / 99.0
            nf_norm  = player.attributes.natural_fitness / 99.0
            rate    *= (1.0 - 0.30 * st_norm - 0.10 * nf_norm)

            player._match_fatigue = min(100.0, player._match_fatigue + rate)

            # Distance covered approximation (km per minute active)
            spd_norm = (player.attributes.sprint_speed + player.attributes.stamina) / (2.0 * 99.0)
            player.distance_covered_km += 0.092 + 0.040 * spd_norm

    def _halftime_recovery(self, team: MatchTeam) -> None:
        """Partial fatigue recovery during the 15-minute half-time break."""
        for player in team.on_pitch:
            nf_norm   = player.attributes.natural_fitness / 99.0
            recovery  = 0.14 + nf_norm * 0.10          # 14–24 % recovery
            player._match_fatigue *= (1.0 - recovery)

    # ── Substitutions ──────────────────────────────────────────────────────

    def _check_substitutions(
        self,
        home:    MatchTeam,
        away:    MatchTeam,
        minute:  int,
        total:   int,
        rng:     random.Random,
    ) -> List[MatchEvent]:
        """AI substitution logic — each team independently."""
        events: List[MatchEvent] = []
        for team, opponent in ((home, away), (away, home)):
            ev = self._maybe_sub(team, opponent, minute, total, rng)
            if ev:
                events.append(ev)
        return events

    def _maybe_sub(
        self,
        team:     MatchTeam,
        opponent: MatchTeam,
        minute:   int,
        total:    int,
        rng:      random.Random,
    ) -> Optional[MatchEvent]:
        """Try to make one substitution for the given team."""
        if team.subs_made >= team.max_subs:
            return None
        if not team.bench:
            return None

        # Sub windows
        if   58 <= minute <= 68: window = "early"
        elif 70 <= minute <= 80: window = "mid"
        elif 82 <= minute <= 88: window = "late"
        else:
            return None

        prob = _SUB_BASE_PROB[window]

        # Trailing teams make more aggressive subs
        score_diff = team.goals_scored - opponent.goals_scored
        if score_diff <= -2:
            prob += _LOSING_SUB_BONUS

        if rng.random() > prob:
            return None

        # Pick most fatigued outfield player to sub off
        outfield = [p for p in team.outfield if p.slot_index < 11]
        if not outfield:
            return None
        subbed_off = max(outfield, key=lambda p: p._match_fatigue)

        # Pick a bench player (same positional group preferred)
        bench = team.bench
        same_group = [b for b in bench if _pos_group(b.position) == _pos_group(subbed_off.position)]
        sub_pool = same_group if same_group else bench
        if not sub_pool:
            return None
        subbed_on = rng.choice(sub_pool)

        # Execute swap
        subbed_off.is_on_pitch = False
        subbed_off.sub_minute  = minute
        subbed_on.is_on_pitch  = True
        subbed_on.sub_minute   = minute
        team.subs_made        += 1

        return MatchEvent(
            match_id=self._fixture_id,
            minute=minute,
            second=0,
            team_club_id=team.club_id,
            event_type=EventType.SUB,
            player_id=subbed_on.player_id,
            secondary_player_id=subbed_off.player_id,
            outcome="substitution",
            detail={
                "player_on":    subbed_on.name,
                "player_off":   subbed_off.name,
                "fatigue_off":  round(subbed_off._match_fatigue, 1),
                "window":       window,
            },
        )

    # ── Player selection helpers ────────────────────────────────────────────

    @staticmethod
    def _best_interceptor(team: MatchTeam) -> Optional[PlayerSnapshot]:
        """Return the player most likely to win the ball back."""
        pool = team.defenders + team.midfielders
        if not pool:
            pool = team.outfield
        if not pool:
            return None
        return max(pool, key=lambda p: (
            p.attributes.interceptions
            + p.attributes.anticipation
            + p.attributes.work_rate_def
        ))

    @staticmethod
    def _best_tackler(team: MatchTeam) -> Optional[PlayerSnapshot]:
        pool = team.defenders + team.midfielders
        if not pool:
            pool = team.outfield
        if not pool:
            return None
        return max(pool, key=lambda p: (
            p.attributes.standing_tackle
            + p.attributes.positioning
            + p.attributes.anticipation
        ))

    @staticmethod
    def _pick_potential_fouler(team: MatchTeam, rng: random.Random) -> PlayerSnapshot:
        """
        Weighted pick: players with high aggression and dirtiness foul more.
        Defenders and midfielders are the main foulers.
        """
        pool = (team.defenders + team.midfielders) or team.outfield
        weights = [
            p.attributes.aggression ** 1.5 * max(1, p.attributes.aggression)
            for p in pool
        ]
        total = sum(weights)
        r = rng.random() * total
        cumul = 0.0
        for p, w in zip(pool, weights):
            cumul += w
            if r <= cumul:
                return p
        return pool[-1]

    # ── Tactical helpers ────────────────────────────────────────────────────

    @staticmethod
    def _desperation(team: MatchTeam, opponent: MatchTeam, minute: int) -> float:
        """
        Extra chance_creation_prob bonus for a team that is losing and
        the clock is running down — simulates going for it (RESEARCH §3E).
        This is per-entity state, NOT a hidden global momentum multiplier.
        """
        if minute < 70:
            return 0.0
        deficit = opponent.goals_scored - team.goals_scored
        if deficit <= 0:
            return 0.0
        time_factor = (minute - 70) / 20.0   # 0 at min 70, 1.0 at min 90+
        return _DESPERATION_FACTOR * deficit * time_factor

    # ── Output compilation ──────────────────────────────────────────────────

    def _compile_player_stats(
        self,
        fixture_id:     int,
        home_team:      MatchTeam,
        away_team:      MatchTeam,
        ratings:        Dict[int, float],
        total_minutes:  int,
    ) -> List[MatchPlayerStat]:
        """
        Convert each PlayerSnapshot's accumulated in-match stats into
        a MatchPlayerStat object (maps 1:1 to match_player_stat DB row).
        Only includes players who spent ≥ 1 minute on the pitch.
        """
        stats: List[MatchPlayerStat] = []

        for team in (home_team, away_team):
            for p in team.players:
                mins = _minutes_on_pitch(p, total_minutes)
                if mins <= 0:
                    continue

                stats.append(MatchPlayerStat(
                    match_id=fixture_id,
                    player_id=p.player_id,
                    rating=ratings.get(p.player_id, 6.0),
                    goals=p.goals,
                    assists=p.assists,
                    shots=p.shots,
                    shots_on_target=p.shots_on_target,
                    passes=p.passes_attempted,
                    passes_completed=p.passes_completed,
                    tackles=p.tackles_won,
                    interceptions=p.interceptions_made,
                    xg=round(p.xg_sum, 3),
                    xa=round(p.xa_sum, 3),
                    distance_covered_km=round(p.distance_covered_km, 2),
                    yellow=(p.yellow_cards > 0),
                    red=(p.red_cards > 0),
                ))

        return stats


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE-LEVEL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _pos_group(position: str) -> str:
    if position in GK_POSITIONS:  return "GK"
    if position in DEF_POSITIONS: return "DEF"
    if position in MID_POSITIONS: return "MID"
    return "FWD"


def _minutes_on_pitch(player: PlayerSnapshot, total_minutes: int) -> int:
    """
    Minutes spent on the pitch.
      Starter never subbed off  → total_minutes
      Starter subbed off @ min X → X
      Bench subbed on @ min X   → total_minutes - X
      Bench never subbed on     → 0
    """
    if player.slot_index < 11:
        # Started the game
        return player.sub_minute if player.sub_minute is not None else total_minutes
    else:
        # Came from bench
        if player.is_on_pitch and player.sub_minute is not None:
            return total_minutes - player.sub_minute
        return 0


# ═══════════════════════════════════════════════════════════════════════════════
# QUICK SMOKE-TEST (no assertions — just proves the engine runs end-to-end)
# Run from repo root:  python -m engine.match_engine
# ═══════════════════════════════════════════════════════════════════════════════

def _build_demo_team(
    club_id: int, name: str, is_home: bool, overall: int
) -> MatchTeam:
    """Create a synthetic team with identical players for testing."""
    from .models import (
        DynamicState, MatchTeam, PlayerAttributes, PlayerSnapshot, TacticSnapshot,
    )

    # Slightly vary attributes around `overall`
    rng = random.Random(club_id)

    def attr(base: int) -> int:
        return max(1, min(99, int(base + rng.gauss(0, 6))))

    positions = [
        ("GK", 0), ("CB", 1), ("CB", 2), ("LB", 3), ("RB", 4),
        ("CM", 5), ("CM", 6), ("AM", 7),
        ("LW", 8), ("RW", 9), ("ST", 10),
        # Bench
        ("GK", 11), ("CB", 12), ("CM", 13), ("ST", 14), ("LW", 15),
    ]
    players = []
    for pos, slot in positions:
        is_gk = pos == "GK"
        pa = PlayerAttributes(
            acceleration=attr(overall - 5),  sprint_speed=attr(overall - 3),
            finishing=attr(overall - 8 if not is_gk else 15),
            shot_power=attr(overall - 5 if not is_gk else 20),
            long_shots=attr(overall - 10), penalties=attr(overall - 5), volleys=attr(overall - 8),
            short_passing=attr(overall - 3), long_passing=attr(overall - 5),
            vision=attr(overall - 4), crossing=attr(overall - 6), curve=attr(overall - 7),
            dribbling=attr(overall - 6), ball_control=attr(overall - 4),
            agility=attr(overall - 4), balance=attr(overall - 5), first_touch=attr(overall - 3),
            marking=attr(overall - 5), standing_tackle=attr(overall - 4),
            sliding_tackle=attr(overall - 5), interceptions=attr(overall - 4),
            heading=attr(overall - 6),
            strength=attr(overall - 5), stamina=attr(overall - 3),
            jumping=attr(overall - 5), aggression=attr(overall - 3),
            natural_fitness=attr(overall - 3),
            positioning=attr(overall - 4), composure=attr(overall - 5),
            work_rate_att=attr(overall - 4), work_rate_def=attr(overall - 4),
            decisions=attr(overall - 5), anticipation=attr(overall - 4),
            concentration=attr(overall - 3), leadership=attr(overall - 6),
            flair=attr(overall - 7), teamwork=attr(overall - 4),
            gk_diving=attr(overall if is_gk else 12),
            gk_handling=attr(overall if is_gk else 10),
            gk_kicking=attr(overall - 5 if is_gk else 12),
            gk_reflexes=attr(overall if is_gk else 10),
            gk_positioning=attr(overall - 3 if is_gk else 10),
            gk_one_on_one=attr(overall - 5 if is_gk else 10),
        )
        players.append(PlayerSnapshot(
            player_id=club_id * 100 + slot,
            name=f"{name}_{pos}_{slot}",
            position=pos,
            slot_index=slot,
            attributes=pa,
            dynamic=DynamicState(form=rng.randint(-20, 20), morale=rng.randint(-10, 15)),
            is_on_pitch=(slot < 11),
        ))

    tactic = TacticSnapshot(
        mentality="balanced",
        tempo=55, width=50, pressing_intensity=50, defensive_line=50,
        formation_code="4-3-3",
    )
    return MatchTeam(club_id=club_id, club_name=name, is_home=is_home,
                     tactic=tactic, players=players)


if __name__ == "__main__":
    import time

    print("=== Football-Sim Match Engine — Smoke Test ===\n")

    home = _build_demo_team(club_id=1, name="Galatasaray", is_home=True,  overall=82)
    away = _build_demo_team(club_id=2, name="Fenerbahçe",  is_home=False, overall=81)

    engine = MatchEngine()

    t0 = time.perf_counter()
    result = engine.simulate(home, away, fixture_id=9999, seed=42)
    elapsed = time.perf_counter() - t0

    print(f"Result  : {home.club_name} {result.home_goals} – {result.away_goals} {away.club_name}")
    print(f"xG      : {result.home_xg:.2f} – {result.away_xg:.2f}")
    print(f"Shots   : {result.home_shots} – {result.away_shots}")
    print(f"Poss    : {result.possession_home_pct}% – {100 - result.possession_home_pct}%")
    print(f"Events  : {len(result.events)}")
    print(f"Players : {len(result.player_stats)}")
    print(f"Elapsed : {elapsed * 1000:.1f} ms\n")

    # Distribution of event types
    from collections import Counter
    ec = Counter(e.event_type for e in result.events)
    for etype in sorted(ec):
        print(f"  {etype:<16}: {ec[etype]:>4}")

    print("\nTop rated players:")
    top = sorted(result.player_stats, key=lambda s: s.rating, reverse=True)[:5]
    for s in top:
        name = next(
            (p.name for t in (home, away) for p in t.players if p.player_id == s.player_id),
            str(s.player_id),
        )
        print(f"  {name:<25} {s.rating:.1f}  "
              f"G:{s.goals} A:{s.assists} xG:{s.xg:.2f} Passes:{s.passes}")
