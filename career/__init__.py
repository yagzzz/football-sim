"""
career/__init__.py
Public API surface for Football-Sim Career Services.

from career import (
    # Transfer & Loan
    create_transfer_offer,
    ai_evaluate_club_offer,
    player_evaluate_offer,
    run_medical_check,
    execute_completed_transfer,
    execute_loan,
    recall_loan,
    convert_loan_to_permanent,
    expire_stale_negotiations,
    complete_expired_loans,
    validate_budget_constraints,
    estimate_market_value,
    update_player_value,

    # Development
    DevelopmentEngine,
    PHYSICAL_ATTRS,
    TECHNICAL_ATTRS,
    MENTAL_ATTRS,
    GK_ATTRS,
    ALL_ATTRS,
)
"""

from .transfer_manager import (
    ai_evaluate_club_offer,
    complete_expired_loans,
    convert_loan_to_permanent,
    create_transfer_offer,
    estimate_market_value,
    execute_completed_transfer,
    execute_loan,
    expire_stale_negotiations,
    player_evaluate_offer,
    recall_loan,
    run_medical_check,
    update_player_value,
    validate_budget_constraints,
)
from .development import (
    ALL_ATTRS,
    GK_ATTRS,
    MENTAL_ATTRS,
    OVERALL_WEIGHTS,
    PHYSICAL_ATTRS,
    POSITION_PRIMARY,
    TECHNICAL_ATTRS,
    DevelopmentEngine,
    _age_growth_factor,
    _mental_decline,
    _physical_decline,
    _rating_quality_factor,
    _technical_decline,
)

__all__ = [
    # Transfer & Loan
    "create_transfer_offer",
    "ai_evaluate_club_offer",
    "player_evaluate_offer",
    "run_medical_check",
    "execute_completed_transfer",
    "execute_loan",
    "recall_loan",
    "convert_loan_to_permanent",
    "expire_stale_negotiations",
    "complete_expired_loans",
    "validate_budget_constraints",
    "estimate_market_value",
    "update_player_value",
    # Development
    "DevelopmentEngine",
    "PHYSICAL_ATTRS",
    "TECHNICAL_ATTRS",
    "MENTAL_ATTRS",
    "GK_ATTRS",
    "ALL_ATTRS",
    "OVERALL_WEIGHTS",
    "POSITION_PRIMARY",
    "_age_growth_factor",
    "_rating_quality_factor",
    "_physical_decline",
    "_technical_decline",
    "_mental_decline",
]
