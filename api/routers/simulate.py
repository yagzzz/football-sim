"""
api/routers/simulate.py
POST /simulate/match
"""
from __future__ import annotations

import random

from fastapi import APIRouter, Depends, HTTPException

from api.db import get_cursor
from api.data_loader import (
    build_name_map,
    load_fixture,
    load_match_team,
    persist_match_result,
    serialize_result,
)
from api.schemas import SimulateMatchRequest, SimulateMatchResponse
from engine.match_engine import MatchEngine

router = APIRouter(prefix="/simulate", tags=["Simulation"])
_engine = MatchEngine()   # stateless; one instance is fine


@router.post("/match", response_model=SimulateMatchResponse)
def simulate_match(req: SimulateMatchRequest, cur=Depends(get_cursor)):
    """
    Load both teams from the DB and run MatchEngine.simulate().
    Returns full match result with events and per-player stats.
    If persist=True (default), writes results to match_result / match_event /
    match_player_stat / standings tables.
    """
    try:
        # Resolve home/away clubs from fixture
        fixture = load_fixture(cur, req.fixture_id, req.save_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    home_club_id = fixture["home_club_id"]
    away_club_id = fixture["away_club_id"]
    season_label = fixture["season_label"]

    try:
        home_team = load_match_team(cur, req.save_id, home_club_id, True,  season_label)
        away_team = load_match_team(cur, req.save_id, away_club_id, False, season_label)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Takım yüklenirken hata: {exc}",
        )

    if len(home_team.on_pitch) < 11 or len(away_team.on_pitch) < 11:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Yetersiz oyuncu: {home_team.club_name}={len(home_team.on_pitch)}, "
                f"{away_team.club_name}={len(away_team.on_pitch)}. "
                "En az 11'er başlangıç oyuncusu gerekli."
            ),
        )

    seed = req.seed if req.seed is not None else random.randint(0, 2**31 - 1)

    try:
        result = _engine.simulate(home_team, away_team, req.fixture_id, seed)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Simülasyon hatası: {exc}")

    # Persist to DB if requested
    if req.persist:
        try:
            persist_match_result(cur, result, req.save_id)
        except Exception as exc:
            # Persist failure is non-fatal; return result anyway
            import logging
            logging.getLogger(__name__).warning("Persist hatası: %s", exc)

    # Enrich stats with player names
    all_ids = (
        {e.player_id for e in result.events if e.player_id}
        | {e.secondary_player_id for e in result.events if e.secondary_player_id}
        | {s.player_id for s in result.player_stats}
    )
    name_map = build_name_map(cur, list(all_ids))

    return serialize_result(
        result, home_club_id, away_club_id,
        home_team.club_name, away_team.club_name, name_map,
    )
