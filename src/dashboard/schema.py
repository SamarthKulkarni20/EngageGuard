import numpy as np
import pandas as pd

ENGAGEMENT_CLASSES = ("Very Low", "Low", "High", "Very High")
REQUIRED_COLUMNS = ("session_id", "student_id", "window_start_sec", "window_end_sec", "engagement_pred")
PROBABILITY_COLUMNS = ("prob_very_low", "prob_low", "prob_high", "prob_very_high")


def validate_prediction_frame(df: pd.DataFrame) -> list[str]:
    errors = []
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        return [f"Missing required column(s): {', '.join(missing)}"]
    if df.empty:
        return ["The CSV contains no prediction rows."]
    for col in ("session_id", "student_id"):
        values = df[col].astype("string")
        if values.isna().any() or values.str.strip().eq("").any():
            errors.append(f"'{col}' contains empty values.")
    times = {}
    for col in ("window_start_sec", "window_end_sec"):
        vals = pd.to_numeric(df[col], errors="coerce")
        if vals.isna().any() or not np.isfinite(vals.to_numpy(dtype=float)).all():
            errors.append(f"'{col}' must contain finite numeric values.")
        else:
            times[col] = vals
    if len(times) == 2 and (times["window_end_sec"] < times["window_start_sec"]).any():
        errors.append("'window_end_sec' must be greater than or equal to 'window_start_sec'.")
    labels = set(df["engagement_pred"].dropna().astype(str))
    if df["engagement_pred"].isna().any() or labels - set(ENGAGEMENT_CLASSES):
        errors.append(f"'engagement_pred' must contain only: {', '.join(ENGAGEMENT_CLASSES)}.")
    present_probs = [c for c in PROBABILITY_COLUMNS if c in df.columns]
    for col in present_probs:
        vals = pd.to_numeric(df[col], errors="coerce")
        if vals.isna().any() or not np.isfinite(vals.to_numpy(dtype=float)).all() or ((vals < 0) | (vals > 1)).any():
            errors.append(f"'{col}' must contain finite probabilities between 0 and 1.")
    if len(present_probs) == 4:
        probs = df[list(PROBABILITY_COLUMNS)].apply(pd.to_numeric, errors="coerce")
        if probs.notna().all(axis=1).all() and not np.isclose(probs.sum(axis=1).to_numpy(), 1, atol=0.03).all():
            errors.append("The four class probabilities must sum to approximately 1 (tolerance 0.03).")
    if "anomaly_score" in df.columns:
        vals = pd.to_numeric(df["anomaly_score"], errors="coerce")
        if vals.isna().any() or not np.isfinite(vals.to_numpy(dtype=float)).all():
            errors.append("'anomaly_score' must contain finite numeric values.")
    if "anomaly_flag" in df.columns:
        vals = df["anomaly_flag"].astype(str).str.strip().str.lower()
        if df["anomaly_flag"].isna().any() or not set(vals).issubset({"true", "false", "1", "0", "yes", "no"}):
            errors.append("'anomaly_flag' accepts true/false, 1/0, or yes/no.")
    return errors


def normalize_flags(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "anomaly_flag" in out.columns:
        mapping = {"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False}
        out["anomaly_flag"] = out["anomaly_flag"].astype(str).str.strip().str.lower().map(mapping)
    return out
