"""Leakage-confidence/impact ranking on top of *confirmed* discrepancies.

Section 4 is explicit that this is ranking, not clause parsing: reconciliation
(services/reconciliation.py) has already decided a discrepancy exists. This
module only orders the resulting cases so Finance works the highest-value,
highest-confidence ones first.

Uses scikit-learn's MinMaxScaler for normalization today. Once enough
resolved/dismissed cases exist to supervise a model, swap
`rank_cases`'s scoring step for a trained XGBoost regressor predicting
P(case gets confirmed) — the feature vector below is already shaped for that.
"""
import numpy as np
from sklearn.preprocessing import MinMaxScaler

from app.models.recovery_case import RecoveryCase


def _feature_matrix(cases: list[RecoveryCase]) -> np.ndarray:
    return np.array(
        [[abs(float(c.delta_amount)), float(c.confidence_score)] for c in cases],
        dtype=float,
    )


def rank_cases(cases: list[RecoveryCase]) -> list[tuple[RecoveryCase, float]]:
    """Returns cases paired with a 0-1 leakage-priority score, sorted descending."""
    if not cases:
        return []

    features = _feature_matrix(cases)
    if len(cases) == 1:
        normalized = np.array([[1.0, features[0][1]]])
    else:
        normalized = MinMaxScaler().fit_transform(features)

    # Weight dollar impact slightly above confidence: a big-dollar, medium-confidence
    # case is still worth surfacing before a tiny, high-confidence one.
    impact_weight, confidence_weight = 0.6, 0.4
    scores = normalized[:, 0] * impact_weight + normalized[:, 1] * confidence_weight

    ranked = sorted(zip(cases, scores.tolist()), key=lambda pair: pair[1], reverse=True)
    return ranked
