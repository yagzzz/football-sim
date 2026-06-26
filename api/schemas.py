"""
api/schemas.py
Pydantic request/response models for every API endpoint.
All monetary values are BIGINT (TL kuruş = TL × 100).
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


# ═══════════════════════════════════════════════════════════════════════════════
# MATCH SIMULATION
# ═══════════════════════════════════════════════════════════════════════════════

class SimulateMatchRequest(BaseModel):
    save_id:       int   = Field(..., gt=0)
    fixture_id:    int   = Field(..., gt=0)
    season_label:  str   = Field("2025/26", min_length=4)
    seed:          Optional[int] = None   # None → random seed
    persist:       bool  = Field(True, description="Persist results to match_result table")


class MatchEventOut(BaseModel):
    minute:              int
    second:              int
    team_club_id:        int
    event_type:          str
    player_id:           Optional[int]
    secondary_player_id: Optional[int]
    x:                   Optional[int]
    y:                   Optional[int]
    xg:                  Optional[float]
    outcome:             Optional[str]
    detail:              Dict[str, Any]


class PlayerStatOut(BaseModel):
    player_id:           int
    player_name:         Optional[str] = None
    rating:              float
    goals:               int
    assists:             int
    shots:               int
    shots_on_target:     int
    passes:              int
    passes_completed:    int
    tackles:             int
    interceptions:       int
    xg:                  float
    xa:                  float
    distance_covered_km: float
    yellow:              bool
    red:                 bool


class SimulateMatchResponse(BaseModel):
    fixture_id:          int
    home_club_id:        int
    away_club_id:        int
    home_club_name:      str
    away_club_name:      str
    home_goals:          int
    away_goals:          int
    home_xg:             float
    away_xg:             float
    home_shots:          int
    away_shots:          int
    possession_home_pct: int
    seed:                int
    events:              List[MatchEventOut]
    player_stats:        List[PlayerStatOut]


# ═══════════════════════════════════════════════════════════════════════════════
# TRANSFER
# ═══════════════════════════════════════════════════════════════════════════════

class TransferOfferRequest(BaseModel):
    save_id:       int  = Field(..., gt=0)
    player_id:     int  = Field(..., gt=0)
    from_club_id:  Optional[int] = None
    to_club_id:    int  = Field(..., gt=0)
    transfer_type: str  = "permanent"
    offered_fee:   int  = Field(..., ge=0, description="Transfer ücreti (kuruş)")
    deadline:      date
    game_date:     date

    @model_validator(mode="after")
    def check_type(self) -> "TransferOfferRequest":
        valid = {"permanent", "loan", "loan_to_buy", "free"}
        if self.transfer_type not in valid:
            raise ValueError(f"transfer_type şunlardan biri olmalı: {valid}")
        return self


class ClubEvaluationRequest(BaseModel):
    save_id:        int  = Field(..., gt=0)
    negotiation_id: int  = Field(..., gt=0)
    game_date:      date


class PlayerOfferRequest(BaseModel):
    save_id:              int  = Field(..., gt=0)
    negotiation_id:       int  = Field(..., gt=0)
    offered_weekly_wage:  int  = Field(..., ge=0, description="Haftalık maaş (kuruş)")
    offered_squad_status: str  = "first_team"
    game_date:            date


class MedicalRequest(BaseModel):
    save_id:        int  = Field(..., gt=0)
    negotiation_id: int  = Field(..., gt=0)
    rng_seed:       Optional[int] = None


class CompleteTransferRequest(BaseModel):
    save_id:        int            = Field(..., gt=0)
    negotiation_id: int            = Field(..., gt=0)
    season_label:   str
    game_date:      date
    end_date:       date           = Field(..., description="Yeni sözleşme bitiş tarihi")
    weekly_wage:    int            = Field(..., ge=0)
    signing_bonus:  int            = Field(0, ge=0)
    release_clause: Optional[int]  = None
    squad_status:   str            = "first_team"


class LoanRequest(BaseModel):
    save_id:         int           = Field(..., gt=0)
    player_id:       int           = Field(..., gt=0)
    parent_club_id:  int           = Field(..., gt=0)
    loan_club_id:    int           = Field(..., gt=0)
    start_date:      date
    end_date:        date
    wage_split_pct:  float         = Field(50.0, ge=0, le=100)
    loan_fee:        int           = Field(0, ge=0)
    option_to_buy:   Optional[int] = None
    mandatory_buy:   bool          = False
    recall_allowed:  bool          = True
    season_label:    str


class LoanRecallRequest(BaseModel):
    save_id:      int  = Field(..., gt=0)
    loan_id:      int  = Field(..., gt=0)
    recall_date:  date
    season_label: str


class NegotiationOut(BaseModel):
    negotiation_id: int
    status:         str
    offered_fee:    Optional[int]
    agreed_fee:     Optional[int]
    offered_wage:   Optional[int]
    detail:         Optional[Dict[str, Any]] = None


# ═══════════════════════════════════════════════════════════════════════════════
# SQUAD
# ═══════════════════════════════════════════════════════════════════════════════

class FormationSlot(BaseModel):
    slot:         int
    role:         str
    default_pos:  str
    x:            int   # 0–100 (kendi kale=0 → rakip=100)
    y:            int   # 0–100 (sol=0 → sağ=100)


class PlayerOut(BaseModel):
    player_id:    int
    name:         str
    position:     str
    slot_index:   int
    overall:      int
    potential:    int
    form:         int
    morale:       int
    condition:    int
    weekly_wage:  Optional[int] = None


class SquadResponse(BaseModel):
    club_id:         int
    club_name:       str
    formation_code:  str
    formation_slots: List[FormationSlot]
    players:         List[PlayerOut]


class SquadSlotUpdate(BaseModel):
    player_id:    int
    slot_index:   int
    role:         str   = "auto"
    duty:         str   = "support"


class SquadUpdateRequest(BaseModel):
    save_id:        int  = Field(..., gt=0)
    club_id:        int  = Field(..., gt=0)
    tactic_id:      int  = Field(..., gt=0)
    assignments:    List[SquadSlotUpdate]


# ═══════════════════════════════════════════════════════════════════════════════
# DATA ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

class StandingsRow(BaseModel):
    rank:          int
    club_id:       int
    club_name:     str
    played:        int
    won:           int
    drawn:         int
    lost:          int
    goals_for:     int
    goals_against: int
    goal_diff:     int
    points:        int


class ClubFinancesOut(BaseModel):
    club_id:             int
    club_name:           str
    balance:             int
    transfer_budget:     int
    wage_budget_weekly:  int
    committed_wages:     int
    available_wages:     int


# ═══════════════════════════════════════════════════════════════════════════════
# ACHIEVEMENTS
# ═══════════════════════════════════════════════════════════════════════════════

class AchievementOut(BaseModel):
    id:          str
    tab:         str          # 'draft' | 'career' | 'squad'
    title:       str
    description: str
    icon:        str
    unlocked:    bool
    progress:    int          # current progress
    target:      int          # target value
    pct:         int          # 0–100 progress percentage


class AchievementsResponse(BaseModel):
    save_id:      int
    achievements: List[AchievementOut]
