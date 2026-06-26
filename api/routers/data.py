"""
api/routers/data.py
Club, squad, player and standings GET endpoints.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from api.db import get_cursor
from api.schemas import ClubFinancesOut, SquadResponse, StandingsRow

router = APIRouter(prefix="/data", tags=["Data"])


# ── Clubs ─────────────────────────────────────────────────────────────────────

@router.get("/clubs/{save_id}")
def list_clubs(save_id: int, cur=Depends(get_cursor)) -> List[Dict[str, Any]]:
    cur.execute(
        """
        SELECT c.club_id, c.name, c.short_name, c.logo_url,
               cs.reputation, cs.current_competition_id,
               cp.name AS competition_name
        FROM   club        c
        JOIN   club_season cs ON cs.club_id  = c.club_id
                              AND cs.save_id = %s
        LEFT   JOIN competition cp ON cp.competition_id = cs.current_competition_id
        ORDER  BY cs.reputation DESC
        """,
        (save_id,),
    )
    return [dict(r) for r in cur.fetchall()]


@router.get("/clubs/{save_id}/{club_id}/finances", response_model=ClubFinancesOut)
def club_finances(save_id: int, club_id: int, cur=Depends(get_cursor)):
    cur.execute(
        """
        SELECT c.club_id, c.name AS club_name,
               cs.balance, cs.transfer_budget, cs.wage_budget_weekly
        FROM   club c
        JOIN   club_season cs ON cs.club_id = c.club_id AND cs.save_id = %s
        WHERE  c.club_id = %s
        """,
        (save_id, club_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Kulüp bulunamadı")

    # Current committed weekly wages
    cur.execute(
        """
        SELECT COALESCE(SUM(c.weekly_wage), 0) AS committed
        FROM   contract c
        JOIN   player   p ON p.player_id = c.player_id AND p.save_id = c.save_id
        WHERE  c.club_id = %s AND c.save_id = %s AND c.is_active = TRUE
          AND  p.status != 'on_loan'
        """,
        (club_id, save_id),
    )
    committed = int((cur.fetchone() or {}).get("committed", 0) or 0)

    return ClubFinancesOut(
        club_id=row["club_id"],
        club_name=row["club_name"],
        balance=int(row["balance"]),
        transfer_budget=int(row["transfer_budget"]),
        wage_budget_weekly=int(row["wage_budget_weekly"]),
        committed_wages=committed,
        available_wages=max(0, int(row["wage_budget_weekly"]) - committed),
    )


# ── Squad / Formation ─────────────────────────────────────────────────────────

@router.get("/clubs/{save_id}/{club_id}/squad", response_model=SquadResponse)
def club_squad(save_id: int, club_id: int, cur=Depends(get_cursor)):
    """
    Returns squad list + formation slot coordinates for the pitch visualization.
    """
    cur.execute("SELECT name FROM club WHERE club_id = %s", (club_id,))
    club_row = cur.fetchone()
    if club_row is None:
        raise HTTPException(status_code=404, detail="Kulüp bulunamadı")
    club_name = club_row["name"]

    # Tactic + formation
    cur.execute(
        """
        SELECT ct.club_tactic_id, ct.formation_id,
               f.code AS formation_code, f.slots AS formation_slots
        FROM   club_season cs
        JOIN   club_tactic ct ON ct.club_tactic_id = cs.default_tactic_id
        JOIN   formation    f  ON f.formation_id    = ct.formation_id
        WHERE  cs.club_id = %s AND cs.save_id = %s
        LIMIT  1
        """,
        (club_id, save_id),
    )
    tactic_row = cur.fetchone()

    if tactic_row is None:
        # No default tactic: return an empty squad with default 4-3-3 slots
        formation_code  = "4-3-3"
        formation_slots = []
        tactic_id       = None
    else:
        formation_code = tactic_row["formation_code"]
        raw_slots = tactic_row["formation_slots"]
        formation_slots = raw_slots if isinstance(raw_slots, list) else json.loads(raw_slots or "[]")
        tactic_id = tactic_row["club_tactic_id"]

    # Players
    if tactic_id:
        cur.execute(
            """
            SELECT cta.slot_index,
                   p.player_id,
                   COALESCE(per.known_as, per.first_name||' '||per.last_name) AS name,
                   pp_best.position_code AS position,
                   p.current_overall,
                   p.potential,
                   pds.form, pds.morale, pds.condition,
                   c.weekly_wage
            FROM   club_tactic_assignment cta
            JOIN   player   p   ON p.player_id   = cta.player_id
            JOIN   person   per ON per.person_id  = p.player_id
            LEFT   JOIN player_dynamic_state pds
                        ON pds.player_id = p.player_id AND pds.save_id = p.save_id
            LEFT   JOIN contract c
                        ON c.player_id = p.player_id AND c.is_active
            LEFT   JOIN LATERAL (
                SELECT position_code FROM player_position
                WHERE player_id = p.player_id ORDER BY proficiency DESC LIMIT 1
            ) pp_best ON TRUE
            WHERE  cta.club_tactic_id = %s AND p.save_id = %s
            ORDER  BY cta.slot_index
            """,
            (tactic_id, save_id),
        )
    else:
        cur.execute(
            """
            SELECT
                (ROW_NUMBER() OVER (ORDER BY p.current_overall DESC))::int - 1 AS slot_index,
                p.player_id,
                COALESCE(per.known_as, per.first_name||' '||per.last_name) AS name,
                pp_best.position_code AS position,
                p.current_overall, p.potential,
                pds.form, pds.morale, pds.condition,
                c.weekly_wage
            FROM   player   p
            JOIN   person   per ON per.person_id = p.player_id
            LEFT   JOIN player_dynamic_state pds
                        ON pds.player_id = p.player_id AND pds.save_id = p.save_id
            LEFT   JOIN contract c ON c.player_id = p.player_id AND c.is_active
            LEFT   JOIN LATERAL (
                SELECT position_code FROM player_position
                WHERE player_id = p.player_id ORDER BY proficiency DESC LIMIT 1
            ) pp_best ON TRUE
            WHERE  p.current_club_id = %s AND p.save_id = %s
              AND  p.status NOT IN ('retired')
            ORDER  BY p.current_overall DESC
            LIMIT  16
            """,
            (club_id, save_id),
        )

    players = [
        {
            "player_id":   int(r["player_id"]),
            "name":        r["name"],
            "position":    r.get("position") or "CM",
            "slot_index":  int(r["slot_index"]),
            "overall":     int(r.get("current_overall") or 50),
            "potential":   int(r.get("potential") or 50),
            "form":        int(r.get("form") or 0),
            "morale":      int(r.get("morale") or 0),
            "condition":   int(r.get("condition") or 95),
            "weekly_wage": int(r.get("weekly_wage") or 0),
        }
        for r in cur.fetchall()
    ]

    return SquadResponse(
        club_id=club_id,
        club_name=club_name,
        formation_code=formation_code,
        formation_slots=[
            {"slot": s["slot"], "role": s["role"],
             "default_pos": s.get("default_pos", s["role"]),
             "x": s["x"], "y": s["y"]}
            for s in formation_slots
        ],
        players=players,
    )


# ── Players ───────────────────────────────────────────────────────────────────

@router.get("/players/{save_id}/{player_id}")
def player_detail(save_id: int, player_id: int, cur=Depends(get_cursor)):
    cur.execute(
        """
        SELECT p.player_id, p.current_overall, p.potential,
               p.consistency, p.injury_proneness, p.dirtiness,
               p.reputation, p.value, p.status,
               COALESCE(per.known_as, per.first_name||' '||per.last_name) AS name,
               per.birth_date, per.height_cm, per.weight_kg, per.preferred_foot,
               nat.name AS nationality,
               pa.*,
               pds.form, pds.morale, pds.match_sharpness,
               pds.condition, pds.happiness_club, pds.happiness_playtime,
               c.weekly_wage, c.end_date AS contract_end, c.squad_status,
               c.release_clause, c.transfer_value_estimate,
               cl.name AS club_name
        FROM   player   p
        JOIN   person   per ON per.person_id   = p.player_id
        JOIN   country  nat ON nat.country_id  = per.nationality_id
        JOIN   player_attributes pa ON pa.player_id = p.player_id
        LEFT   JOIN player_dynamic_state pds
                    ON pds.player_id = p.player_id AND pds.save_id = p.save_id
        LEFT   JOIN contract c ON c.player_id = p.player_id AND c.is_active
        LEFT   JOIN club cl   ON cl.club_id   = p.current_club_id
        WHERE  p.player_id = %s AND p.save_id = %s
        """,
        (player_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Oyuncu bulunamadı")

    # Attribute history (last 10 changes)
    cur.execute(
        """
        SELECT game_date, attribute_name, old_value, new_value, reason
        FROM   player_attribute_history
        WHERE  player_id = %s AND save_id = %s
        ORDER  BY game_date DESC, history_id DESC
        LIMIT  10
        """,
        (player_id, save_id),
    )
    history = [dict(h) for h in cur.fetchall()]

    data = dict(row)
    data["attribute_history"] = history
    return data


# ── Standings ─────────────────────────────────────────────────────────────────

@router.get("/standings/{save_id}/{season_id}", response_model=List[StandingsRow])
def standings(save_id: int, season_id: int, cur=Depends(get_cursor)):
    cur.execute(
        """
        SELECT s.rank, s.club_id, c.name AS club_name,
               s.played, s.won, s.drawn, s.lost,
               s.goals_for, s.goals_against,
               (s.goals_for - s.goals_against) AS goal_diff,
               s.points
        FROM   standings  s
        JOIN   club        c  ON c.club_id = s.club_id
        JOIN   competition_season cs ON cs.season_id = s.season_id
        WHERE  s.season_id = %s AND cs.save_id = %s
        ORDER  BY s.points DESC, goal_diff DESC, s.goals_for DESC
        """,
        (season_id, save_id),
    )
    rows = cur.fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="Puan durumu bulunamadı")
    return [
        StandingsRow(
            rank=i + 1,
            club_id=r["club_id"],
            club_name=r["club_name"],
            played=r["played"], won=r["won"],
            drawn=r["drawn"],   lost=r["lost"],
            goals_for=r["goals_for"], goals_against=r["goals_against"],
            goal_diff=r["goal_diff"], points=r["points"],
        )
        for i, r in enumerate(rows)
    ]


@router.get("/competitions/{save_id}")
def list_competition_seasons(save_id: int, cur=Depends(get_cursor)):
    cur.execute(
        """
        SELECT cs.season_id, cs.season_label, cs.status,
               c.competition_id, c.name AS competition_name, c.format,
               dt.name AS tier_name, dt.level
        FROM   competition_season cs
        JOIN   competition c ON c.competition_id = cs.competition_id
        LEFT   JOIN division_tier dt ON dt.tier_id = c.tier_id
        WHERE  cs.save_id = %s
        ORDER  BY dt.level NULLS LAST, cs.season_label
        """,
        (save_id,),
    )
    return [dict(r) for r in cur.fetchall()]
