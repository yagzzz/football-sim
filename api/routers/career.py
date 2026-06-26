"""
api/routers/career.py
Transfer state machine, loan, and squad update endpoints.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.db import get_cursor
from api.schemas import (
    ClubEvaluationRequest,
    CompleteTransferRequest,
    LoanRecallRequest,
    LoanRequest,
    MedicalRequest,
    NegotiationOut,
    PlayerOfferRequest,
    SquadUpdateRequest,
    TransferOfferRequest,
)
from career.transfer_manager import (
    ai_evaluate_club_offer,
    complete_expired_loans,
    convert_loan_to_permanent,
    create_transfer_offer,
    execute_completed_transfer,
    execute_loan,
    expire_stale_negotiations,
    player_evaluate_offer,
    recall_loan,
    run_medical_check,
)

router = APIRouter(prefix="/career", tags=["Career"])


# ── Transfer state machine ────────────────────────────────────────────────────

@router.post("/transfer/create", response_model=NegotiationOut)
def transfer_create(req: TransferOfferRequest, cur=Depends(get_cursor)):
    """State: [*] → proposed"""
    try:
        neg = create_transfer_offer(
            cur,
            save_id=req.save_id,
            player_id=req.player_id,
            from_club_id=req.from_club_id,
            to_club_id=req.to_club_id,
            transfer_type=req.transfer_type,
            offered_fee=req.offered_fee,
            deadline=req.deadline,
            game_date=req.game_date,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return NegotiationOut(
        negotiation_id=neg["negotiation_id"],
        status=neg["status"],
        offered_fee=neg.get("offered_fee"),
        agreed_fee=neg.get("agreed_fee"),
        offered_wage=neg.get("offered_wage"),
    )


@router.post("/transfer/evaluate-club", response_model=NegotiationOut)
def transfer_eval_club(req: ClubEvaluationRequest, cur=Depends(get_cursor)):
    """State: proposed → club_negotiating | club_agreed | rejected"""
    try:
        neg = ai_evaluate_club_offer(
            cur, req.save_id, req.negotiation_id, req.game_date
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return NegotiationOut(
        negotiation_id=req.negotiation_id,
        status=neg["status"],
        offered_fee=neg.get("offered_fee"),
        agreed_fee=neg.get("agreed_fee"),
        offered_wage=neg.get("offered_wage"),
        detail=neg.get("clause_proposal"),
    )


@router.post("/transfer/evaluate-player", response_model=NegotiationOut)
def transfer_eval_player(req: PlayerOfferRequest, cur=Depends(get_cursor)):
    """State: club_agreed → player_negotiating | player_agreed | rejected"""
    try:
        neg = player_evaluate_offer(
            cur, req.save_id, req.negotiation_id,
            req.offered_weekly_wage, req.offered_squad_status, req.game_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return NegotiationOut(
        negotiation_id=req.negotiation_id,
        status=neg["status"],
        offered_fee=neg.get("offered_fee"),
        agreed_fee=neg.get("agreed_fee"),
        offered_wage=neg.get("offered_wage"),
    )


@router.post("/transfer/medical", response_model=NegotiationOut)
def transfer_medical(req: MedicalRequest, cur=Depends(get_cursor)):
    """State: player_agreed → medical → completed | rejected"""
    try:
        result = run_medical_check(cur, req.save_id, req.negotiation_id, req.rng_seed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return NegotiationOut(
        negotiation_id=req.negotiation_id,
        status=result["status"],
        offered_fee=None, agreed_fee=None, offered_wage=None,
        detail={"reason": result.get("reason")},
    )


@router.post("/transfer/complete")
def transfer_complete(req: CompleteTransferRequest, cur=Depends(get_cursor)):
    """
    State: completed → execute 9-step atomic transfer transaction.
    Returns transfer_id and contract_id.
    """
    new_contract = {
        "end_date":                req.end_date,
        "weekly_wage":             req.weekly_wage,
        "signing_bonus":           req.signing_bonus,
        "release_clause":          req.release_clause,
        "squad_status":            req.squad_status,
        "transfer_value_estimate": int(req.weekly_wage * 52 * 3),  # rough estimate
    }
    try:
        result = execute_completed_transfer(
            cur, req.save_id, req.negotiation_id,
            new_contract, req.season_label, req.game_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return result


# ── Loan ─────────────────────────────────────────────────────────────────────

@router.post("/loan/create")
def loan_create(req: LoanRequest, cur=Depends(get_cursor)):
    """Execute a loan move atomically."""
    try:
        result = execute_loan(
            cur,
            save_id=req.save_id,
            player_id=req.player_id,
            parent_club_id=req.parent_club_id,
            loan_club_id=req.loan_club_id,
            start_date=req.start_date,
            end_date=req.end_date,
            wage_split_pct=req.wage_split_pct,
            loan_fee=req.loan_fee,
            option_to_buy=req.option_to_buy,
            mandatory_buy=req.mandatory_buy,
            recall_allowed=req.recall_allowed,
            season_label=req.season_label,
        )
    except (ValueError, Exception) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return result


@router.post("/loan/recall")
def loan_recall(req: LoanRecallRequest, cur=Depends(get_cursor)):
    """Recall a player from loan."""
    try:
        result = recall_loan(cur, req.save_id, req.loan_id, req.recall_date, req.season_label)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return result


@router.post("/loan/expire-all")
def loan_expire_all(save_id: int, game_date_str: str, cur=Depends(get_cursor)):
    """Expire all loans that have passed their end_date."""
    from datetime import date
    try:
        game_date = date.fromisoformat(game_date_str)
        processed = complete_expired_loans(cur, save_id, game_date)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"expired_loans": len(processed), "loan_ids": processed}


@router.post("/negotiations/expire")
def negotiations_expire(save_id: int, game_date_str: str, cur=Depends(get_cursor)):
    """Mark past-deadline negotiations as expired."""
    from datetime import date
    game_date = date.fromisoformat(game_date_str)
    count = expire_stale_negotiations(cur, save_id, game_date)
    return {"expired_count": count}


# ── Squad update ──────────────────────────────────────────────────────────────

@router.post("/squad/update")
def squad_update(req: SquadUpdateRequest, cur=Depends(get_cursor)):
    """
    Replace all club_tactic_assignment rows for a tactic with new assignments.
    """
    # Validate slot range
    for a in req.assignments:
        if not (0 <= a.slot_index <= 15):
            raise HTTPException(
                status_code=422,
                detail=f"slot_index {a.slot_index} geçersiz (0–15 aralığı bekleniyor)",
            )

    # Verify tactic belongs to club and save
    cur.execute(
        "SELECT 1 FROM club_tactic WHERE club_tactic_id=%s AND club_id=%s AND save_id=%s",
        (req.tactic_id, req.club_id, req.save_id),
    )
    if cur.fetchone() is None:
        raise HTTPException(status_code=404, detail="Taktik bulunamadı")

    # Delete existing assignments for this tactic
    cur.execute(
        "DELETE FROM club_tactic_assignment WHERE club_tactic_id = %s",
        (req.tactic_id,),
    )

    # Insert new assignments
    if req.assignments:
        cur.executemany(
            """
            INSERT INTO club_tactic_assignment
                (club_tactic_id, slot_index, player_id, role, duty)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [
                (req.tactic_id, a.slot_index, a.player_id, a.role, a.duty)
                for a in req.assignments
            ],
        )

    return {"updated": len(req.assignments), "tactic_id": req.tactic_id}
