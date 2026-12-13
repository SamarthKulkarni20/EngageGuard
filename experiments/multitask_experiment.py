import csv
import json
from pathlib import Path
from datetime import datetime

import numpy as np
import torch
from torch import nn

from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import (
    average_precision_score,
    roc_auc_score,
    balanced_accuracy_score,
    f1_score,
    recall_score,
    precision_score
)
from threadpoolctl import threadpool_limits

from experiments.geometry_experiments import (
    rows_for, load_geometry
)
from experiments.dino_experiments import load_dino
from experiments.feature_review_experiments_fixed import features
from experiments.fusion_nested_selection import build

torch.set_num_threads(4)

ROOT = Path(r"D:\EngageGuardData")
SPLITS = ROOT / "processed" / "daisee"
DINO = ROOT / "cache" / "dinov2_small_v1"
GEO = ROOT / "cache" / "geometry_v1"
LABEL_DIR = ROOT / "daisee" / "DAiSEE" / "Labels"

SEEDS = [42, 123]
EPOCHS = 15
BATCH = 128
AUX_WEIGHT = 0.5

TARGETS = {
    "balanced_accuracy": 0.70,
    "macro_f1": 0.70,
    "recall": 0.65,
    "precision": 0.40,
    "ROC_AUC": 0.80,
    "review20_recall": 0.60
}

TASKS = [
    "Engagement", "Boredom",
    "Confusion", "Frustration"
]

NAMES = [
    "M01_logistic",
    "M02_single_task",
    "M03_multi_task"
]


def read_annotations(split):

    filename = {
        "train": "TrainLabels.csv",
        "validation": "ValidationLabels.csv"
    }[split]

    labels = {}

    with (LABEL_DIR / filename).open(
        encoding="utf-8-sig", newline=""
    ) as f:

        for raw in csv.DictReader(f):

            r = {
                k.strip(): v.strip()
                for k, v in raw.items()
            }

            key = Path(r["ClipID"]).stem

            values = [int(r[k]) for k in TASKS]

            if any(v not in range(4) for v in values):
                raise ValueError("Invalid ordinal label")

            if key in labels:
                raise ValueError(
                    f"Duplicate annotation: {key}"
                )

            labels[key] = values

    return labels


def load(split):

    if split not in ["train", "validation"]:
        raise ValueError("Test access prohibited")

    rows = rows_for(SPLITS, split)
    ds = load_dino(rows, DINO / split, split)

    spatial = features(ds)["mean"]
    del ds

    geo, _ = load_geometry(
        rows, GEO / split, split
    )

    X = np.concatenate(
        [spatial, geo], axis=1
    ).astype(np.float32)

    ids = np.array([r["id"] for r in rows])
    groups = np.array([r["subject"] for r in rows])

    annotations = read_annotations(split)

    with (SPLITS / split / "manifest.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        original = {
            Path(r["clip_id"]).stem:
            int(r["engagement"])
            for r in csv.DictReader(f)
        }

    labels = []

    for r in rows:

        key = Path(r["id"]).stem

        if key not in annotations:
            raise ValueError(f"Missing label: {key}")

        values = annotations[key]

        if values[0] != original[key]:
            raise ValueError(
                f"Ordinal engagement mismatch: {key}"
            )

        if int(values[0] >= 2) != r["label"]:
            raise ValueError(
                f"Binary label mismatch: {key}"
            )

        labels.append(values)

    labels = np.array(labels, dtype=np.int64)

    # Positive class represents low engagement.
    y = (labels[:, 0] < 2).astype(np.int64)

    assert X.shape == (len(rows), 408)
    assert not np.isinf(X).any()
    assert np.isfinite(X[:, :384]).all()

    print(f"\n===== {split.upper()} AUDIT =====")
    print("Feature matrix:", X.shape)
    print("Matched annotations:", len(labels))
    print("Subjects:", len(set(groups)))
    print("Minority clips:", int(y.sum()))

    for i, task in enumerate(TASKS):
        print(
            task,
            np.bincount(
                labels[:, i], minlength=4
            ).tolist()
        )

    return X, y, labels, groups, ids


class MultiTaskModel(nn.Module):

    def __init__(self):
        super().__init__()

        self.encoder = nn.Sequential(
            nn.Linear(408, 128),
            nn.LayerNorm(128),
            nn.GELU(),
            nn.Dropout(0.30),

            nn.Linear(128, 64),
            nn.LayerNorm(64),
            nn.GELU(),
            nn.Dropout(0.20)
        )

        self.primary = nn.Linear(64, 1)
        self.auxiliary = nn.Linear(64, 9)

    def forward(self, x):

        z = self.encoder(x)

        primary = self.primary(z).squeeze(-1)
        auxiliary = self.auxiliary(z).reshape(-1,3,3)

        return primary, auxiliary


def neural_scores(
    X, y, labels, VX, multitask
):

    imputer = SimpleImputer(
        strategy="median",
        keep_empty_features=True
    )

    scaler = StandardScaler()

    TX = scaler.fit_transform(
        imputer.fit_transform(X)
    )

    EX = scaler.transform(
        imputer.transform(VX)
    )

    tx = torch.tensor(TX, dtype=torch.float32)
    ex = torch.tensor(EX, dtype=torch.float32)
    ty = torch.tensor(y, dtype=torch.float32)

    # Three cumulative binary targets per
    # auxiliary ordinal annotation.
    aux_targets = (
        labels[:, 1:, None] >
        np.arange(3)[None, None, :]
    ).astype(np.float32)

    ta = torch.from_numpy(aux_targets)

    # Moderate class weighting, identical
    # for single-task and multi-task models.
    positive_weight = float(
        np.sqrt((y == 0).sum() / (y == 1).sum())
    )

    primary_loss = nn.BCEWithLogitsLoss(
        pos_weight=torch.tensor(positive_weight)
    )

    auxiliary_loss = nn.BCEWithLogitsLoss()

    predictions = []

    for seed in SEEDS:

        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)

        model = MultiTaskModel()

        optimizer = torch.optim.AdamW(
            model.parameters(),
            lr=0.001,
            weight_decay=0.001
        )

        for epoch in range(EPOCHS):

            model.train()
            losses = []

            order = rng.permutation(len(tx))

            for start in range(0, len(tx), BATCH):

                idx = order[start:start+BATCH]

                primary, auxiliary = model(tx[idx])

                loss = primary_loss(
                    primary, ty[idx]
                )

                if multitask:
                    loss = loss + AUX_WEIGHT * (
                        auxiliary_loss(
                            auxiliary, ta[idx]
                        )
                    )

                optimizer.zero_grad()
                loss.backward()

                nn.utils.clip_grad_norm_(
                    model.parameters(), 1.0
                )

                optimizer.step()

                losses.append(loss.item())

            if epoch == 0 or (epoch+1) % 5 == 0:

                print(
                    f"Seed {seed} | "
                    f"Epoch {epoch+1}/{EPOCHS} | "
                    f"Loss {np.mean(losses):.5f}",
                    flush=True
                )

        model.eval()

        with torch.inference_mode():

            logits, _ = model(ex)

            p = torch.sigmoid(
                logits
            ).cpu().numpy()

        predictions.append(p)

    return np.mean(predictions, axis=0)


def fit_scores(name, X, y, labels, VX):

    if name == "M01_logistic":

        model = build("lr_C0.01", 4)

        # Original classifier convention:
        # 0 = low engagement, 1 = engaged.
        model.fit(X, 1-y)

        scores = model.predict_proba(VX)[:, 0]

    else:

        scores = neural_scores(
            X, y, labels, VX,
            multitask=(name == "M03_multi_task")
        )

    if not np.isfinite(scores).all():
        raise RuntimeError("Invalid scores")

    return scores


def ranking(y, p):

    capacity = int(len(y)*0.20)

    order = np.argsort(
        -p, kind="stable"
    )[:capacity]

    return {
        "AP": float(
            average_precision_score(y, p)
        ),
        "ROC_AUC": float(
            roc_auc_score(y, p)
        ),
        "review20_recall": float(
            y[order].sum()/y.sum()
        ),
        "review20_precision": float(
            y[order].mean()
        )
    }


def classification(y, p, threshold):

    pred = (p >= threshold).astype(int)

    return {
        "threshold": float(threshold),
        "balanced_accuracy": float(
            balanced_accuracy_score(y, pred)
        ),
        "macro_f1": float(
            f1_score(y, pred, average="macro")
        ),
        "recall": float(
            recall_score(y, pred)
        ),
        "precision": float(
            precision_score(
                y, pred, zero_division=0
            )
        ),
        "review_fraction": float(pred.mean())
    }


def choose_threshold(y, p):

    # Choose exclusively from training OOF scores.
    thresholds = np.unique(np.r_[
        np.quantile(p, np.linspace(0,1,301)),
        np.nextafter(
            float(p.max()), np.inf
        )
    ])

    candidates = [
        classification(y,p,t)
        for t in thresholds
    ]

    def objective(r):

        satisfaction = min(
            r[k]/TARGETS[k]
            for k in [
                "balanced_accuracy",
                "macro_f1",
                "recall",
                "precision"
            ]
        )

        return (
            min(satisfaction,1.0),
            r["macro_f1"],
            r["balanced_accuracy"]
        )

    return max(candidates, key=objective)


def beats(results, candidate, reference):

    a = results[candidate]
    b = results[reference]

    wins = sum(
        x["AP"] > z["AP"]
        for x,z in zip(a["folds"],b["folds"])
    )

    return (
        wins >= 2 and
        a["mean_fold_AP"] > b["mean_fold_AP"]
    ), wins


def main():

    X,y,labels,g,ids = load("train")

    assert len(X) == 5358
    assert int(y.sum()) == 247

    fold_file = Path(
        "experiments/results/"
        "dino_compare_20261208_170848_661321/"
        "fold_assignments.npz"
    )

    with np.load(fold_file, allow_pickle=False) as f:

        lookup = {
            key:i
            for i,key in enumerate(f["clip_ids"])
        }

        assert len(lookup) == len(ids)
        assert set(lookup) == set(ids)

        ix = [lookup[k] for k in ids]

        folds = f["fold"][ix]

        assert np.array_equal(
            1-y, f["labels"][ix]
        )

        assert np.array_equal(
            g, f["subjects"][ix]
        )

    assert set(folds) == {0,1,2}

    oof = {
        name:np.full(len(y),np.nan)
        for name in NAMES
    }

    results = {
        name:{"folds":[]}
        for name in NAMES
    }

    for k in range(3):

        t = folds != k
        h = folds == k

        assert not (set(g[t]) & set(g[h]))
        assert set(y[t]) == {0,1}
        assert set(y[h]) == {0,1}

        print(
            f"\n===== SUBJECT FOLD {k+1} =====",
            flush=True
        )

        for name in NAMES:

            print("\nMODEL:",name,flush=True)

            score = fit_scores(
                name,
                X[t],y[t],labels[t],X[h]
            )

            oof[name][h] = score

            m = ranking(y[h],score)

            results[name]["folds"].append(m)

            print(json.dumps(m),flush=True)

    for name in NAMES:

        assert np.isfinite(oof[name]).all()

        r = results[name]

        r["mean_fold_AP"] = float(np.mean([
            m["AP"] for m in r["folds"]
        ]))

        r["pooled_OOF"] = ranking(
            y,oof[name]
        )

        r["OOF_threshold"] = choose_threshold(
            y,oof[name]
        )

    eligible = ["M01_logistic"]

    single_ok,single_wins = beats(
        results,
        "M02_single_task",
        "M01_logistic"
    )

    multi_ok,multi_wins = beats(
        results,
        "M03_multi_task",
        "M01_logistic"
    )

    aux_ok,aux_wins = beats(
        results,
        "M03_multi_task",
        "M02_single_task"
    )

    results["M02_single_task"][
        "wins_vs_logistic"
    ] = single_wins

    results["M03_multi_task"][
        "wins_vs_logistic"
    ] = multi_wins

    results["M03_multi_task"][
        "wins_vs_single_task"
    ] = aux_wins

    if single_ok:
        eligible.append("M02_single_task")

    if multi_ok and aux_ok:
        eligible.append("M03_multi_task")

    selected = max(
        eligible,
        key=lambda n:results[n]["mean_fold_AP"]
    )

    print("\nSELECTED:",selected,flush=True)

    # Fix candidate and thresholds before
    # accessing exploratory validation.
    out = Path("experiments/results") / (
        "multitask_" +
        datetime.now().strftime("%Y%m%d_%H%M%S")
    )

    out.mkdir(parents=True)

    protocol = {
        "selected":selected,
        "seeds":SEEDS,
        "epochs":EPOCHS,
        "auxiliary_weight":AUX_WEIGHT,
        "targets":TARGETS,
        "validation_previously_inspected":True,
        "test_accessed":False,
        "results":results
    }

    (out/"training_selection.json").write_text(
        json.dumps(protocol,indent=2),
        encoding="utf-8"
    )

    np.savez_compressed(
        out/"oof_predictions.npz",
        clip_ids=ids,
        subjects=g,
        labels=y,
        folds=folds,
        **oof
    )

    print("\n===== EXPLORATORY VALIDATION =====")

    VX,vy,vl,vg,vids = load("validation")

    assert len(VX) == 1429
    assert int(vy.sum()) == 166
    assert not (set(g) & set(vg))

    validation_predictions = {}

    for name in dict.fromkeys([
        "M01_logistic",selected
    ]):

        p = fit_scores(
            name,X,y,labels,VX
        )

        threshold = results[name][
            "OOF_threshold"
        ]["threshold"]

        m = ranking(vy,p)

        m.update(
            classification(vy,p,threshold)
        )

        results[name]["validation"] = m

        results[name]["targets_met"] = {
            k:m[k] >= v
            for k,v in TARGETS.items()
        }

        validation_predictions[name] = p

    np.savez_compressed(
        out/"validation_predictions.npz",
        clip_ids=vids,
        labels=vy,
        subjects=vg,
        **validation_predictions
    )

    (out/"results.json").write_text(
        json.dumps(protocol,indent=2),
        encoding="utf-8"
    )

    print("\n===== FINAL RESULTS =====")
    print(json.dumps(protocol,indent=2))
    print("Saved:",out)
    print("Historical test not accessed.")


if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
