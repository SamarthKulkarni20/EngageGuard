import json
from pathlib import Path
from datetime import datetime
import numpy as np
import torch
from torch import nn

from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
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

EPOCHS = 8
BATCH = 128
SEED = 42

def load(split):
    rows = rows_for(SPLITS, split)
    ds = load_dino(rows, DINO / split, split)

    seq = ds[0][:, :8].numpy().astype(np.float32)
    lengths = ds[3].numpy()

    mean = features(ds)["mean"]
    geo, _ = load_geometry(rows, GEO / split, split)

    x = np.concatenate([mean, geo], axis=1)
    y = np.array([r["label"] for r in rows])
    g = np.array([r["subject"] for r in rows])
    ids = np.array([r["id"] for r in rows])

    assert x.shape == (len(rows), 408)
    assert seq.shape == (len(rows), 8, 384)
    assert np.isfinite(seq).all()
    assert np.all((lengths >= 1) & (lengths <= 8))

    mask = np.arange(8)[None, :] < lengths[:, None]

    return x, seq, mask, y, g, ids


class TemporalAE(nn.Module):

    def __init__(self):
        super().__init__()

        self.encoder = nn.Sequential(
            nn.Conv1d(32, 32, 3, padding=1),
            nn.GELU(),
            nn.Conv1d(32, 8, 3, padding=1)
        )

        self.decoder = nn.Sequential(
            nn.Conv1d(8, 32, 3, padding=1),
            nn.GELU(),
            nn.Conv1d(32, 32, 3, padding=1)
        )

    def forward(self, x):
        return self.decoder(self.encoder(x))


def fit_ae(train_seq, train_mask, train_y,
           eval_seq, eval_mask):

    torch.manual_seed(SEED)
    rng = np.random.default_rng(SEED)

    normal = train_y == 1

    # Fit preprocessing on majority-class
    # training observations only.
    frames = train_seq[normal][train_mask[normal]]

    scaler = StandardScaler()
    frames = scaler.fit_transform(frames)

    pca = PCA(
        n_components=32,
        svd_solver="randomized",
        random_state=SEED
    )
    pca.fit(frames)
    del frames

    def transform(seq, mask):
        shape = seq.shape

        z = pca.transform(
            scaler.transform(
                seq.reshape(-1, shape[-1])
            )
        )

        z = z.reshape(-1, 8, 32)
        z *= mask[:, :, None]

        return torch.from_numpy(
            z.transpose(0, 2, 1).copy()
        ).float()

    train_z = transform(train_seq, train_mask)
    eval_z = transform(eval_seq, eval_mask)

    tr = train_z[normal]
    tm = torch.tensor(
        train_mask[normal, None, :]
    ).float()

    model = TemporalAE()

    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=0.001,
        weight_decay=0.0001
    )

    for epoch in range(EPOCHS):
        model.train()
        losses = []

        order = rng.permutation(len(tr))

        for start in range(0, len(tr), BATCH):
            idx = order[start:start+BATCH]

            xb = tr[idx]
            mb = tm[idx]

            prediction = model(xb)

            loss = (
                (prediction-xb).square()*mb
            ).sum() / (mb.sum()*32)

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

            losses.append(loss.item())

        print(
            f"AE epoch {epoch+1}/{EPOCHS}: "
            f"{np.mean(losses):.6f}",
            flush=True
        )

    def reconstruction_scores(z, mask):
        model.eval()
        m = torch.tensor(mask[:, None, :]).float()
        scores = []

        with torch.inference_mode():
            for start in range(0, len(z), BATCH):
                xb = z[start:start+BATCH]
                mb = m[start:start+BATCH]

                error = (
                    (model(xb)-xb).square()*mb
                ).sum((1,2))

                error /= mb.sum((1,2))*32

                scores.append(error.numpy())

        return np.concatenate(scores)

    return (
        reconstruction_scores(train_z, train_mask),
        reconstruction_scores(eval_z, eval_mask)
    )


def percentile_score(reference, values):
    reference = np.sort(reference)

    return np.searchsorted(
        reference, values, side="right"
    ) / len(reference)


def fit_scores(x, seq, mask, y,
               vx, vseq, vmask):

    classifier = build("lr_C0.01", 4)
    classifier.fit(x, y)

    supervised_train = classifier.predict_proba(x)[:,0]
    supervised_eval = classifier.predict_proba(vx)[:,0]

    anomaly_train, anomaly_eval = fit_ae(
        seq, mask, y, vseq, vmask
    )

    supervised_rank = percentile_score(
        supervised_train, supervised_eval
    )

    anomaly_rank = percentile_score(
        anomaly_train[y == 1], anomaly_eval
    )

    hybrid = 0.5*supervised_rank + 0.5*anomaly_rank

    result = {
        "A01_supervised": supervised_eval,
        "A02_temporal_ae": anomaly_rank,
        "A03_hybrid": hybrid
    }

    for score in result.values():
        assert np.isfinite(score).all()

    return result


def rank_metrics(y, scores):
    actual = y == 0
    capacity = int(len(y)*0.20)

    order = np.argsort(
        -scores, kind="stable"
    )[:capacity]

    return {
        "AP": float(
            average_precision_score(actual, scores)
        ),
        "ROC_AUC": float(
            roc_auc_score(actual, scores)
        ),
        "review20_recall": float(
            actual[order].sum()/actual.sum()
        ),
        "review20_precision": float(
            actual[order].mean()
        )
    }


def threshold_metrics(y, scores, threshold):
    actual = y == 0
    predicted = scores >= threshold

    return {
        "threshold": float(threshold),
        "balanced_accuracy": float(
            balanced_accuracy_score(actual, predicted)
        ),
        "macro_f1": float(
            f1_score(
                actual, predicted,
                average="macro"
            )
        ),
        "recall": float(
            recall_score(actual, predicted)
        ),
        "precision": float(
            precision_score(
                actual, predicted,
                zero_division=0
            )
        ),
        "review_fraction": float(predicted.mean())
    }


def choose_threshold(y, scores):
    thresholds = np.r_[
        np.quantile(scores, np.linspace(0,1,201)),
        np.nextafter(scores.max(), np.inf)
    ]

    candidates = [
        threshold_metrics(y, scores, t)
        for t in np.unique(thresholds)
    ]

    return max(
        candidates,
        key=lambda r: (
            r["macro_f1"],
            r["balanced_accuracy"]
        )
    )


def main():

    print("===== LOAD DAiSEE TRAIN =====")

    x, seq, mask, y, g, ids = load("train")

    fold_file = Path(
        "experiments/results/"
        "dino_compare_20261208_170848_661321/"
        "fold_assignments.npz"
    )

    with np.load(fold_file, allow_pickle=False) as f:
        lookup = {
            k:i for i,k in enumerate(f["clip_ids"])
        }

        assert set(ids) == set(lookup)
        assert len(ids) == len(lookup)

        idx = [lookup[k] for k in ids]

        folds = f["fold"][idx]

        assert np.array_equal(y, f["labels"][idx])
        assert np.array_equal(g, f["subjects"][idx])

    assert set(folds) == {0,1,2}

    names = [
        "A01_supervised",
        "A02_temporal_ae",
        "A03_hybrid"
    ]

    oof = {
        k:np.full(len(y), np.nan)
        for k in names
    }

    results = {
        k:{"folds":[]} for k in names
    }

    for k in range(3):
        t = folds != k
        h = folds == k

        assert not (set(g[t]) & set(g[h]))
        assert set(y[t]) == {0,1}
        assert set(y[h]) == {0,1}

        print(f"\n===== FOLD {k} =====", flush=True)

        predictions = fit_scores(
            x[t], seq[t], mask[t], y[t],
            x[h], seq[h], mask[h]
        )

        for name, score in predictions.items():
            oof[name][h] = score

            m = rank_metrics(y[h], score)
            results[name]["folds"].append(m)

            print(name, json.dumps(m), flush=True)

    for name in names:
        assert np.isfinite(oof[name]).all()

        r = results[name]

        r["mean_fold_AP"] = float(np.mean([
            m["AP"] for m in r["folds"]
        ]))

        r["pooled_OOF"] = rank_metrics(
            y, oof[name]
        )

        r["OOF_threshold"] = choose_threshold(
            y, oof[name]
        )

    baseline = results["A01_supervised"]
    eligible = ["A01_supervised"]

    for name in names[1:]:
        r = results[name]

        wins = sum(
            a["AP"] > b["AP"]
            for a,b in zip(
                r["folds"], baseline["folds"]
            )
        )

        r["improved_folds"] = wins

        if (
            wins >= 2
            and r["mean_fold_AP"] >
                baseline["mean_fold_AP"]
        ):
            eligible.append(name)

    selected = max(
        eligible,
        key=lambda n: results[n]["mean_fold_AP"]
    )

    print("\nSELECTED:", selected, flush=True)

    print("\n===== EXPLORATORY VALIDATION =====")

    vx, vs, vm, vy, vg, _ = load("validation")

    assert not (set(g) & set(vg))

    predictions = fit_scores(
        x, seq, mask, y, vx, vs, vm
    )

    for name in dict.fromkeys([
        "A01_supervised", selected
    ]):
        score = predictions[name]

        results[name]["validation"] = rank_metrics(
            vy, score
        )

        threshold = results[name][
            "OOF_threshold"
        ]["threshold"]

        results[name]["validation_locked"] = (
            threshold_metrics(vy, score, threshold)
        )

    report = {
        "selected": selected,
        "epochs": EPOCHS,
        "hybrid_weights": [0.5,0.5],
        "validation_previously_inspected": True,
        "test_accessed": False,
        "results": results
    }

    out = Path("experiments/results") / (
        "anomaly_hybrid_" +
        datetime.now().strftime("%Y%m%d_%H%M%S")
        + ".json"
    )

    out.write_text(
        json.dumps(report,indent=2),
        encoding="utf-8"
    )

    print(json.dumps(report,indent=2))
    print("Saved:",out)

if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
