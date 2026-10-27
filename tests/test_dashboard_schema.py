import pandas as pd
from src.dashboard.demo_data import make_demo_data
from src.dashboard.schema import validate_prediction_frame


def valid_frame():
    return pd.DataFrame({
        "session_id": ["S1"], "student_id": ["STU-001"],
        "window_start_sec": [0], "window_end_sec": [10],
        "engagement_pred": ["High"], "prob_very_low": [0.1],
        "prob_low": [0.2], "prob_high": [0.5], "prob_very_high": [0.2],
        "anomaly_flag": [True],
    })


def test_valid_frame_passes():
    assert validate_prediction_frame(valid_frame()) == []


def test_missing_required_column_fails():
    assert any("Missing required" in e for e in validate_prediction_frame(valid_frame().drop(columns=["student_id"])))


def test_invalid_label_fails():
    df = valid_frame()
    df.loc[0, "engagement_pred"] = "Cheating"
    assert any("engagement_pred" in e for e in validate_prediction_frame(df))


def test_invalid_timestamp_fails():
    df = valid_frame()
    df.loc[0, "window_end_sec"] = -1
    assert any("window_end_sec" in e for e in validate_prediction_frame(df))


def test_invalid_probability_fails():
    df = valid_frame()
    df.loc[0, "prob_high"] = 1.5
    assert any("probabilities" in e for e in validate_prediction_frame(df))


def test_invalid_flag_fails():
    df = valid_frame()
    df["anomaly_flag"] = df["anomaly_flag"].astype(object)
    df.loc[0, "anomaly_flag"] = "maybe"
    assert any(
        "anomaly_flag" in e
        for e in validate_prediction_frame(df)
    )


def test_optional_columns_can_be_absent():
    df = valid_frame()[["session_id", "student_id", "window_start_sec", "window_end_sec", "engagement_pred"]]
    assert validate_prediction_frame(df) == []


def test_demo_is_deterministic():
    pd.testing.assert_frame_equal(make_demo_data(), make_demo_data())
