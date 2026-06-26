"""
career/transfer_manager.py
───────────────────────────
Transfer & Loan backend service for Football-Sim.

Implements the full ARCHITECTURE.md §7.2 state machine:

    proposed → club_negotiating → club_agreed
             → player_negotiating → player_agreed
             → medical → completed
    (any stage can branch to rejected / withdrawn / expired)

Design rules:
  • All monetary values are BIGINT in minor units (TL kuruş = TL × 100).
  • All SQL uses psycopg2-style %s parameterisation.
  • Caller owns the transaction: these functions never COMMIT or ROLLBACK.
  • execute_completed_transfer() is a 9-step atomic write bundle —
    call it inside a single transaction block.
  • AI evaluation is purely formulaic (no hidden global state).

Recommended usage:
    import psycopg2, psycopg2.extras
    conn = psycopg2.connect(DSN)
    with conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            result = execute_completed_transfer(cur, ...)
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple


# ── Type alias (psycopg2 RealDictCursor or compatible) ───────────────────────
DBCursor = Any   # supports .execute(sql, params), .fetchone(), .fetchall()


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 1 — BUDGET VALIDATION
# ═══════════════════════════════════════════════════════════════════════════════

def validate_budget_constraints(
    cur:           DBCursor,
    save_id:       int,
    buying_club_id: int,
    season_label:  str,
    transfer_fee:  int,   # BIGINT kuruş
    new_weekly_wage: int, # BIGINT kuruş/hafta
) -> Tuple[bool, str]:
    """
    Check whether buying_club can afford (fee + wage commitment).

    Returns (is_valid, reason_if_invalid).
    Both transfer_budget AND wage_budget_weekly must have headroom.
    """
    # Current club_season financials
    cur.execute(
        """
        SELECT transfer_budget, wage_budget_weekly, balance
        FROM   club_season
        WHERE  club_id = %s AND save_id = %s AND season_label = %s
        """,
        (buying_club_id, save_id, season_label),
    )
    row = cur.fetchone()
    if row is None:
        return False, "club_season kaydı bulunamadı"

    transfer_budget   = row["transfer_budget"]
    wage_budget_weekly= row["wage_budget_weekly"]

    # Current weekly wage commitments for this club's own players
    cur.execute(
        """
        SELECT COALESCE(SUM(c.weekly_wage), 0) AS committed_wages
        FROM   contract c
        JOIN   player   p ON p.player_id = c.player_id AND p.save_id = c.save_id
        WHERE  c.club_id  = %s
          AND  c.save_id  = %s
          AND  c.is_active = TRUE
          AND  p.status   != 'on_loan'
        """,
        (buying_club_id, save_id),
    )
    committed_wages = (cur.fetchone() or {}).get("committed_wages", 0) or 0

    # Wages for players loaned-IN (proportional share)
    cur.execute(
        """
        SELECT COALESCE(SUM(c.weekly_wage * ls.wage_split_pct / 100.0), 0) AS loan_in_wages
        FROM   loan_spell ls
        JOIN   contract  c  ON c.player_id = ls.player_id
                            AND c.save_id  = ls.save_id
                            AND c.is_active = TRUE
        WHERE  ls.loan_club_id = %s
          AND  ls.save_id      = %s
          AND  ls.status       = 'active'
        """,
        (buying_club_id, save_id),
    )
    loan_in_wages = (cur.fetchone() or {}).get("loan_in_wages", 0) or 0

    total_current_wages = int(committed_wages + loan_in_wages)
    remaining_wage_budget = wage_budget_weekly - total_current_wages

    # Checks
    if transfer_fee > transfer_budget:
        deficit = transfer_fee - transfer_budget
        return False, (
            f"Transfer bütçesi yetersiz: gerekli {transfer_fee} kuruş, "
            f"bütçe {transfer_budget} kuruş, açık {deficit} kuruş"
        )

    if new_weekly_wage > remaining_wage_budget:
        return False, (
            f"Maaş bütçesi yetersiz: teklif {new_weekly_wage} kuruş/hafta, "
            f"kalan kapasite {remaining_wage_budget} kuruş/hafta"
        )

    return True, ""


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 2 — MARKET VALUE ESTIMATION
# ═══════════════════════════════════════════════════════════════════════════════

def estimate_market_value(
    overall:    int,   # 1–99
    age:        int,
    potential:  int,   # 1–99
    reputation: int,   # 0–10000
) -> int:
    """
    Compute fair-market transfer value in BIGINT kuruş.

    Model: exponential base value from overall × age curve × potential bonus ×
    reputation premium.

    Conversion rate: 1 EUR = 3,600 TL = 360,000 kuruş.

    Calibration samples (EUR):
      overall=90, age=24, pot=92, rep=8500 → ~€55M
      overall=85, age=25, pot=85, rep=6000 → ~€22M
      overall=80, age=28, pot=80, rep=5000 → ~€9M
      overall=75, age=30, pot=75, rep=4000 → ~€4M
      overall=65, age=20, pot=82, rep=2000 → ~€3.5M  (young prospect premium)
    """
    EUR_TO_KURUS = 360_000

    # Base value: exponential on overall
    base_eur = math.exp((overall - 50) * 0.105) * 450_000

    # Age multiplier (peak 23–26)
    if age <= 17:
        age_mult = 0.38
    elif age <= 20:
        age_mult = 0.38 + (age - 17) * 0.10        # 0.38 → 0.68
    elif age <= 24:
        age_mult = 0.68 + (age - 20) * 0.08        # 0.68 → 1.00
    elif age <= 26:
        age_mult = 1.00
    elif age <= 30:
        age_mult = 1.00 - (age - 26) * 0.07        # 1.00 → 0.72
    elif age <= 33:
        age_mult = 0.72 - (age - 30) * 0.10        # 0.72 → 0.42
    elif age <= 36:
        age_mult = 0.42 - (age - 33) * 0.10        # 0.42 → 0.12
    else:
        age_mult = max(0.04, 0.12 - (age - 36) * 0.04)

    # Potential headroom premium: each OVR point above current adds 2.5%
    potential_headroom = max(0, potential - overall)
    potential_mult = 1.0 + potential_headroom * 0.025

    # Reputation premium: 0.90 at rep=0 → 1.45 at rep=10000
    rep_mult = 0.90 + (reputation / 10_000.0) * 0.55

    value_eur = base_eur * age_mult * potential_mult * rep_mult
    value_kurus = int(value_eur * EUR_TO_KURUS)

    # Floor: every professional is worth at least €50K
    return max(18_000_000, value_kurus)  # 18M kuruş ≈ €50K


def update_player_value(
    cur: DBCursor, save_id: int, player_id: int, position: str,
) -> int:
    """
    Recalculate and persist player.value.  Returns new value in kuruş.
    """
    cur.execute(
        """
        SELECT p.current_overall, p.potential, p.reputation,
               per.birth_date
        FROM   player p
        JOIN   person  per ON per.person_id = p.player_id
        WHERE  p.player_id = %s AND p.save_id = %s
        """,
        (player_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        raise ValueError(f"Player {player_id} not found in save {save_id}")

    birth_date: date = row["birth_date"]
    # Use a fixed reference date stored in save_game.game_date would be ideal;
    # here we compute from birth_date vs. the contract start_date as a proxy.
    cur.execute("SELECT game_date FROM save_game WHERE save_id = %s", (save_id,))
    game_date: date = (cur.fetchone() or {}).get("game_date", date.today())
    age = (
        game_date.year - birth_date.year
        - ((game_date.month, game_date.day) < (birth_date.month, birth_date.day))
    )

    new_value = estimate_market_value(
        row["current_overall"], age, row["potential"], row["reputation"]
    )

    cur.execute(
        "UPDATE player SET value = %s WHERE player_id = %s AND save_id = %s",
        (new_value, player_id, save_id),
    )
    return new_value


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 3 — TRANSFER STATE MACHINE
# ═══════════════════════════════════════════════════════════════════════════════

def create_transfer_offer(
    cur:          DBCursor,
    save_id:      int,
    player_id:    int,
    from_club_id: Optional[int],   # None = free transfer
    to_club_id:   int,
    transfer_type: str,             # 'permanent'|'loan'|'loan_to_buy'|'free'
    offered_fee:  int,             # BIGINT kuruş
    deadline:     date,
    game_date:    date,
) -> Dict[str, Any]:
    """
    State: [*] → proposed

    Creates a transfer_negotiation row and returns it as a dict.
    Does NOT check budgets here (buying club checks budget at player_agreed stage).
    """
    if transfer_type not in ("permanent", "loan", "loan_to_buy", "free"):
        raise ValueError(f"Geçersiz transfer tipi: {transfer_type}")
    if deadline <= game_date:
        raise ValueError("Teklif bitiş tarihi geçmiş olamaz")

    cur.execute(
        """
        INSERT INTO transfer_negotiation
            (save_id, player_id, from_club_id, to_club_id, type, status,
             offered_fee, deadline, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, 'proposed', %s, %s, NOW(), NOW())
        RETURNING *
        """,
        (
            save_id, player_id, from_club_id, to_club_id,
            transfer_type, offered_fee, deadline,
        ),
    )
    return dict(cur.fetchone())


def ai_evaluate_club_offer(
    cur:            DBCursor,
    save_id:        int,
    negotiation_id: int,
    game_date:      date,
    max_rounds:     int = 3,
) -> Dict[str, Any]:
    """
    State: proposed → club_negotiating | club_agreed | rejected

    The selling club's AI evaluates the fee offer:
      • If offered_fee >= release_clause  → MUST accept (club_agreed)
      • If fee near target               → accept (club_agreed)
      • If fee medium gap                → counter (club_negotiating)
      • If fee too low (< 50% target)   → reject
      • Max 3 negotiation rounds before rejection

    Returns the updated negotiation row.
    """
    cur.execute(
        "SELECT * FROM transfer_negotiation WHERE negotiation_id = %s AND save_id = %s",
        (negotiation_id, save_id),
    )
    neg = dict(cur.fetchone())

    if neg["status"] not in ("proposed", "club_negotiating"):
        raise ValueError(f"Beklenmedik negotiation durumu: {neg['status']}")

    # Check deadline
    if neg["deadline"] and game_date > neg["deadline"]:
        _update_negotiation_status(cur, negotiation_id, "expired")
        neg["status"] = "expired"
        return neg

    # Track rounds via clause_proposal counter
    clause = neg.get("clause_proposal") or {}
    rounds = clause.get("club_counter_rounds", 0)

    if rounds >= max_rounds:
        _update_negotiation_status(cur, negotiation_id, "rejected",
                                   detail={"reason": "max_rounds_reached"})
        neg["status"] = "rejected"
        return neg

    # No selling club = free transfer; skip club evaluation
    if neg["from_club_id"] is None:
        _update_negotiation_status(cur, negotiation_id, "club_agreed",
                                   agreed_fee=neg["offered_fee"])
        neg["status"] = "club_agreed"
        neg["agreed_fee"] = neg["offered_fee"]
        return neg

    # Fetch player + contract data for the selling club's evaluation
    cur.execute(
        """
        SELECT p.value, p.reputation,
               c.transfer_value_estimate, c.release_clause, c.squad_status,
               c.end_date,
               cs.reputation AS from_club_rep,
               per.birth_date
        FROM   player        p
        JOIN   contract      c  ON  c.player_id  = p.player_id
                                AND c.save_id    = p.save_id
                                AND c.is_active  = TRUE
        JOIN   person        per ON per.person_id = p.player_id
        LEFT   JOIN club_season cs ON cs.club_id  = p.current_club_id
                                   AND cs.save_id = p.save_id
        WHERE  p.player_id = %s AND p.save_id = %s
        """,
        (neg["player_id"], save_id),
    )
    pdata = dict(cur.fetchone())

    offered_fee      = neg["offered_fee"]
    release_clause   = pdata.get("release_clause")
    tv_estimate      = pdata["transfer_value_estimate"] or pdata["value"]
    squad_status     = pdata["squad_status"]
    end_date: date   = pdata["end_date"]
    remaining_days   = max(0, (end_date - game_date).days)

    decision, counter_fee = _club_fee_decision(
        offered_fee, tv_estimate, release_clause,
        squad_status, remaining_days,
    )

    if decision == "accept":
        _update_negotiation_status(cur, negotiation_id, "club_agreed",
                                   agreed_fee=offered_fee)
        neg.update({"status": "club_agreed", "agreed_fee": offered_fee})

    elif decision == "counter":
        clause["club_counter_rounds"] = rounds + 1
        clause["last_counter_fee"] = counter_fee
        cur.execute(
            """
            UPDATE transfer_negotiation
            SET status          = 'club_negotiating',
                offered_fee     = %s,
                clause_proposal = %s::jsonb,
                updated_at      = NOW()
            WHERE negotiation_id = %s
            """,
            (counter_fee, str(clause).replace("'", '"'), negotiation_id),
        )
        neg.update({"status": "club_negotiating", "offered_fee": counter_fee,
                    "clause_proposal": clause})

    else:  # reject
        _update_negotiation_status(cur, negotiation_id, "rejected",
                                   detail={"reason": "fee_too_low",
                                           "minimum_acceptable": counter_fee})
        neg["status"] = "rejected"

    return neg


def player_evaluate_offer(
    cur:                 DBCursor,
    save_id:             int,
    negotiation_id:      int,
    offered_weekly_wage: int,       # BIGINT kuruş/hafta (teklif edilen maaş)
    offered_squad_status: str,      # önerilen kadro rolü
    game_date:           date,
) -> Dict[str, Any]:
    """
    State: club_agreed → player_negotiating | player_agreed | rejected

    Player AI evaluates wage + new club reputation.
    Returns updated negotiation row with offered_wage set.
    """
    cur.execute(
        "SELECT * FROM transfer_negotiation WHERE negotiation_id = %s AND save_id = %s",
        (negotiation_id, save_id),
    )
    neg = dict(cur.fetchone())

    if neg["status"] != "club_agreed":
        raise ValueError(f"Kulüp anlaşması bekleniyordu, mevcut: {neg['status']}")

    # Player and current contract data
    cur.execute(
        """
        SELECT p.reputation, p.potential, p.current_overall,
               c.weekly_wage    AS current_wage,
               c.squad_status   AS current_squad,
               pds.morale       AS morale,
               pds.happiness_club,
               cs_from.reputation AS from_club_rep,
               cs_to.reputation   AS to_club_rep
        FROM   player       p
        JOIN   contract     c    ON c.player_id = p.player_id
                                AND c.save_id   = p.save_id
                                AND c.is_active = TRUE
        JOIN   player_dynamic_state pds ON pds.player_id = p.player_id
                                       AND pds.save_id   = p.save_id
        LEFT   JOIN club_season cs_from ON cs_from.club_id  = p.current_club_id
                                       AND cs_from.save_id  = p.save_id
        LEFT   JOIN club_season cs_to   ON cs_to.club_id    = %s
                                       AND cs_to.save_id    = p.save_id
        WHERE  p.player_id = %s AND p.save_id = %s
        """,
        (neg["to_club_id"], neg["player_id"], save_id),
    )
    pdata = dict(cur.fetchone())

    accepts = _player_wage_decision(
        offered_weekly_wage  = offered_weekly_wage,
        current_wage         = pdata["current_wage"] or 0,
        current_squad_status = pdata["current_squad"],
        offered_squad_status = offered_squad_status,
        from_club_rep        = pdata.get("from_club_rep") or 1000,
        to_club_rep          = pdata.get("to_club_rep")   or 1000,
        player_morale        = pdata.get("morale") or 0,
        happiness_club       = pdata.get("happiness_club") or 0,
        potential            = pdata["potential"],
        current_overall      = pdata["current_overall"],
    )

    if accepts:
        cur.execute(
            """
            UPDATE transfer_negotiation
            SET status       = 'player_agreed',
                offered_wage = %s,
                updated_at   = NOW()
            WHERE negotiation_id = %s
            """,
            (offered_weekly_wage, negotiation_id),
        )
        neg.update({"status": "player_agreed", "offered_wage": offered_weekly_wage})
    else:
        clause = neg.get("clause_proposal") or {}
        clause["player_min_wage"] = int(pdata["current_wage"] * 1.12)  # player wants 12% raise
        cur.execute(
            """
            UPDATE transfer_negotiation
            SET status          = 'player_negotiating',
                offered_wage    = %s,
                clause_proposal = %s::jsonb,
                updated_at      = NOW()
            WHERE negotiation_id = %s
            """,
            (offered_weekly_wage,
             str(clause).replace("'", '"'),
             negotiation_id),
        )
        neg.update({"status": "player_negotiating", "offered_wage": offered_weekly_wage,
                    "clause_proposal": clause})

    return neg


def run_medical_check(
    cur:            DBCursor,
    save_id:        int,
    negotiation_id: int,
    rng_seed:       Optional[int] = None,
) -> Dict[str, Any]:
    """
    State: player_agreed → medical → completed | rejected

    Medical failure probability based on injury_proneness.
    P(medical_fail) = injury_proneness / 99.0 * 0.06   → max ~6% failure rate.
    A player who has never been injured (injury_proneness=1) fails in <0.1% of cases.
    """
    cur.execute(
        "SELECT player_id FROM transfer_negotiation WHERE negotiation_id = %s AND save_id = %s",
        (negotiation_id, save_id),
    )
    neg = cur.fetchone()
    if neg is None:
        raise ValueError(f"Müzakere {negotiation_id} bulunamadı")

    cur.execute(
        "SELECT injury_proneness FROM player WHERE player_id = %s AND save_id = %s",
        (neg["player_id"], save_id),
    )
    p = cur.fetchone()
    injury_proneness = (p or {}).get("injury_proneness", 30)

    fail_prob = (injury_proneness / 99.0) * 0.06    # 0% – 6%

    rng = random.Random(rng_seed)
    medical_passed = rng.random() >= fail_prob

    if medical_passed:
        _update_negotiation_status(cur, negotiation_id, "completed")
        return {"status": "completed", "negotiation_id": negotiation_id}
    else:
        _update_negotiation_status(cur, negotiation_id, "rejected",
                                   detail={"reason": "medical_failed"})
        return {"status": "rejected", "negotiation_id": negotiation_id,
                "reason": "medical_failed"}


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 4 — ATOMIK TRANSFER TRANSACTION (ARCHITECTURE §7.3)
# MUST be called inside an open transaction; caller commits.
# ═══════════════════════════════════════════════════════════════════════════════

def execute_completed_transfer(
    cur:            DBCursor,
    save_id:        int,
    negotiation_id: int,
    new_contract:   Dict[str, Any],  # keys: end_date, weekly_wage, signing_bonus,
                                      #        release_clause, transfer_value_estimate,
                                      #        squad_status
    season_label:   str,
    game_date:      date,
) -> Dict[str, Any]:
    """
    9-step atomic write bundle (ARCHITECTURE.md §7.3).

    Steps:
    1.  Fetch completed negotiation
    2.  INSERT transfer (immutable history)
    3.  Deactivate old contract
    4.  INSERT new contract
    5.  UPDATE player (current_club_id, status, value)
    6.  Deduct fee from buying club (balance + transfer_budget)
    7.  Add fee proceeds to selling club (balance) — subtract sell_on_pct share
    8.  Remove player from all selling-club tactic assignments
    9.  Apply sell-on percentage clause if any
   10.  Mark negotiation completed

    Returns dict with transfer_id and new contract_id.
    """
    # ── Step 1: Fetch negotiation ─────────────────────────────────────────
    cur.execute(
        """
        SELECT tn.*, p.current_club_id
        FROM   transfer_negotiation tn
        JOIN   player               p ON p.player_id = tn.player_id
                                     AND p.save_id   = tn.save_id
        WHERE  tn.negotiation_id = %s AND tn.save_id = %s
        """,
        (negotiation_id, save_id),
    )
    neg = dict(cur.fetchone())

    if neg["status"] != "completed":
        raise ValueError(
            f"Transfer 'completed' durumunda değil: {neg['status']}"
        )

    player_id    = neg["player_id"]
    from_club_id = neg["from_club_id"]
    to_club_id   = neg["to_club_id"]
    agreed_fee   = neg["agreed_fee"] or 0
    transfer_type= neg["type"]
    weekly_wage  = neg["offered_wage"] or new_contract.get("weekly_wage", 0)

    # ── Budget constraint check (buying club) ─────────────────────────────
    is_valid, reason = validate_budget_constraints(
        cur, save_id, to_club_id, season_label, agreed_fee, weekly_wage
    )
    if not is_valid:
        raise ValueError(f"Bütçe kısıtı ihlali: {reason}")

    # ── Step 2: INSERT transfer ───────────────────────────────────────────
    cur.execute(
        """
        INSERT INTO transfer
            (save_id, negotiation_id, player_id, from_club_id, to_club_id,
             transfer_date, type, fee, wage_at_transfer)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING transfer_id
        """,
        (
            save_id, negotiation_id, player_id, from_club_id, to_club_id,
            game_date, transfer_type, agreed_fee, weekly_wage,
        ),
    )
    transfer_id = cur.fetchone()["transfer_id"]

    # ── Step 3: Deactivate old contract ───────────────────────────────────
    cur.execute(
        """
        UPDATE contract
        SET    is_active = FALSE
        WHERE  player_id = %s AND save_id = %s AND is_active = TRUE
        """,
        (player_id, save_id),
    )

    # ── Step 4: Insert new contract ───────────────────────────────────────
    signing_bonus = new_contract.get("signing_bonus", 0) or 0
    end_date      = new_contract["end_date"]   # caller must supply
    release_clause= new_contract.get("release_clause")
    tv_estimate   = new_contract.get("transfer_value_estimate",
                                      int(agreed_fee * 1.10))  # default: fee + 10%
    squad_status  = new_contract.get("squad_status", "first_team")

    cur.execute(
        """
        INSERT INTO contract
            (save_id, player_id, club_id, start_date, end_date,
             weekly_wage, signing_bonus, release_clause,
             transfer_value_estimate, squad_status, is_active)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
        RETURNING contract_id
        """,
        (
            save_id, player_id, to_club_id, game_date, end_date,
            weekly_wage, signing_bonus, release_clause,
            tv_estimate, squad_status,
        ),
    )
    contract_id = cur.fetchone()["contract_id"]

    # ── Step 5: Update player ─────────────────────────────────────────────
    cur.execute(
        """
        UPDATE player
        SET    current_club_id = %s,
               status          = 'active'
        WHERE  player_id = %s AND save_id = %s
        """,
        (to_club_id, player_id, save_id),
    )

    # ── Step 6: Deduct fee + signing bonus from buying club ───────────────
    total_outgoing = agreed_fee + signing_bonus
    cur.execute(
        """
        UPDATE club_season
        SET    balance         = balance         - %s,
               transfer_budget = GREATEST(0, transfer_budget - %s)
        WHERE  club_id = %s AND save_id = %s AND season_label = %s
        """,
        (total_outgoing, agreed_fee, to_club_id, save_id, season_label),
    )

    # ── Step 7: Credit selling club (minus sell-on share) ─────────────────
    sell_on_share = _calculate_sell_on_share(cur, save_id, player_id, agreed_fee)
    net_proceeds  = agreed_fee - sell_on_share

    if from_club_id is not None and net_proceeds > 0:
        cur.execute(
            """
            UPDATE club_season
            SET    balance = balance + %s
            WHERE  club_id = %s AND save_id = %s AND season_label = %s
            """,
            (net_proceeds, from_club_id, save_id, season_label),
        )

    # ── Step 8: Remove player from selling club's tactic assignments ──────
    if from_club_id is not None:
        cur.execute(
            """
            DELETE FROM club_tactic_assignment
            WHERE  player_id       = %s
              AND  club_tactic_id IN (
                  SELECT ct.club_tactic_id
                  FROM   club_tactic ct
                  WHERE  ct.club_id = %s AND ct.save_id = %s
              )
            """,
            (player_id, from_club_id, save_id),
        )

    # ── Step 9: Pay previous-club sell-on beneficiary ─────────────────────
    if sell_on_share > 0:
        _pay_sell_on_to_beneficiary(
            cur, save_id, player_id, sell_on_share, season_label
        )

    # ── Step 10: Mark negotiation final ───────────────────────────────────
    # Status is already 'completed' from run_medical_check; just set timestamp.
    cur.execute(
        "UPDATE transfer_negotiation SET updated_at = NOW() WHERE negotiation_id = %s",
        (negotiation_id,),
    )

    return {
        "transfer_id":  transfer_id,
        "contract_id":  contract_id,
        "player_id":    player_id,
        "from_club_id": from_club_id,
        "to_club_id":   to_club_id,
        "fee":          agreed_fee,
        "weekly_wage":  weekly_wage,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 5 — LOAN OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def execute_loan(
    cur:             DBCursor,
    save_id:         int,
    player_id:       int,
    parent_club_id:  int,
    loan_club_id:    int,
    start_date:      date,
    end_date:        date,
    wage_split_pct:  float,    # 0–100: % of weekly_wage paid by loan club
    loan_fee:        int,      # BIGINT kuruş — can be 0
    option_to_buy:   Optional[int],   # BIGINT kuruş price for permanent purchase
    mandatory_buy:   bool,
    recall_allowed:  bool,
    season_label:    str,
) -> Dict[str, Any]:
    """
    Atomik kiralık gönderme işlemi:
    1. INSERT loan_spell (status='active')
    2. UPDATE player.status = 'on_loan'
    3. Transfer loan_fee from loan club to parent club
    4. Adjust weekly wage commitment in both club_seasons

    Etkin kulüp → v_player_effective_club view (ARCHITECTURE §12.2)
    Geri dönerken: recall_loan() veya end_date geçince.
    """
    if not 0 <= wage_split_pct <= 100:
        raise ValueError(f"wage_split_pct 0–100 aralığında olmalı, alınan: {wage_split_pct}")
    if end_date <= start_date:
        raise ValueError("Kiralık bitiş tarihi başlangıçtan sonra olmalı")

    # Get current weekly_wage from active contract
    cur.execute(
        """
        SELECT weekly_wage FROM contract
        WHERE  player_id = %s AND save_id = %s AND is_active = TRUE
        """,
        (player_id, save_id),
    )
    cdata = cur.fetchone()
    if cdata is None:
        raise ValueError(f"Oyuncu {player_id} için aktif sözleşme bulunamadı")
    weekly_wage = cdata["weekly_wage"]

    # ── 1. INSERT loan_spell ──────────────────────────────────────────────
    cur.execute(
        """
        INSERT INTO loan_spell
            (save_id, player_id, parent_club_id, loan_club_id,
             start_date, end_date, wage_split_pct, loan_fee,
             option_to_buy, mandatory_buy, recall_allowed, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active')
        RETURNING loan_id
        """,
        (
            save_id, player_id, parent_club_id, loan_club_id,
            start_date, end_date, wage_split_pct, loan_fee,
            option_to_buy, mandatory_buy, recall_allowed,
        ),
    )
    loan_id = cur.fetchone()["loan_id"]

    # ── 2. Update player status ───────────────────────────────────────────
    cur.execute(
        "UPDATE player SET status = 'on_loan' WHERE player_id = %s AND save_id = %s",
        (player_id, save_id),
    )

    # ── 3. Transfer loan_fee: loan_club pays parent_club ─────────────────
    if loan_fee > 0:
        cur.execute(
            """
            UPDATE club_season SET balance = balance - %s
            WHERE  club_id = %s AND save_id = %s AND season_label = %s
            """,
            (loan_fee, loan_club_id, save_id, season_label),
        )
        cur.execute(
            """
            UPDATE club_season SET balance = balance + %s
            WHERE  club_id = %s AND save_id = %s AND season_label = %s
            """,
            (loan_fee, parent_club_id, save_id, season_label),
        )

    # ── 4. Wage commitment adjustment ────────────────────────────────────
    # Loan club picks up wage_split_pct % of weekly_wage.
    # Parent club effectively saves (100 - wage_split_pct)% — the DB does
    # not store per-week deductions; budget check at step validate_budget_constraints
    # already reads loan_in_wages correctly. No additional DB write needed here.

    # Remove player from parent club's tactic assignments (they're leaving)
    cur.execute(
        """
        DELETE FROM club_tactic_assignment
        WHERE  player_id       = %s
          AND  club_tactic_id IN (
              SELECT club_tactic_id FROM club_tactic
              WHERE  club_id = %s AND save_id = %s
          )
        """,
        (player_id, parent_club_id, save_id),
    )

    return {
        "loan_id":        loan_id,
        "player_id":      player_id,
        "parent_club_id": parent_club_id,
        "loan_club_id":   loan_club_id,
        "start_date":     start_date,
        "end_date":       end_date,
        "wage_split_pct": wage_split_pct,
        "weekly_wage_loan_share": int(weekly_wage * wage_split_pct / 100),
    }


def recall_loan(
    cur:          DBCursor,
    save_id:      int,
    loan_id:      int,
    recall_date:  date,
    season_label: str,
) -> Dict[str, Any]:
    """
    Recall a player from loan (parent club exercises recall right).
    Sets loan_spell.status = 'recalled' and restores player to parent squad.
    Raises ValueError if recall_allowed = FALSE.
    """
    cur.execute(
        "SELECT * FROM loan_spell WHERE loan_id = %s AND save_id = %s",
        (loan_id, save_id),
    )
    ls = dict(cur.fetchone())

    if ls["status"] != "active":
        raise ValueError(f"Kiralık aktif değil: {ls['status']}")
    if not ls["recall_allowed"]:
        raise ValueError("Bu sözleşmede geri çağırma hakkı yok")

    cur.execute(
        """
        UPDATE loan_spell
        SET    status   = 'recalled',
               end_date = %s
        WHERE  loan_id  = %s
        """,
        (recall_date, loan_id),
    )

    # Restore player to parent squad
    cur.execute(
        """
        UPDATE player
        SET    status = 'active'
        WHERE  player_id = %s AND save_id = %s
        """,
        (ls["player_id"], save_id),
    )

    # Remove from loan club tactics
    cur.execute(
        """
        DELETE FROM club_tactic_assignment
        WHERE  player_id       = %s
          AND  club_tactic_id IN (
              SELECT club_tactic_id FROM club_tactic
              WHERE  club_id = %s AND save_id = %s
          )
        """,
        (ls["player_id"], ls["loan_club_id"], save_id),
    )

    return {"loan_id": loan_id, "status": "recalled", "recall_date": recall_date}


def convert_loan_to_permanent(
    cur:            DBCursor,
    save_id:        int,
    loan_id:        int,
    new_contract:   Dict[str, Any],
    season_label:   str,
    game_date:      date,
) -> Dict[str, Any]:
    """
    Loan club exercises option_to_buy (or mandatory_buy triggers).
    Creates a full permanent transfer via execute_completed_transfer logic.

    Steps:
    1. Validate option_to_buy ≤ agreed purchase price
    2. Create and immediately complete a transfer_negotiation
    3. Execute permanent transfer
    4. Mark loan_spell.status = 'converted'
    """
    cur.execute(
        "SELECT * FROM loan_spell WHERE loan_id = %s AND save_id = %s",
        (loan_id, save_id),
    )
    ls = dict(cur.fetchone())

    if ls["status"] != "active":
        raise ValueError(f"Dönüştürülecek kiralık aktif değil: {ls['status']}")
    if ls["option_to_buy"] is None and not ls["mandatory_buy"]:
        raise ValueError("Bu kiralık sözleşmesinde satın alma opsiyonu yok")

    purchase_fee = ls["option_to_buy"] or 0

    # Create a synthetic completed negotiation
    cur.execute(
        """
        INSERT INTO transfer_negotiation
            (save_id, player_id, from_club_id, to_club_id, type, status,
             offered_fee, agreed_fee, offered_wage, deadline,
             created_at, updated_at)
        VALUES (%s, %s, %s, %s, 'permanent', 'completed',
                %s, %s, %s, %s, NOW(), NOW())
        RETURNING negotiation_id
        """,
        (
            save_id, ls["player_id"], ls["parent_club_id"], ls["loan_club_id"],
            purchase_fee, purchase_fee,
            new_contract.get("weekly_wage", 0),
            game_date + timedelta(days=1),
        ),
    )
    neg_id = cur.fetchone()["negotiation_id"]

    result = execute_completed_transfer(
        cur, save_id, neg_id, new_contract, season_label, game_date
    )

    # Mark loan as converted
    cur.execute(
        "UPDATE loan_spell SET status = 'converted' WHERE loan_id = %s",
        (loan_id,),
    )

    result["loan_converted_from"] = loan_id
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 6 — CLEANUP
# ═══════════════════════════════════════════════════════════════════════════════

def expire_stale_negotiations(
    cur:       DBCursor,
    save_id:   int,
    game_date: date,
) -> int:
    """
    Expire all open negotiations whose deadline has passed.
    Returns number of negotiations expired.
    """
    cur.execute(
        """
        UPDATE transfer_negotiation
        SET    status     = 'expired',
               updated_at = NOW()
        WHERE  save_id    = %s
          AND  deadline  < %s
          AND  status NOT IN ('completed', 'rejected', 'expired', 'withdrawn')
        """,
        (save_id, game_date),
    )
    return cur.rowcount


def complete_expired_loans(
    cur:          DBCursor,
    save_id:      int,
    game_date:    date,
) -> List[int]:
    """
    Find all active loans whose end_date has passed and mark them completed.
    Returns list of loan_ids processed.
    """
    cur.execute(
        """
        SELECT loan_id, player_id, parent_club_id, loan_club_id, mandatory_buy
        FROM   loan_spell
        WHERE  save_id = %s AND status = 'active' AND end_date <= %s
        """,
        (save_id, game_date),
    )
    loans = [dict(r) for r in cur.fetchall()]
    processed = []

    for ls in loans:
        # Restore player to parent if not mandatory buy
        if not ls["mandatory_buy"]:
            cur.execute(
                "UPDATE player SET status = 'active' WHERE player_id = %s AND save_id = %s",
                (ls["player_id"], save_id),
            )
            cur.execute(
                "UPDATE loan_spell SET status = 'completed' WHERE loan_id = %s",
                (ls["loan_id"],),
            )
            # Remove from loan club tactics
            cur.execute(
                """
                DELETE FROM club_tactic_assignment
                WHERE  player_id       = %s
                  AND  club_tactic_id IN (
                      SELECT club_tactic_id FROM club_tactic
                      WHERE  club_id = %s AND save_id = %s
                  )
                """,
                (ls["player_id"], ls["loan_club_id"], save_id),
            )
        processed.append(ls["loan_id"])

    return processed


# ═══════════════════════════════════════════════════════════════════════════════
# PRIVATE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _update_negotiation_status(
    cur: DBCursor,
    negotiation_id: int,
    new_status: str,
    agreed_fee: Optional[int] = None,
    detail: Optional[Dict] = None,
) -> None:
    if agreed_fee is not None:
        cur.execute(
            """
            UPDATE transfer_negotiation
            SET status = %s, agreed_fee = %s, updated_at = NOW()
            WHERE negotiation_id = %s
            """,
            (new_status, agreed_fee, negotiation_id),
        )
    elif detail:
        import json
        cur.execute(
            """
            UPDATE transfer_negotiation
            SET status          = %s,
                clause_proposal = %s::jsonb,
                updated_at      = NOW()
            WHERE negotiation_id = %s
            """,
            (new_status, json.dumps(detail), negotiation_id),
        )
    else:
        cur.execute(
            "UPDATE transfer_negotiation SET status = %s, updated_at = NOW() WHERE negotiation_id = %s",
            (new_status, negotiation_id),
        )


def _club_fee_decision(
    offered_fee:     int,
    tv_estimate:     int,
    release_clause:  Optional[int],
    squad_status:    str,
    remaining_days:  int,
) -> Tuple[str, int]:
    """
    Returns (decision, counter_fee).
    decision ∈ {'accept', 'counter', 'reject'}
    counter_fee = the fee the selling club wants instead.
    """
    # Legal obligation: release clause triggered
    if release_clause is not None and offered_fee >= release_clause:
        return "accept", offered_fee

    # Squad status multiplier → adjusts asking price
    status_mult = {
        "key_player": 1.35, "first_team": 1.10,
        "rotation":   0.95, "prospect":   0.85, "surplus": 0.70,
    }.get(squad_status, 1.00)

    # Contract urgency: nearing expiry = must sell cheaper
    if remaining_days < 180:
        urgency_mult = 0.60
    elif remaining_days < 365:
        urgency_mult = 0.78
    elif remaining_days < 730:
        urgency_mult = 0.91
    else:
        urgency_mult = 1.00

    asking_price = int(tv_estimate * status_mult * urgency_mult)

    # Decision thresholds (as fraction of asking price)
    if offered_fee >= asking_price:
        return "accept", offered_fee
    elif offered_fee >= asking_price * 0.88:
        return "accept", offered_fee          # small gap → accept
    elif offered_fee >= asking_price * 0.72:
        return "counter", asking_price        # medium gap → counter at full price
    elif offered_fee >= asking_price * 0.52:
        return "counter", int(asking_price * 1.04)  # big gap → counter slightly above
    else:
        return "reject", asking_price         # too low → reject, tell buyer what minimum is


def _player_wage_decision(
    offered_weekly_wage:  int,
    current_wage:         int,
    current_squad_status: str,
    offered_squad_status: str,
    from_club_rep:        int,
    to_club_rep:          int,
    player_morale:        int,   # −100 to +100
    happiness_club:       int,   # −100 to +100
    potential:            int,
    current_overall:      int,
) -> bool:
    """
    Player AI: decides whether to accept the contract offer.

    Key factors:
    - Wage ratio (offered / current): most important
    - Club reputation improvement: players chase trophies
    - Squad status improvement: rotation player wants to become key
    - Unhappy players (low morale, low happiness) are easier to convince
    - Young players with high potential accept slight pay cuts for bigger clubs
    """
    if current_wage <= 0:
        return True    # free agent, always accepts reasonable offers

    wage_ratio  = offered_weekly_wage / current_wage
    rep_diff    = to_club_rep - from_club_rep
    status_rank = {"surplus": 0, "prospect": 1, "rotation": 2,
                   "first_team": 3, "key_player": 4}
    status_gain = (status_rank.get(offered_squad_status, 2)
                   - status_rank.get(current_squad_status, 2))

    # Unhappiness makes players easier to convince
    unhappy_bonus = max(0.0, (-player_morale - 20) / 100.0 * 0.30)   # up to +30%
    # Young high-potential players want big club exposure even at lower wage
    young_ambition = max(0.0, (potential - current_overall) / 99.0 * 0.15)

    effective_wage_threshold = 1.05 - unhappy_bonus - young_ambition  # default ~1.05

    # Direct acceptance conditions
    if wage_ratio >= 1.30:
        return True    # 30%+ raise → always accept
    if wage_ratio >= effective_wage_threshold and rep_diff >= 0:
        return True    # meets threshold + no rep downgrade
    if wage_ratio >= 1.00 and rep_diff >= 1500:
        return True    # same wage but major rep upgrade (e.g., moving to Galatasaray)
    if wage_ratio >= 1.00 and status_gain >= 2:
        return True    # same wage but from rotation to key player
    if wage_ratio >= 0.85 and rep_diff >= 3000 and potential >= 80:
        return True    # small cut, massive club, high potential youngster
    if current_squad_status == "surplus" and wage_ratio >= 0.75:
        return True    # unwanted player accepts up to 25% cut to leave

    return False


def _calculate_sell_on_share(
    cur:       DBCursor,
    save_id:   int,
    player_id: int,
    sale_fee:  int,
) -> int:
    """
    Find any active sell_on_pct clause from the most recent PREVIOUS transfer.
    Returns the amount to be paid to the original club.
    """
    cur.execute(
        """
        SELECT cc.percentage, t.from_club_id AS beneficiary_club_id
        FROM   transfer       t
        JOIN   contract       c  ON c.player_id  = t.player_id
                                AND c.save_id    = t.save_id
                                AND c.is_active  = FALSE
                                AND c.club_id    = t.from_club_id
        JOIN   contract_clause cc ON cc.contract_id = c.contract_id
                                 AND cc.type = 'sell_on_pct'
        WHERE  t.player_id = %s AND t.save_id = %s
        ORDER  BY t.transfer_date DESC
        LIMIT  1
        """,
        (player_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        return 0
    pct = float(row["percentage"] or 0)
    return int(sale_fee * pct / 100.0)


def _pay_sell_on_to_beneficiary(
    cur:          DBCursor,
    save_id:      int,
    player_id:    int,
    amount:       int,
    season_label: str,
) -> None:
    """Credit the sell-on share to the beneficiary club's balance."""
    cur.execute(
        """
        SELECT t.from_club_id
        FROM   transfer t
        JOIN   contract_clause cc
               ON  cc.type = 'sell_on_pct'
               AND cc.contract_id IN (
                   SELECT contract_id FROM contract
                   WHERE  player_id = t.player_id
                     AND  save_id   = t.save_id
                     AND  club_id   = t.from_club_id
                     AND  is_active = FALSE
               )
        WHERE  t.player_id = %s AND t.save_id = %s
        ORDER  BY t.transfer_date DESC
        LIMIT  1
        """,
        (player_id, save_id),
    )
    row = cur.fetchone()
    if row is None:
        return
    beneficiary_club_id = row["from_club_id"]
    cur.execute(
        """
        UPDATE club_season
        SET    balance = balance + %s
        WHERE  club_id = %s AND save_id = %s AND season_label = %s
        """,
        (amount, beneficiary_club_id, save_id, season_label),
    )
