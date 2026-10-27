
"""Compare current session features against a student's baseline."""

from __future__ import annotations

from math import isfinite
from statistics import mean, pstdev
from typing import Mapping, Sequence


def score_against_student_baseline(
    current_features: Mapping[str, float],
    baseline_observations: Sequence[Mapping[str, float]],
    min_observations: int = 5,
    min_std: float = 1e-6,
) -> dict:
    """Score deviations from a student's observed baseline.

    Returns per-feature scores, contributing features, and an unusualness flag.
    This function does not determine academic misconduct.
    """
    if min_observations < 2:
        raise ValueError("min_observations must be at least 2.")

    if min_std <= 0 or not isfinite(min_std):
        raise ValueError("min_std must be a finite positive number.")

    if len(baseline_observations) < min_observations:
        raise ValueError(
            f"Need at least {min_observations} baseline observations; "
            f"received {len(baseline_observations)}."
        )

    if not current_features:
        raise ValueError("current_features cannot be empty.")

    feature_scores = {}
    feature_stats = {}
    skipped_features = []

    for feature, current_value in current_features.items():
        try:
            value = float(current_value)
        except (TypeError, ValueError):
            skipped_features.append(feature)
            continue

        if not isfinite(value):
            skipped_features.append(feature)
            continue

        values = []
        for observation in baseline_observations:
            raw_value = observation.get(feature)
            try:
                baseline_value = float(raw_value)
            except (TypeError, ValueError):
                continue

            if isfinite(baseline_value):
                values.append(baseline_value)

        if len(values) < min_observations:
            skipped_features.append(feature)
            continue

        baseline_mean = mean(values)
        baseline_std = pstdev(values)

        # A nearly constant feature cannot provide a reliable z-score.
        if baseline_std < min_std:
            score = 0.0 if abs(value - baseline_mean) < min_std else None
        else:
            score = (value - baseline_mean) / baseline_std

        feature_scores[feature] = score
        feature_stats[feature] = {
            "current_value": value,
            "baseline_mean": baseline_mean,
            "baseline_std": baseline_std,
        }

    usable_scores = {
        name: abs(score)
        for name, score in feature_scores.items()
        if score is not None
    }

    # Flag when at least one usable feature deviates by 2.5 standard deviations.
    threshold = 2.5
    contributing_features = [
        name for name, score in usable_scores.items()
        if score >= threshold
    ]

    return {
        "anomaly_score": (
            max(usable_scores.values()) if usable_scores else None
        ),
        "anomaly_flag": bool(contributing_features),
        "threshold": threshold,
        "feature_scores": feature_scores,
        "feature_stats": feature_stats,
        "contributing_features": contributing_features,
        "skipped_features": skipped_features,
        "baseline_observations": len(baseline_observations),
        "interpretation": (
            "Unusual behaviour relative to the available baseline; "
            "requires human review and is not evidence of misconduct."
        ),
    }
