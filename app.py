from src.models.predict_temporal import predict_clip_temporal
from pathlib import Path
import json

import pandas as pd
import streamlit as st

from src.dashboard.demo_data import make_demo_data
from src.dashboard.data_loader import load_uploaded_csv
from src.dashboard.schema import (
    ENGAGEMENT_CLASSES,
    REQUIRED_COLUMNS,
    validate_prediction_frame,
)
from src.models.predict_engagement import predict_images
from src.anomaly.student_baseline import score_against_student_baseline


st.set_page_config(
    page_title="EngageGuard",
    page_icon="ðŸ“Š",
    layout="wide",
)

from EngageGuard_Host.access import require_instructor
require_instructor()

st.title("EngageGuard")
st.subheader("Student Engagement and Review Dashboard")
st.caption(
    "Prototype for multimodal engagement analytics and instructor-led review."
)

mode = st.sidebar.radio(
    "Workspace",
    [
        "Dashboard",
        "Predict engagement from frames",
        "Student baseline analysis",
    ],
)

# ---------------------------------------------------------------------
# WORKSPACE 1: EXISTING DASHBOARD
# ---------------------------------------------------------------------
if mode == "Dashboard":
    source = st.sidebar.radio(
        "Data source",
        ["Synthetic demo data", "Upload prediction CSV"],
    )

    if source == "Synthetic demo data":
        df = make_demo_data()
        st.warning(
            "DEMO MODE â€” SYNTHETIC DATA ONLY. These records are illustrative, "
            "not predictions from a trained model or observations of actual students."
        )
    else:
        uploaded = st.sidebar.file_uploader(
            "Upload prediction results (.csv)",
            type=["csv"],
        )

        if uploaded is None:
            st.info("Upload a CSV containing these required columns:")
            st.code(", ".join(REQUIRED_COLUMNS))
            st.stop()

        try:
            df = load_uploaded_csv(uploaded)
        except Exception as exc:
            st.error(f"Could not read CSV: {exc}")
            st.stop()

        errors = validate_prediction_frame(df)
        if errors:
            st.error("Please correct the uploaded CSV:")
            for error in errors:
                st.write(f"- {error}")
            st.stop()

        st.info(
            "Uploaded prediction results; values have not been independently verified."
        )

    st.sidebar.header("Filters")
    students = sorted(df.student_id.astype(str).unique())
    sessions = sorted(df.session_id.astype(str).unique())

    selected_students = st.sidebar.multiselect(
        "Students", students, default=students
    )
    selected_sessions = st.sidebar.multiselect(
        "Sessions", sessions, default=sessions
    )
    review_only = st.sidebar.checkbox("Only flagged for review")

    filtered = df[
        df.student_id.astype(str).isin(selected_students)
        & df.session_id.astype(str).isin(selected_sessions)
    ].copy()

    if review_only:
        if "anomaly_flag" in filtered.columns:
            filtered = filtered[filtered.anomaly_flag]
        else:
            filtered = filtered.iloc[0:0]

    if filtered.empty:
        st.warning("No rows match the selected filters.")
        st.stop()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Students", filtered.student_id.nunique())
    c2.metric("Sessions", filtered.session_id.nunique())

    if "anomaly_flag" in filtered.columns:
        c3.metric(
            "Windows flagged for review",
            int(filtered.anomaly_flag.fillna(False).astype(bool).sum()),
        )
    else:
        c3.metric("Windows flagged for review", "Not available")

    if {"prob_high", "prob_very_high"}.issubset(filtered.columns):
        higher = (
            pd.to_numeric(filtered["prob_high"], errors="coerce")
            + pd.to_numeric(filtered["prob_very_high"], errors="coerce")
        )
        c4.metric("Mean higher-engagement probability", f"{higher.mean():.1%}")
    else:
        c4.metric("Mean higher-engagement probability", "Not available")

    left, right = st.columns(2)

    with left:
        st.markdown("### Predicted engagement distribution")
        counts = filtered.engagement_pred.value_counts().reindex(
            ENGAGEMENT_CLASSES, fill_value=0
        )
        st.bar_chart(counts)
        st.dataframe(
            counts.rename_axis("Engagement class")
            .rename("Windows")
            .reset_index(),
            hide_index=True,
            width="stretch",
        )

    with right:
        st.markdown("### Session-window timeline")
        student = st.selectbox(
            "Student to inspect",
            sorted(filtered.student_id.astype(str).unique()),
        )
        timeline = filtered[
            filtered.student_id.astype(str) == student
        ].sort_values("window_start_sec")

        if "anomaly_score" in timeline.columns:
            st.line_chart(
                timeline.set_index("window_start_sec")[["anomaly_score"]]
            )
            st.caption(
                "Anomaly scores indicate unusualness relative to a baseline, "
                "not probabilities of cheating."
            )
        elif {"prob_high", "prob_very_high"}.issubset(timeline.columns):
            timeline = timeline.assign(
                higher_engagement_probability=(
                    timeline["prob_high"] + timeline["prob_very_high"]
                )
            )
            st.line_chart(
                timeline.set_index("window_start_sec")[
                    ["higher_engagement_probability"]
                ]
            )
        else:
            st.dataframe(
                timeline[
                    [
                        "session_id",
                        "window_start_sec",
                        "window_end_sec",
                        "engagement_pred",
                    ]
                ],
                hide_index=True,
                width="stretch",
            )

    st.divider()
    st.markdown("### Human-review queue")
    st.caption(
        "A review flag identifies a window to inspect; it does not establish misconduct."
    )

    queue = (
        filtered[filtered.anomaly_flag]
        if "anomaly_flag" in filtered.columns
        else filtered.iloc[0:0]
    )

    if queue.empty:
        st.info("No review-flagged windows in the current selection.")
    else:
        cols = [
            col for col in [
                "student_id",
                "session_id",
                "window_start_sec",
                "window_end_sec",
                "engagement_pred",
                "anomaly_score",
                "explanation",
            ]
            if col in queue.columns
        ]

        st.dataframe(queue[cols], hide_index=True, width="stretch")
        idx = st.selectbox("Inspect flagged record", queue.index.tolist())
        row = queue.loc[idx]

        with st.expander("Review details", expanded=True):
            for col in cols:
                value = row[col]
                st.write(f"**{col}:**")
                if col == "explanation":
                    st.write(
                        value
                        if pd.notna(value) and str(value).strip()
                        else "No explanation supplied for this record."
                    )
                else:
                    st.write(value)

    st.divider()
    st.markdown("### Prediction records")
    st.dataframe(filtered, hide_index=True, width="stretch")

    st.download_button(
        "Download filtered records as CSV",
        filtered.to_csv(index=False).encode("utf-8"),
        "engageguard_filtered_predictions.csv",
        "text/csv",
    )

# ---------------------------------------------------------------------
# WORKSPACE 2: REAL MODEL INFERENCE
# ---------------------------------------------------------------------
elif mode == "Predict engagement from frames":
    st.markdown("### Run the trained temporal engagement model")
    st.write(
        "Upload JPG, JPEG, or PNG frames. The model samples a fixed sequence "
        "of frames, extracts MobileNetV2 features, and runs temporal Bi-GRU analysis."
    )

    checkpoint_text = st.text_input(
        "Model checkpoint",
        value="models/temporal_binary/best_binary_temporal_model.pt",
    )

    uploaded_images = st.file_uploader(
        "Upload extracted frames",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
        help="Upload extracted frames representing a video clip sequence.",
    )

    if st.button("Run engagement prediction", type="primary"):
        if not uploaded_images:
            st.error("Upload at least one JPG or PNG image.")
        else:
            try:
                from tempfile import TemporaryDirectory
                from src.models.predict_temporal import predict_clip_temporal

                with st.spinner("Loading temporal model and analyzing clip..."):
                    with TemporaryDirectory() as temp_dir:
                        temp_path = Path(temp_dir)

                        for i, uploaded in enumerate(uploaded_images):
                            safe_name = f"frame_{i:06d}{Path(uploaded.name).suffix.lower()}"
                            (temp_path / safe_name).write_bytes(uploaded.getvalue())

                        result = predict_clip_temporal(
                            frame_dir=temp_path,
                            checkpoint_path=Path(checkpoint_text.strip()),
                            sequence_length=12,
                            device="cpu",
                        )

                st.session_state["last_engageguard_prediction"] = result

            except Exception as exc:
                st.error(f"Prediction failed: {exc}")

    result = st.session_state.get("last_engageguard_prediction")

    if result:
        st.divider()
        st.markdown("### Temporal prediction result")

        a, b, c = st.columns(3)
        a.metric("Frames analyzed", result["frames_analyzed"])
        b.metric("Estimated engagement", result["predicted_engagement"])
        c.metric("Screening status", result["binary_status"])

        probabilities = pd.Series(
            result["probabilities"], name="Class probability"
        )
        st.markdown("#### Engagement class probabilities")
        st.bar_chart(probabilities)
        st.dataframe(
            probabilities.rename_axis("Engagement class").reset_index(),
            hide_index=True,
            width="stretch",
        )

        st.download_button(
            "Download prediction JSON",
            json.dumps(result, indent=2),
            "engageguard_temporal_prediction.json",
            "application/json",
        )

        st.info(
            "Experimental temporal engagement estimate. "
            "Flagged records require human review and are not definitive proof of misconduct."
        )
# ---------------------------------------------------------------------
# WORKSPACE 3: STUDENT BASELINE ANOMALY ANALYSIS
# ---------------------------------------------------------------------
else:
    st.markdown("### Compare observations against a student baseline")
    st.write(
        "Upload historical numerical observations for one student, choose "
        "the features to compare, and enter a current observation. "
        "Use observations from the same student and comparable sessions."
    )

    baseline_file = st.file_uploader(
        "Upload baseline observations CSV",
        type=["csv"],
        key="baseline_csv",
    )

    if baseline_file is None:
        st.info(
            "The CSV should contain multiple historical observations as rows "
            "and numerical behavioural features as columns."
        )
        st.stop()

    try:
        baseline_df = pd.read_csv(baseline_file)
    except Exception as exc:
        st.error(f"Could not read baseline CSV: {exc}")
        st.stop()

    numeric_columns = baseline_df.select_dtypes(
        include="number"
    ).columns.tolist()

    if len(baseline_df) < 5:
        st.warning(
            f"Only {len(baseline_df)} rows supplied. At least 5 baseline "
            "observations are required by the default detector."
        )

    if not numeric_columns:
        st.error("The uploaded CSV contains no numerical feature columns.")
        st.stop()

    selected_features = st.multiselect(
        "Choose numerical features",
        options=numeric_columns,
        default=numeric_columns,
    )

    if not selected_features:
        st.info("Select at least one feature to continue.")
        st.stop()

    st.markdown("#### Current observation")
    st.caption(
        "Enter values measured using the same definitions and units as the baseline."
    )

    current_features = {}
    feature_columns = st.columns(min(3, len(selected_features)))

    for i, feature in enumerate(selected_features):
        series = pd.to_numeric(
            baseline_df[feature], errors="coerce"
        ).dropna()

        default_value = float(series.mean()) if not series.empty else 0.0

        with feature_columns[i % len(feature_columns)]:
            current_features[feature] = st.number_input(
                feature,
                value=default_value,
                format="%.4f",
                key=f"current_feature_{feature}",
            )

    if st.button("Analyze baseline deviation", type="primary"):
        try:
            observations = baseline_df[
                selected_features
            ].to_dict(orient="records")

            result = score_against_student_baseline(
                current_features=current_features,
                baseline_observations=observations,
                min_observations=5,
            )
            st.session_state["last_baseline_result"] = result
        except Exception as exc:
            st.error(f"Baseline analysis failed: {exc}")

    result = st.session_state.get("last_baseline_result")

    if result:
        st.divider()
        st.markdown("### Baseline analysis result")

        score = result["anomaly_score"]
        c1, c2, c3 = st.columns(3)
        c1.metric(
            "Maximum absolute deviation",
            f"{score:.2f} SD" if score is not None else "Unavailable",
        )
        c2.metric(
            "Review flag",
            "Flagged" if result["anomaly_flag"] else "Not flagged",
        )
        c3.metric(
            "Threshold",
            f'{result["threshold"]:.1f} SD',
        )

        st.write(result["interpretation"])

        stats = result["feature_stats"]
        if stats:
            details = []
            for feature, values in stats.items():
                details.append({
                    "Feature": feature,
                    "Current value": values["current_value"],
                    "Baseline mean": values["baseline_mean"],
                    "Baseline standard deviation": values["baseline_std"],
                    "Z-score": result["feature_scores"][feature],
                })

            st.dataframe(
                pd.DataFrame(details),
                hide_index=True,
                width="stretch",
            )

        if result["contributing_features"]:
            st.warning(
                "Features exceeding the review threshold: "
                + ", ".join(result["contributing_features"])
            )
        else:
            st.info(
                "No usable feature exceeded the configured review threshold."
            )

        if result["skipped_features"]:
            st.caption(
                "Skipped or insufficiently variable features: "
                + ", ".join(result["skipped_features"])
            )

        st.download_button(
            "Download baseline analysis JSON",
            json.dumps(result, indent=2),
            "engageguard_baseline_analysis.json",
            "application/json",
        )

st.divider()
st.caption(
    "EngageGuard is a research prototype. Engagement estimates and anomaly "
    "flags require validation and human review. Neither is proof of cheating "
    "or misconduct."
)

