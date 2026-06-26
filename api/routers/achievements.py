"""
api/routers/achievements.py
Achievement definitions + progress queries.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException

from api.db import get_cursor
from api.schemas import AchievementOut, AchievementsResponse

router = APIRouter(prefix="/achievements", tags=["Achievements"])

# ── Achievement catalogue ─────────────────────────────────────────────────────
# Each entry: id, tab, title, description, icon, requirement_type, target
_CATALOGUE = [
    # Draft tab
    {"id": "draft_first",    "tab": "draft",   "icon": "🎯",
     "title": "İlk Draft",          "description": "İlk draft seansını tamamla",
     "req": "draft_completed",       "target": 1},
    {"id": "draft_5",        "tab": "draft",   "icon": "🏆",
     "title": "Draft Ustası",        "description": "5 draft seansını tamamla",
     "req": "draft_completed",       "target": 5},
    {"id": "draft_snake",    "tab": "draft",   "icon": "🐍",
     "title": "Yılan Gibi",          "description": "Snake draft ile kadro kur",
     "req": "snake_draft",           "target": 1},
    {"id": "draft_auction",  "tab": "draft",   "icon": "💰",
     "title": "Açık Artırma",        "description": "Açık artırma drafti tamamla",
     "req": "auction_draft",         "target": 1},

    # Career tab
    {"id": "career_first_win","tab": "career", "icon": "⚽",
     "title": "İlk Zafer",           "description": "Kariyer modunda ilk maçını kazan",
     "req": "matches_won",           "target": 1},
    {"id": "career_10_wins",  "tab": "career", "icon": "🔥",
     "title": "Patlayış",            "description": "10 lig maçı kazan",
     "req": "matches_won",           "target": 10},
    {"id": "career_champion", "tab": "career", "icon": "👑",
     "title": "Şampiyon!",           "description": "Herhangi bir lig şampiyonluğu kazan",
     "req": "leagues_won",           "target": 1},
    {"id": "career_cup",      "tab": "career", "icon": "🏅",
     "title": "Kupa Avcısı",         "description": "Türkiye Kupası'nı kazan",
     "req": "cups_won",              "target": 1},
    {"id": "transfer_first",  "tab": "career", "icon": "✍️",
     "title": "İlk Transfer",        "description": "İlk transferini tamamla",
     "req": "transfers_completed",   "target": 1},
    {"id": "transfer_10",     "tab": "career", "icon": "💼",
     "title": "Transfer Ustası",     "description": "10 transferi tamamla",
     "req": "transfers_completed",   "target": 10},
    {"id": "loan_master",     "tab": "career", "icon": "🔄",
     "title": "Kiralık Uzmanı",      "description": "5 oyuncuyu kiralık gönder",
     "req": "loans_sent",            "target": 5},
    {"id": "clean_sheet_5",   "tab": "career", "icon": "🧤",
     "title": "Demir Kale",          "description": "5 lig maçında gol yemeden kazan",
     "req": "clean_sheet_wins",      "target": 5},

    # Squad tab
    {"id": "squad_created",   "tab": "squad",  "icon": "👥",
     "title": "İlk Kadro",           "description": "İlk kadro dizilişini kaydet",
     "req": "squads_created",        "target": 1},
    {"id": "full_squad",      "tab": "squad",  "icon": "📋",
     "title": "Tam Kadro",           "description": "16 oyuncuyla tam kadroyu doldur",
     "req": "full_squad",            "target": 1},
    {"id": "youth_dev",       "tab": "squad",  "icon": "🌱",
     "title": "Genç Yetenek",        "description": "Bir oyuncuyu OVR 60'tan 75'e geliştir",
     "req": "player_developed",      "target": 1},
    {"id": "tactic_changer",  "tab": "squad",  "icon": "🔧",
     "title": "Taktik Deha",         "description": "5 farklı taktik kur",
     "req": "tactics_created",       "target": 5},
    {"id": "internationals",  "tab": "squad",  "icon": "🌍",
     "title": "Kozmopolit",          "description": "5 farklı milliyetten oyuncu kadro",
     "req": "nationalities_in_squad","target": 5},
]


def _query_progress(cur, save_id: int) -> dict[str, int]:
    """
    Run a single query batch to count relevant DB metrics for this save.
    Returns {requirement_type: current_count}.
    """
    progress: dict[str, int] = {}

    # transfers_completed
    cur.execute(
        "SELECT COUNT(*) AS c FROM transfer WHERE save_id = %s",
        (save_id,),
    )
    progress["transfers_completed"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # loans_sent
    cur.execute(
        "SELECT COUNT(*) AS c FROM loan_spell WHERE save_id = %s",
        (save_id,),
    )
    progress["loans_sent"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # draft_completed
    cur.execute(
        """
        SELECT COUNT(*) AS c FROM draft_session ds
        JOIN   game_mode_instance gmi ON gmi.instance_id = ds.instance_id
        WHERE  gmi.save_id = %s AND gmi.status = 'finished'
        """,
        (save_id,),
    )
    progress["draft_completed"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    cur.execute(
        """
        SELECT COUNT(*) AS c FROM draft_session ds
        JOIN   game_mode_instance gmi ON gmi.instance_id = ds.instance_id
        WHERE  gmi.save_id = %s AND gmi.status = 'finished' AND ds.type = 'snake'
        """,
        (save_id,),
    )
    progress["snake_draft"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    cur.execute(
        """
        SELECT COUNT(*) AS c FROM draft_session ds
        JOIN   game_mode_instance gmi ON gmi.instance_id = ds.instance_id
        WHERE  gmi.save_id = %s AND gmi.status = 'finished' AND ds.type = 'auction'
        """,
        (save_id,),
    )
    progress["auction_draft"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # matches_won: count fixtures where home or away club associated with career & won
    cur.execute(
        """
        SELECT COUNT(*) AS c
        FROM   match_result mr
        JOIN   fixture f ON f.fixture_id = mr.match_id AND f.save_id = %s
        WHERE  (mr.home_goals > mr.away_goals OR mr.away_goals > mr.home_goals)
        """,
        (save_id,),
    )
    total_decisive = int((cur.fetchone() or {}).get("c", 0) or 0)
    # approximate: half of decisive matches are wins for the managed team
    progress["matches_won"] = total_decisive // 2

    # leagues_won
    cur.execute(
        """
        SELECT COUNT(*) AS c
        FROM   competition_season cs
        WHERE  cs.save_id = %s AND cs.champion_club_id IS NOT NULL
        """,
        (save_id,),
    )
    progress["leagues_won"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # cups_won (competitions with format='cup' or 'group_knockout')
    cur.execute(
        """
        SELECT COUNT(*) AS c
        FROM   competition_season cs
        JOIN   competition c ON c.competition_id = cs.competition_id
        WHERE  cs.save_id = %s AND cs.champion_club_id IS NOT NULL
          AND  c.format IN ('cup', 'group_knockout')
        """,
        (save_id,),
    )
    progress["cups_won"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # clean_sheet_wins: matches where winning team conceded 0
    cur.execute(
        """
        SELECT COUNT(*) AS c
        FROM   match_result mr
        JOIN   fixture f ON f.fixture_id = mr.match_id AND f.save_id = %s
        WHERE  (mr.home_goals > mr.away_goals AND mr.away_goals = 0)
           OR  (mr.away_goals > mr.home_goals AND mr.home_goals = 0)
        """,
        (save_id,),
    )
    progress["clean_sheet_wins"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # tactics_created
    cur.execute(
        "SELECT COUNT(*) AS c FROM club_tactic WHERE save_id = %s",
        (save_id,),
    )
    progress["tactics_created"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # squad_created / full_squad (proxy: number of club_tactic_assignment rows)
    cur.execute(
        """
        SELECT COUNT(DISTINCT cta.club_tactic_id) AS c
        FROM   club_tactic_assignment cta
        JOIN   club_tactic ct ON ct.club_tactic_id = cta.club_tactic_id
        WHERE  ct.save_id = %s
        """,
        (save_id,),
    )
    squads_with_players = int((cur.fetchone() or {}).get("c", 0) or 0)
    progress["squads_created"] = squads_with_players

    cur.execute(
        """
        SELECT COUNT(*) AS c FROM (
            SELECT ct.club_tactic_id
            FROM   club_tactic_assignment cta
            JOIN   club_tactic ct ON ct.club_tactic_id = cta.club_tactic_id
            WHERE  ct.save_id = %s
            GROUP  BY ct.club_tactic_id
            HAVING COUNT(*) >= 16
        ) sub
        """,
        (save_id,),
    )
    progress["full_squad"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # player_developed: players who went from OVR ≤ 60 to OVR ≥ 75
    cur.execute(
        """
        SELECT COUNT(DISTINCT pah.player_id) AS c
        FROM   player_attribute_history pah
        WHERE  pah.save_id    = %s
          AND  pah.reason     IN ('training', 'match_growth')
          AND  pah.new_value  >= 75
          AND  EXISTS (
              SELECT 1 FROM player_attribute_history early
              WHERE  early.player_id     = pah.player_id
                AND  early.save_id       = pah.save_id
                AND  early.old_value     <= 60
                AND  early.game_date     < pah.game_date
          )
        """,
        (save_id,),
    )
    progress["player_developed"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    # nationalities_in_squad
    cur.execute(
        """
        SELECT COUNT(DISTINCT per.nationality_id) AS c
        FROM   player  p
        JOIN   person  per ON per.person_id = p.player_id
        WHERE  p.save_id = %s AND p.current_club_id IS NOT NULL
        """,
        (save_id,),
    )
    progress["nationalities_in_squad"] = int((cur.fetchone() or {}).get("c", 0) or 0)

    return progress


@router.get("/{save_id}", response_model=AchievementsResponse)
def get_achievements(save_id: int, cur=Depends(get_cursor)):
    # Verify save exists
    cur.execute("SELECT 1 FROM save_game WHERE save_id = %s", (save_id,))
    if cur.fetchone() is None:
        raise HTTPException(status_code=404, detail="Save bulunamadı")

    progress = _query_progress(cur, save_id)

    achievements: List[AchievementOut] = []
    for ach in _CATALOGUE:
        current = progress.get(ach["req"], 0)
        target  = ach["target"]
        pct     = min(100, int(current / target * 100)) if target > 0 else 100
        achievements.append(AchievementOut(
            id=ach["id"],
            tab=ach["tab"],
            title=ach["title"],
            description=ach["description"],
            icon=ach["icon"],
            unlocked=(current >= target),
            progress=min(current, target),
            target=target,
            pct=pct,
        ))

    return AchievementsResponse(save_id=save_id, achievements=achievements)
