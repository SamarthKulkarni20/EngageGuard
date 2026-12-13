import json
import re
import hashlib
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime

import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import GroupKFold
from sklearn.metrics import (
    average_precision_score,
    roc_auc_score,
    balanced_accuracy_score,
    f1_score,
    recall_score,
    precision_score
)
from threadpoolctl import threadpool_limits

ROOT = Path(
    r"D:\EngageGuardData\supporting\cmose"
)

TARGETS = {
    "balanced_accuracy": 0.70,
    "macro_f1": 0.70,
    "recall": 0.65,
    "precision": 0.40,
    "ROC_AUC": 0.80,
    "review20_recall": 0.60
}

LABELS = {
    "Highly Disengage": 1,
    "Disengage": 1,
    "Engage": 0,
    "Highly Engage": 0
}

NAMES = ["C01_logistic", "C02_rbf_svm"]


def load_train():

    path = ROOT / "final_data_1.json"

    with path.open(encoding="utf-8") as f:
        data = json.load(f)

    groups = defaultdict(list)
    missing = 0

    for key, row in data.items():

        if row["split"] != "train":
            continue

        match = re.fullmatch(
            r"video(\d+)_(\d+)_person(\d+)",
            key
        )

        if not match:
            raise ValueError("Invalid record identifier")

        x = np.asarray(
            row["embeds"], dtype=np.float32
        )

        if x.shape != (1024,) or not np.isfinite(x).all():
            missing += 1
            continue

        y = LABELS[row["label"]]
        session = match.group(1)

        digest = hashlib.sha256(
            x.tobytes()
        ).hexdigest()

        groups[digest].append((x, y, session))

    del data

    records = []
    duplicates = 0
    excluded = 0

    for members in groups.values():

        labels = {r[1] for r in members}
        sessions = {r[2] for r in members}

        # Exclude identical embeddings occurring
        # across sessions or conflicting labels.
        if len(labels) > 1 or len(sessions) > 1:
            excluded += len(members)
            continue

        records.append(members[0])
        duplicates += len(members) - 1

    X = np.stack([r[0] for r in records])
    y = np.array([r[1] for r in records])
    g = np.array([r[2] for r in records])

    print("===== TRAINING DATA =====")
    print("Feature matrix:", X.shape)
    print("Missing/invalid:", missing)
    print("Exact redundant embeddings:", duplicates)
    print("Ambiguous embeddings excluded:", excluded)
    print("Class counts:", dict(Counter(y.tolist())))
    print("Sessions:", len(set(g)))

    for session in sorted(set(g)):
        m = g == session
        print(
            "Session", session,
            "clips:", int(m.sum()),
            "minority:", int(y[m].sum())
        )

    return X, y, g


def build(name):

    if name == "C01_logistic":
        classifier = LogisticRegression(
            C=0.1,
            class_weight="balanced",
            max_iter=1000
        )
    else:
        classifier = SVC(
            C=3.0,
            kernel="rbf",
            gamma="scale",
            class_weight="balanced",
            cache_size=256
        )

    return make_pipeline(
        StandardScaler(),
        PCA(
            n_components=64,
            svd_solver="randomized",
            random_state=42
        ),
        classifier
    )


def fit_scores(name, X, y, train, held):

    model = build(name)
    model.fit(X[train], y[train])

    scores = model.decision_function(X[held])

    if not np.isfinite(scores).all():
        raise RuntimeError("Invalid decision scores")

    return scores


def classification(y, prediction):

    return {
        "balanced_accuracy": float(
            balanced_accuracy_score(y, prediction)
        ),
        "macro_f1": float(
            f1_score(y, prediction, average="macro")
        ),
        "recall": float(
            recall_score(y, prediction)
        ),
        "precision": float(
            precision_score(
                y, prediction, zero_division=0
            )
        ),
        "review_fraction": float(prediction.mean())
    }


def ranking(y, scores):

    capacity = int(len(y) * 0.20)

    order = np.argsort(
        -scores, kind="stable"
    )[:capacity]

    return {
        "AP": float(
            average_precision_score(y, scores)
        ),
        "ROC_AUC": float(
            roc_auc_score(y, scores)
        ),
        "review20_recall": float(
            y[order].sum()/y.sum()
        ),
        "review20_precision": float(
            y[order].mean()
        )
    }


def choose_threshold(y, scores):

    thresholds = np.unique(np.r_[
        np.quantile(scores, np.linspace(0, 1, 201)),
        np.nextafter(scores.max(), np.inf)
    ])

    best = None

    for threshold in thresholds:

        m = classification(
            y, scores >= threshold
        )

        satisfaction = min(
            m[k] / TARGETS[k]
            for k in (
                "balanced_accuracy",
                "macro_f1",
                "recall",
                "precision"
            )
        )

        key = (
            min(satisfaction, 1.0),
            m["macro_f1"],
            m["balanced_accuracy"]
        )

        if best is None or key > best[0]:
            best = (
                key,
                float(threshold)
            )

    return best[1]


def verify_fold(y, g, train, held):

    if set(g[train]) & set(g[held]):
        raise RuntimeError("Session leakage")

    if set(y[train]) != {0, 1}:
        raise RuntimeError("Missing training class")

    if set(y[held]) != {0, 1}:
        raise RuntimeError("Missing evaluation class")


def main():

    X, y, g = load_train()

    results = {
        name: [] for name in NAMES
    }

    results["C03_nested_selection"] = []

    predictions = {
        name: np.full(len(y), -1)
        for name in results
    }

    outer = GroupKFold(n_splits=3)

    for k, (train, held) in enumerate(
        outer.split(X, y, g)
    ):

        verify_fold(y, g, train, held)

        print(
            f"\n===== OUTER FOLD {k+1} =====",
            flush=True
        )

        print(
            "Held-out sessions:",
            sorted(set(g[held]))
        )

        inner_results = {}
        outer_results = {}

        for name in NAMES:

            inner_scores = np.full(
                len(train), np.nan
            )

            inner = GroupKFold(n_splits=2)

            for it, ih in inner.split(
                X[train], y[train], g[train]
            ):

                t = train[it]
                h = train[ih]

                verify_fold(y, g, t, h)

                inner_scores[ih] = fit_scores(
                    name, X, y, t, h
                )

            assert np.isfinite(inner_scores).all()

            threshold = choose_threshold(
                y[train], inner_scores
            )

            inner_ap = average_precision_score(
                y[train], inner_scores
            )

            inner_results[name] = float(inner_ap)

            print(
                name,
                "inner AP:", round(inner_ap, 4),
                "locked threshold:",
                round(threshold, 4),
                flush=True
            )

            scores = fit_scores(
                name, X, y, train, held
            )

            pred = (scores >= threshold).astype(int)

            metrics = ranking(y[held], scores)
            metrics.update(
                classification(y[held], pred)
            )

            metrics["threshold"] = threshold
            metrics["fold"] = k+1
            metrics["held_sessions"] = sorted(
                set(g[held])
            )

            results[name].append(metrics)
            predictions[name][held] = pred

            outer_results[name] = (
                metrics, pred
            )

            print(
                name,
                json.dumps(metrics),
                flush=True
            )

        # Model selection is based on inner data,
        # never on the outer held-out sessions.
        selected = max(
            NAMES,
            key=lambda n: inner_results[n]
        )

        metrics, pred = outer_results[selected]

        results["C03_nested_selection"].append({
            **metrics,
            "selected": selected
        })

        predictions["C03_nested_selection"][held] = pred

        print(
            "Inner-selected model:", selected,
            flush=True
        )

    summary = {}

    for name, rows in results.items():

        assert np.all(predictions[name] >= 0)

        mean = {
            key: float(np.mean([
                r[key] for r in rows
            ]))
            for key in (
                "AP",
                "ROC_AUC",
                "review20_recall",
                "review20_precision",
                "balanced_accuracy",
                "macro_f1",
                "recall",
                "precision"
            )
        }

        summary[name] = {
            "mean_fold_metrics": mean,
            "pooled_classification": classification(
                y, predictions[name]
            ),
            "targets_met": {
                key: mean[key] >= target
                for key, target in TARGETS.items()
            },
            "folds": rows
        }

    report = {
        "dataset": "CMOSE",
        "features": "provided_I3D_embeddings",
        "scope": "official training records only",
        "evaluation": "nested session-grouped CV",
        "global_participant_ids_available": False,
        "official_validation_used": False,
        "official_test_used": False,
        "minority_prevalence": float(y.mean()),
        "targets": TARGETS,
        "results": summary
    }

    out = Path("experiments/results") / (
        "cmose_grouped_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + ".json"
    )

    out.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("\n===== FINAL SUMMARY =====")

    for name, row in summary.items():
        print(name)
        print(json.dumps({
            "metrics": row["mean_fold_metrics"],
            "targets_met": row["targets_met"]
        }, indent=2))

    print("Saved:", out)

if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
