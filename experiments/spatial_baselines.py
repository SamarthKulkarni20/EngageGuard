import json
import time
from pathlib import Path
from datetime import datetime, timezone

import numpy as np
import torch

from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    average_precision_score,
    confusion_matrix,
)
from threadpoolctl import threadpool_limits


SEED = 42

CACHE = Path(
    r"D:\EngageGuardData\cache\engageguard_mobilenet_v2"
)

OUTPUT = Path("experiments/results")
OUTPUT.mkdir(parents=True, exist_ok=True)

torch.set_num_threads(4)
np.random.seed(SEED)
torch.manual_seed(SEED)


def load_split(split):
    path = CACHE / f"{split}_seq12_features.pt"

    data = torch.load(
        path,
        map_location="cpu",
        weights_only=True
    )

    features = data["features"]
    labels = data["labels"].numpy()
    clip_ids = list(data["clip_ids"])

    assert features.ndim == 3
    assert tuple(features.shape[1:]) == (12, 1280)
    assert len(features) == len(labels) == len(clip_ids)
    assert set(np.unique(labels)) == {0, 1}
    assert len(set(clip_ids)) == len(clip_ids)

    pooled = []

    for chunk in features.split(256):
        assert torch.isfinite(chunk).all()
        pooled.append(
            chunk.float().mean(dim=1)
        )

    X = torch.cat(pooled).numpy()

    print(f"\n{split.upper()}")
    print("Original shape:", tuple(features.shape))
    print("Pooled shape:", X.shape)
    print("Classes:", data["class_names"])
    print("At-Risk:", int((labels == 0).sum()))
    print("Engaged:", int((labels == 1).sum()))

    return X, labels, clip_ids, data["class_names"]


def calculate_metrics(y, pred, risk_probability):
    return {
        "accuracy": float(accuracy_score(y, pred)),
        "balanced_accuracy": float(
            balanced_accuracy_score(y, pred)
        ),
        "macro_f1": float(
            f1_score(y, pred, average="macro")
        ),
        "at_risk_precision": float(
            precision_score(
                y, pred, pos_label=0, zero_division=0
            )
        ),
        "at_risk_recall": float(
            recall_score(
                y, pred, pos_label=0, zero_division=0
            )
        ),
        "at_risk_f1": float(
            f1_score(
                y, pred, pos_label=0, zero_division=0
            )
        ),
        "at_risk_average_precision": float(
            average_precision_score(
                (y == 0).astype(int),
                risk_probability
            )
        ),
        "confusion_matrix": confusion_matrix(
            y, pred, labels=[0, 1]
        ).tolist(),
    }


def evaluate_threshold(y, probabilities, threshold):
    pred = np.where(probabilities >= threshold, 0, 1)

    metrics = calculate_metrics(
        y, pred, probabilities
    )

    metrics["at_risk_threshold"] = float(threshold)

    return metrics


def select_threshold(y, probabilities):
    candidates = []

    for threshold in np.linspace(0.01, 0.99, 99):
        candidates.append(
            evaluate_threshold(
                y, probabilities, threshold
            )
        )

    best = max(
        candidates,
        key=lambda m: (
            m["macro_f1"],
            m["balanced_accuracy"],
            -abs(m["at_risk_threshold"] - 0.5)
        )
    )

    return best


def print_results(name, metrics):
    print(f"\n===== {name} =====")

    for key, value in metrics.items():
        if isinstance(value, float):
            if key == "at_risk_threshold":
                print(f"{key}: {value:.2f}")
            else:
                print(f"{key}: {value:.4f}")
        else:
            print(f"{key}: {value}")


def main():
    X_train, y_train, train_ids, train_classes = (
        load_split("train")
    )

    X_val, y_val, val_ids, val_classes = (
        load_split("validation")
    )

    assert train_classes == val_classes

    overlap = set(train_ids) & set(val_ids)

    print("\n===== DATA INTEGRITY =====")
    print("Overlapping clip IDs:", len(overlap))

    assert not overlap, "Train-validation clip leakage"

    results = {
        "seed": SEED,
        "train_clips": len(y_train),
        "validation_clips": len(y_val),
        "sequence_length": 12,
        "feature_dim": 1280,
        "threshold_positive_class": "At-Risk",
        "selection_metric": "validation_macro_f1",
        "test_used": False,
        "experiments": {},
    }

    # B00: Majority classifier
    majority_pred = np.ones_like(y_val)
    majority_prob = np.zeros(len(y_val))

    majority_metrics = calculate_metrics(
        y_val, majority_pred, majority_prob
    )

    results["experiments"]["B00_majority"] = {
        "validation": majority_metrics
    }

    print_results("B00 MAJORITY", majority_metrics)

    configurations = {
        "B01_logistic": None,
        "B02_weighted_logistic": "balanced",
    }

    for name, class_weight in configurations.items():
        print(f"\nTraining {name}...", flush=True)

        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(
                C=1.0,
                solver="liblinear",
                class_weight=class_weight,
                max_iter=1000,
                random_state=SEED
            )
        )

        start = time.perf_counter()

        with threadpool_limits(limits=4):
            model.fit(X_train, y_train)
            risk_prob = model.predict_proba(X_val)[:, 0]

        elapsed = time.perf_counter() - start

        default_metrics = evaluate_threshold(
            y_val, risk_prob, 0.5
        )

        selected_metrics = select_threshold(
            y_val, risk_prob
        )

        iterations = int(
            model.named_steps["logisticregression"]
            .n_iter_[0]
        )

        results["experiments"][name] = {
            "class_weight": class_weight,
            "fit_and_inference_seconds": elapsed,
            "solver_iterations": iterations,
            "default_threshold": default_metrics,
            "selected_threshold": selected_metrics,
        }

        print_results(
            name + " DEFAULT THRESHOLD",
            default_metrics
        )

        print_results(
            name + " SELECTED THRESHOLD",
            selected_metrics
        )

        print("Solver iterations:", iterations)
        print(f"Runtime: {elapsed:.2f} seconds")

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    output_file = OUTPUT / (
        f"spatial_baselines_{timestamp}.json"
    )

    with output_file.open("w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("\n===== COMPLETED =====")
    print("Results saved:", output_file)
    print("Test split was not accessed.")


if __name__ == "__main__":
    main()
