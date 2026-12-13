from pathlib import Path
from datetime import datetime
import json
import hashlib
import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel
from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from threadpoolctl import threadpool_limits

from experiments.geometry_experiments import rows_for
from experiments.dino_experiments import load_dino
from experiments.feature_review_experiments_fixed import features

torch.set_num_threads(4)

ROOT = Path(r"D:\EngageGuardData")
SUPPORT = ROOT / "supporting" / "chate_patil"
CACHE = ROOT / "cache" / "dinov2_small_v1"
SPLITS = ROOT / "processed" / "daisee"

REVISION = "ed25f3a31f01632728cabb09d1542f84ab7b0056"
MODEL = "facebook/dinov2-small"

manifest = json.loads(
    (SUPPORT / "auxiliary_manifest.json").read_text(
        encoding="utf-8"
    )
)

records = manifest["records"]

print("===== AUXILIARY EXTRACTION =====", flush=True)

processor = AutoImageProcessor.from_pretrained(
    MODEL,
    revision=REVISION,
    local_files_only=True,
    use_fast=False
)

model = AutoModel.from_pretrained(
    MODEL,
    revision=REVISION,
    local_files_only=True,
    use_safetensors=True
).eval()

aux_x = []
aux_y = []

with torch.inference_mode():
    for start in range(0, len(records), 4):
        images = []

        for r in records[start:start+4]:
            p = Path(r["path"])

            if "22-Above Years" not in p.parts:
                raise ValueError("Unexpected age category")

            with Image.open(p) as img:
                rgb = img.convert("RGB")

                digest = hashlib.sha256(
                    rgb.tobytes()
                ).hexdigest()

                if digest != r["sha256"]:
                    raise ValueError("Image hash mismatch")

                images.append(rgb)

            aux_y.append(r["label"])

        inputs = processor(
            images=images,
            do_resize=True,
            size={"height": 224, "width": 224},
            do_center_crop=False,
            return_tensors="pt"
        )

        z = model(**inputs).last_hidden_state[:, 0, :]
        aux_x.append(z.cpu().numpy())

        print(
            f"Extracted {min(start+4,len(records))}"
            f"/{len(records)}",
            flush=True
        )

aux_x = np.concatenate(aux_x).astype(
    np.float16
).astype(np.float32)

aux_y = np.asarray(aux_y)

assert aux_x.shape == (112, 384)
assert np.isfinite(aux_x).all()
assert np.bincount(aux_y).tolist() == [56, 56]

np.savez_compressed(
    SUPPORT / "auxiliary_dino_features.npz",
    features=aux_x,
    labels=aux_y,
    hashes=np.array([r["sha256"] for r in records])
)

del model, processor

print("\n===== LOAD EXISTING DAiSEE CACHE =====")

def load(split):
    rows = rows_for(SPLITS, split)

    ds = load_dino(
        rows, CACHE / split, split
    )

    x = np.asarray(
        features(ds)["mean"],
        dtype=np.float32
    )

    y = np.array([r["label"] for r in rows])
    g = np.array([r["subject"] for r in rows])
    ids = np.array([r["id"] for r in rows])

    assert x.shape == (len(rows), 384)
    assert np.isfinite(x).all()

    return x, y, g, ids

X, y, groups, ids = load("train")

fold_path = Path(
    "experiments/results/"
    "dino_compare_20261208_170848_661321/"
    "fold_assignments.npz"
)

with np.load(fold_path, allow_pickle=False) as f:
    lookup = {
        k: i for i, k in enumerate(f["clip_ids"])
    }

    assert set(ids) == set(lookup)
    assert len(lookup) == len(ids)

    idx = [lookup[k] for k in ids]
    folds = f["fold"][idx]

    assert np.array_equal(y, f["labels"][idx])
    assert np.array_equal(groups, f["subjects"][idx])

assert set(folds) == {0, 1, 2}

def fit_predict(train_x, train_y, eval_x, weight):
    scaler = StandardScaler()
    t = scaler.fit_transform(train_x)

    pca = PCA(
        n_components=64,
        svd_solver="randomized",
        random_state=42
    )

    t = pca.fit_transform(t)
    e = pca.transform(scaler.transform(eval_x))

    weights = np.ones(len(train_y))

    if weight > 0:
        a = pca.transform(
            scaler.transform(aux_x)
        )

        auxiliary_weight = (
            weight * len(train_y) / len(aux_y)
        )

        t = np.concatenate([t, a])

        train_y = np.concatenate([
            train_y, aux_y
        ])

        weights = np.concatenate([
            weights,
            np.full(len(aux_y), auxiliary_weight)
        ])

    clf = LogisticRegression(
        C=0.01,
        solver="lbfgs",
        max_iter=1000
    )

    clf.fit(t, train_y, sample_weight=weights)

    return clf.predict_proba(e)[:, 0]

def metrics(labels, risk):
    actual = labels == 0
    capacity = int(len(labels) * 0.20)

    order = np.argsort(
        -risk, kind="stable"
    )[:capacity]

    return {
        "AP": float(average_precision_score(actual, risk)),
        "ROC_AUC": float(roc_auc_score(actual, risk)),
        "review20_recall": float(
            actual[order].sum() / actual.sum()
        ),
        "review20_precision": float(
            actual[order].mean()
        )
    }

configs = {
    "S01_daisee_only": 0.0,
    "S02_aux_weight_01": 0.01,
    "S03_aux_weight_05": 0.05
}

results = {}

print("\n===== SUBJECT-GROUPED EXPERIMENTS =====")

with threadpool_limits(limits=4):
    for name, weight in configs.items():
        oof = np.full(len(y), np.nan)
        fold_results = []

        for k in range(3):
            t = folds != k
            h = folds == k

            assert not (
                set(groups[t]) & set(groups[h])
            )

            assert set(y[t]) == {0, 1}
            assert set(y[h]) == {0, 1}

            pred = fit_predict(
                X[t], y[t], X[h], weight
            )

            oof[h] = pred

            m = metrics(y[h], pred)
            fold_results.append(m)

            print(name, "Fold", k, m, flush=True)

        assert np.isfinite(oof).all()

        results[name] = {
            "weight": weight,
            "folds": fold_results,
            "mean_fold_AP": float(np.mean([
                m["AP"] for m in fold_results
            ])),
            "pooled_OOF": metrics(y, oof)
        }

    baseline = results["S01_daisee_only"]

    eligible = ["S01_daisee_only"]

    for name in ["S02_aux_weight_01",
                 "S03_aux_weight_05"]:

        r = results[name]

        wins = sum(
            a["AP"] > b["AP"]
            for a, b in zip(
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

    print("\nSelected using training folds:", selected)

    VX, vy, vg, vids = load("validation")

    assert not (set(groups) & set(vg))

    print("\n===== EXPLORATORY VALIDATION =====")

    for name in dict.fromkeys([
        "S01_daisee_only", selected
    ]):
        p = fit_predict(
            X, y, VX, configs[name]
        )

        results[name]["validation"] = metrics(vy, p)

report = {
    "auxiliary_images": len(records),
    "participant_ids_available": False,
    "selection": selected,
    "validation_previously_inspected": True,
    "test_accessed": False,
    "results": results
}

out = Path("experiments/results") / (
    "auxiliary_spatial_" +
    datetime.now().strftime("%Y%m%d_%H%M%S") +
    ".json"
)

out.parent.mkdir(parents=True, exist_ok=True)

out.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("\n===== FINAL RESULTS =====")
print(json.dumps(report, indent=2))
print("\nSaved:", out)
print("Historical test not accessed.")
