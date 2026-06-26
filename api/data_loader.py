"""
api/data_loader.py
───────────────────
DB → Match Engine object conversion.

Loads PlayerSnapshot, TacticSnapshot, and MatchTeam objects
from the PostgreSQL schema for use by MatchEngine.simulate().
Also provides a serializer for MatchResult → JSON-safe dict.
"""

from __future__ import annotations

import json
import random
from typing import Any, Dict, List, Optional

from engine.models import (
    DynamicState,
    MatchEvent,
    MatchPlayerStat,
    MatchResult,
    MatchTeam,
    PlayerAttributes,
    PlayerSnapshot,
    TacticSnapshot,
)


# ═══════════════════════════════════════════════════════════════════════════════
# ATTRIBUTE BUILDER  (all 43 sub-attributes from a DB row dict)
# ═══════════════════════════════════════════════════════════════════════════════

def _attrs(row: Dict[str, Any]) -> PlayerAttributes:
    def g(k: str) -> int:
        v = row.get(k)
        return int(v) if v is not None else 50

    return PlayerAttributes(
        acceleration=g("acceleration"),  sprint_speed=g("sprint_speed"),
        finishing=g("finishing"),        shot_power=g("shot_power"),
        long_shots=g("long_shots"),      penalties=g("penalties"),
        volleys=g("volleys"),
        short_passing=g("short_passing"),long_passing=g("long_passing"),
        vision=g("vision"),              crossing=g("crossing"),
        curve=g("curve"),
        dribbling=g("dribbling"),        ball_control=g("ball_control"),
        agility=g("agility"),            balance=g("balance"),
        first_touch=g("first_touch"),
        marking=g("marking"),            standing_tackle=g("standing_tackle"),
        sliding_tackle=g("sliding_tackle"),interceptions=g("interceptions"),
        heading=g("heading"),
        strength=g("strength"),          stamina=g("stamina"),
        jumping=g("jumping"),            aggression=g("aggression"),
        natural_fitness=g("natural_fitness"),
        positioning=g("positioning"),    composure=g("composure"),
        work_rate_att=g("work_rate_att"),work_rate_def=g("work_rate_def"),
        decisions=g("decisions"),        anticipation=g("anticipation"),
        concentration=g("concentration"),leadership=g("leadership"),
        flair=g("flair"),                teamwork=g("teamwork"),
        gk_diving=g("gk_diving"),        gk_handling=g("gk_handling"),
        gk_kicking=g("gk_kicking"),      gk_reflexes=g("gk_reflexes"),
        gk_positioning=g("gk_positioning"),gk_one_on_one=g("gk_one_on_one"),
    )


def _dynamic(row: Dict[str, Any]) -> DynamicState:
    def gi(k: str, default: int) -> int:
        v = row.get(k)
        return int(v) if v is not None else default

    return DynamicState(
        form=gi("form", 0),
        morale=gi("morale", 0),
        match_sharpness=gi("match_sharpness", 70),
        condition=gi("condition", 95),
        fatigue_accumulated=gi("fatigue_accumulated", 5),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# TACTIC LOADER
# ═══════════════════════════════════════════════════════════════════════════════

def _load_tactic(cur, tactic_id: int) -> TacticSnapshot:
    cur.execute(
        """
        SELECT ct.mentality, ct.tempo, ct.width, ct.pressing_intensity,
               ct.defensive_line, ct.instructions,
               f.code AS formation_code
        FROM   club_tactic ct
        JOIN   formation   f  ON f.formation_id = ct.formation_id
        WHERE  ct.club_tactic_id = %s
        """,
        (tactic_id,),
    )
    row = cur.fetchone()
    if row is None:
        return TacticSnapshot()

    instr = row["instructions"] or {}
    if isinstance(instr, str):
        instr = json.loads(instr)

    return TacticSnapshot(
        mentality=row["mentality"],
        tempo=int(row["tempo"]),
        width=int(row["width"]),
        pressing_intensity=int(row["pressing_intensity"]),
        defensive_line=int(row["defensive_line"]),
        formation_code=row["formation_code"],
        high_press=bool(instr.get("high_press", False)),
        offside_trap=bool(instr.get("offside_trap", False)),
        counter_attack=bool(instr.get("counter_attack", False)),
        wide_play=bool(instr.get("wide_play", False)),
        low_block=bool(instr.get("low_block", False)),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SQUAD LOADER — tactic assignment → PlayerSnapshot list
# ═══════════════════════════════════════════════════════════════════════════════

_SQUAD_VIA_TACTIC_SQL = """
    SELECT
        cta.slot_index,
        p.player_id,
        COALESCE(per.known_as, per.first_name || ' ' || per.last_name) AS display_name,
        pp_best.position_code  AS position,
        p.dirtiness,
        p.current_overall,
        pa.acceleration, pa.sprint_speed,
        pa.finishing,    pa.shot_power,    pa.long_shots,
        pa.penalties,    pa.volleys,
        pa.short_passing,pa.long_passing,  pa.vision,
        pa.crossing,     pa.curve,
        pa.dribbling,    pa.ball_control,  pa.agility,
        pa.balance,      pa.first_touch,
        pa.marking,      pa.standing_tackle,pa.sliding_tackle,
        pa.interceptions,pa.heading,
        pa.strength,     pa.stamina,       pa.jumping,
        pa.aggression,   pa.natural_fitness,
        pa.positioning,  pa.composure,
        pa.work_rate_att,pa.work_rate_def,
        pa.decisions,    pa.anticipation,  pa.concentration,
        pa.leadership,   pa.flair,         pa.teamwork,
        pa.gk_diving,    pa.gk_handling,   pa.gk_kicking,
        pa.gk_reflexes,  pa.gk_positioning,pa.gk_one_on_one,
        pds.form,        pds.morale,
        pds.match_sharpness, pds.condition, pds.fatigue_accumulated
    FROM   club_tactic_assignment cta
    JOIN   player              p   ON  p.player_id   = cta.player_id
    JOIN   person              per ON  per.person_id = p.player_id
    JOIN   player_attributes   pa  ON  pa.player_id  = p.player_id
    LEFT   JOIN player_dynamic_state pds
                               ON  pds.player_id = p.player_id
                               AND pds.save_id   = p.save_id
    LEFT   JOIN LATERAL (
        SELECT position_code FROM player_position
        WHERE  player_id = p.player_id
        ORDER  BY proficiency DESC
        LIMIT  1
    ) pp_best ON TRUE
    WHERE  cta.club_tactic_id = %s
      AND  p.save_id = %s
    ORDER  BY cta.slot_index
"""

_SQUAD_FALLBACK_SQL = """
    SELECT
        (ROW_NUMBER() OVER (ORDER BY p.current_overall DESC))::int - 1 AS slot_index,
        p.player_id,
        COALESCE(per.known_as, per.first_name || ' ' || per.last_name) AS display_name,
        pp_best.position_code  AS position,
        p.dirtiness,
        p.current_overall,
        pa.acceleration, pa.sprint_speed,
        pa.finishing,    pa.shot_power,    pa.long_shots,
        pa.penalties,    pa.volleys,
        pa.short_passing,pa.long_passing,  pa.vision,
        pa.crossing,     pa.curve,
        pa.dribbling,    pa.ball_control,  pa.agility,
        pa.balance,      pa.first_touch,
        pa.marking,      pa.standing_tackle,pa.sliding_tackle,
        pa.interceptions,pa.heading,
        pa.strength,     pa.stamina,       pa.jumping,
        pa.aggression,   pa.natural_fitness,
        pa.positioning,  pa.composure,
        pa.work_rate_att,pa.work_rate_def,
        pa.decisions,    pa.anticipation,  pa.concentration,
        pa.leadership,   pa.flair,         pa.teamwork,
        pa.gk_diving,    pa.gk_handling,   pa.gk_kicking,
        pa.gk_reflexes,  pa.gk_positioning,pa.gk_one_on_one,
        pds.form,        pds.morale,
        pds.match_sharpness, pds.condition, pds.fatigue_accumulated
    FROM   player              p
    JOIN   person              per ON  per.person_id = p.player_id
    JOIN   player_attributes   pa  ON  pa.player_id  = p.player_id
    LEFT   JOIN player_dynamic_state pds
                               ON  pds.player_id = p.player_id
                               AND pds.save_id   = p.save_id
    LEFT   JOIN LATERAL (
        SELECT position_code FROM player_position
        WHERE  player_id = p.player_id
        ORDER  BY proficiency DESC
        LIMIT  1
    ) pp_best ON TRUE
    WHERE  p.current_club_id = %s
      AND  p.save_id         = %s
      AND  p.status NOT IN ('retired')
      AND  NOT EXISTS (
          SELECT 1 FROM loan_spell ls
          WHERE  ls.player_id = p.player_id
            AND  ls.save_id   = p.save_id
            AND  ls.status    = 'active'
      )
    ORDER  BY p.current_overall DESC
    LIMIT  16
"""


def _rows_to_snapshots(rows: List[Dict[str, Any]]) -> List[PlayerSnapshot]:
    snapshots = []
    for row in rows:
        slot = int(row["slot_index"])
        position = row.get("position") or "CM"
        snap = PlayerSnapshot(
            player_id=int(row["player_id"]),
            name=row.get("display_name", str(row["player_id"])),
            position=position,
            slot_index=slot,
            attributes=_attrs(row),
            dynamic=_dynamic(row),
            dirtiness=int(row.get("dirtiness") or 30),
            is_on_pitch=(slot < 11),
        )
        snapshots.append(snap)
    return snapshots


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC: LOAD MATCH TEAM
# ═══════════════════════════════════════════════════════════════════════════════

def load_match_team(
    cur,
    save_id:      int,
    club_id:      int,
    is_home:      bool,
    season_label: str,
) -> MatchTeam:
    """
    Build a MatchTeam from the DB for use by MatchEngine.simulate().
    Falls back to best-OVR squad if no default_tactic_id is set.
    """
    # Club name
    cur.execute("SELECT name FROM club WHERE club_id = %s", (club_id,))
    club_row = cur.fetchone()
    club_name = club_row["name"] if club_row else f"Kulüp {club_id}"

    # Club season → tactic
    cur.execute(
        """
        SELECT default_tactic_id
        FROM   club_season
        WHERE  club_id = %s AND save_id = %s AND season_label = %s
        """,
        (club_id, save_id, season_label),
    )
    cs = cur.fetchone()
    tactic_id: Optional[int] = (cs or {}).get("default_tactic_id")

    if tactic_id:
        tactic = _load_tactic(cur, tactic_id)
        cur.execute(_SQUAD_VIA_TACTIC_SQL, (tactic_id, save_id))
    else:
        tactic = TacticSnapshot()
        cur.execute(_SQUAD_FALLBACK_SQL, (club_id, save_id))

    rows = [dict(r) for r in (cur.fetchall() or [])]
    players = _rows_to_snapshots(rows)

    return MatchTeam(
        club_id=club_id,
        club_name=club_name,
        is_home=is_home,
        tactic=tactic,
        players=players,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC: FIXTURE LOADER
# ═══════════════════════════════════════════════════════════════════════════════

def load_fixture(cur, fixture_id: int, save_id: int) -> Dict[str, Any]:
    """Return home_club_id, away_club_id, season_label for a fixture."""
    cur.execute(
        """
        SELECT f.home_club_id, f.away_club_id,
               cs.season_label
        FROM   fixture            f
        JOIN   competition_season cs ON cs.season_id = f.season_id
        WHERE  f.fixture_id = %s AND f.save_id = %s
        """,
        (fixture_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        raise ValueError(f"Fikstür {fixture_id} bulunamadı (save {save_id})")
    return dict(row)


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC: PLAYER NAME MAP  (player_id → display name for enriching stats)
# ═══════════════════════════════════════════════════════════════════════════════

def build_name_map(cur, player_ids: List[int]) -> Dict[int, str]:
    if not player_ids:
        return {}
    cur.execute(
        """
        SELECT p.player_id,
               COALESCE(per.known_as, per.first_name || ' ' || per.last_name) AS name
        FROM   player p JOIN person per ON per.person_id = p.player_id
        WHERE  p.player_id = ANY(%s)
        """,
        (player_ids,),
    )
    return {row["player_id"]: row["name"] for row in cur.fetchall()}


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC: SERIALIZE MatchResult → JSON-safe dict
# ═══════════════════════════════════════════════════════════════════════════════

def serialize_result(
    result: MatchResult,
    home_club_id: int,
    away_club_id: int,
    home_name:    str,
    away_name:    str,
    name_map:     Dict[int, str],
) -> Dict[str, Any]:
    return {
        "fixture_id":          result.fixture_id,
        "home_club_id":        home_club_id,
        "away_club_id":        away_club_id,
        "home_club_name":      home_name,
        "away_club_name":      away_name,
        "home_goals":          result.home_goals,
        "away_goals":          result.away_goals,
        "home_xg":             result.home_xg,
        "away_xg":             result.away_xg,
        "home_shots":          result.home_shots,
        "away_shots":          result.away_shots,
        "possession_home_pct": result.possession_home_pct,
        "seed":                result.seed,
        "events": [
            {
                "minute":              e.minute,
                "second":              e.second,
                "team_club_id":        e.team_club_id,
                "event_type":          e.event_type,
                "player_id":           e.player_id,
                "player_name":         name_map.get(e.player_id) if e.player_id else None,
                "secondary_player_id": e.secondary_player_id,
                "secondary_name":      name_map.get(e.secondary_player_id) if e.secondary_player_id else None,
                "x":                   e.x,
                "y":                   e.y,
                "xg":                  e.xg,
                "outcome":             e.outcome,
                "detail":              e.detail,
            }
            for e in result.events
        ],
        "player_stats": [
            {
                "match_id":            s.match_id,
                "player_id":           s.player_id,
                "player_name":         name_map.get(s.player_id, str(s.player_id)),
                "rating":              s.rating,
                "goals":               s.goals,
                "assists":             s.assists,
                "shots":               s.shots,
                "shots_on_target":     s.shots_on_target,
                "passes":              s.passes,
                "passes_completed":    s.passes_completed,
                "tackles":             s.tackles,
                "interceptions":       s.interceptions,
                "xg":                  s.xg,
                "xa":                  s.xa,
                "distance_covered_km": s.distance_covered_km,
                "yellow":              s.yellow,
                "red":                 s.red,
            }
            for s in result.player_stats
        ],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC: PERSIST MatchResult → DB (match_result + match_event + match_player_stat)
# ═══════════════════════════════════════════════════════════════════════════════

def persist_match_result(cur, result: MatchResult, save_id: int) -> None:
    """
    Write simulation results to the DB inside the caller's transaction.
    1. Upsert match_result
    2. Bulk-insert match_event (delete existing first for idempotency)
    3. Bulk-insert match_player_stat (delete existing first)
    4. Update fixture.status = 'played'
    """
    # 1. Upsert match_result
    cur.execute(
        """
        INSERT INTO match_result
            (match_id, home_goals, away_goals, home_xg, away_xg,
             home_shots, away_shots, possession_home_pct,
             extra_time, seed)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (match_id) DO UPDATE SET
            home_goals=EXCLUDED.home_goals, away_goals=EXCLUDED.away_goals,
            home_xg=EXCLUDED.home_xg,       away_xg=EXCLUDED.away_xg,
            home_shots=EXCLUDED.home_shots,  away_shots=EXCLUDED.away_shots,
            possession_home_pct=EXCLUDED.possession_home_pct,
            seed=EXCLUDED.seed
        """,
        (
            result.fixture_id,
            result.home_goals, result.away_goals,
            result.home_xg, result.away_xg,
            result.home_shots, result.away_shots,
            result.possession_home_pct,
            result.extra_time, result.seed,
        ),
    )

    # 2. Events (delete + re-insert for idempotency)
    cur.execute("DELETE FROM match_event WHERE match_id = %s", (result.fixture_id,))
    if result.events:
        import json as _json
        ev_vals = [
            (
                result.fixture_id, e.minute, e.second,
                e.team_club_id, e.event_type,
                e.player_id, e.secondary_player_id,
                e.x, e.y, e.xg, e.outcome,
                _json.dumps(e.detail) if e.detail else "{}",
            )
            for e in result.events
        ]
        cur.executemany(
            """
            INSERT INTO match_event
                (match_id,minute,second,team_club_id,event_type,
                 player_id,secondary_player_id,x,y,xg,outcome,detail)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
            """,
            ev_vals,
        )

    # 3. Player stats
    cur.execute("DELETE FROM match_player_stat WHERE match_id = %s", (result.fixture_id,))
    if result.player_stats:
        stat_vals = [
            (
                s.match_id, s.player_id, s.rating,
                s.goals, s.assists, s.shots, s.shots_on_target,
                s.passes, s.passes_completed,
                s.tackles, s.interceptions,
                s.xg, s.xa, s.distance_covered_km,
                s.yellow, s.red,
            )
            for s in result.player_stats
        ]
        cur.executemany(
            """
            INSERT INTO match_player_stat
                (match_id,player_id,rating,goals,assists,shots,shots_on_target,
                 passes,passes_completed,tackles,interceptions,xg,xa,
                 distance_covered_km,yellow,red)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            stat_vals,
        )

    # 4. Update standings (simple: add results to standings rows)
    _update_standings(cur, result, save_id)

    # 5. Mark fixture played
    cur.execute(
        "UPDATE fixture SET status='played' WHERE fixture_id=%s",
        (result.fixture_id,),
    )


def _update_standings(cur, result: MatchResult, save_id: int) -> None:
    """Update standings rows after a match."""
    cur.execute(
        """
        SELECT f.home_club_id, f.away_club_id, cs.season_id
        FROM   fixture            f
        JOIN   competition_season cs ON cs.season_id = f.season_id
        WHERE  f.fixture_id = %s AND f.save_id = %s
        """,
        (result.fixture_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        return

    season_id   = row["season_id"]
    home_id     = row["home_club_id"]
    away_id     = row["away_club_id"]
    hg, ag      = result.home_goals, result.away_goals

    home_pts = 3 if hg > ag else (1 if hg == ag else 0)
    away_pts = 3 if ag > hg else (1 if hg == ag else 0)
    home_w = 1 if hg > ag else 0; home_d = 1 if hg == ag else 0; home_l = 1 if hg < ag else 0
    away_w = 1 if ag > hg else 0; away_d = 1 if hg == ag else 0; away_l = 1 if ag < hg else 0

    for club_id, pts, w, d, l, gf, ga in [
        (home_id, home_pts, home_w, home_d, home_l, hg, ag),
        (away_id, away_pts, away_w, away_d, away_l, ag, hg),
    ]:
        cur.execute(
            """
            UPDATE standings
            SET played        = played        + 1,
                won           = won           + %s,
                drawn         = drawn         + %s,
                lost          = lost          + %s,
                goals_for     = goals_for     + %s,
                goals_against = goals_against + %s,
                points        = points        + %s
            WHERE season_id = %s AND club_id = %s
            """,
            (w, d, l, gf, ga, pts, season_id, club_id),
        )
