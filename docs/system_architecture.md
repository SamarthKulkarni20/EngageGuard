# System architecture (planned)

EngageGuard is an academic prototype. This document describes the **intended** design. Stage 1 only created the folders and stub modules; none of the pipeline stages below have been executed yet.

## Goal

Classify **engagement intensity** from DAiSEE video frames with a pretrained MobileNetV2 backbone, then (later) compare a student's session statistics to that student's own baseline. The instructor dashboard (Section 2) already reads a documented prediction-results CSV or synthetic demo rows; it is not yet connected to a trained model.

## Non-goals

- Not a production surveillance system.
- Not a cheating detector. DAiSEE labels are affective/engagement states, not misconduct.
- No fabricated cheating ground truth.
- The frame classifier does not by itself model temporal behaviour.

## Data flow (planned)

```
data/raw/daisee/
        │
        ▼
inspect_dataset.py  ── schema, files, sample rows (read-only)
        │
        ▼
validate_dataset.py ── missing videos, labels, duplicates
        │
        ▼
split_dataset.py    ── subject-independent clip manifests
        │                 (train / val / test under data/splits/)
        ▼
extract_frames.py   ── few frames per clip + metadata CSV
        │                 (data/processed/)
        ▼
dataset.py          ── ImageNet-style preprocess; augment train only
        │
        ├──► train_engagement.py     ── freeze backbone, train head
        │         best ckpt from validation (models/)
        ├──► evaluate_engagement.py  ── test metrics, separate from val
        └──► predict_engagement.py   ── frame + mean-probability clip helper
                    │
                    ▼
         student_baseline.py (later)
                    │
                    ▼
         app.py Streamlit dashboard
         (demo data or uploaded prediction CSV)
```

## Modules

| Path | Responsibility |
| --- | --- |
| `src/data_pipeline/inspect_dataset.py` | Discover layout and annotation columns from disk. |
| `src/data_pipeline/validate_dataset.py` | Integrity checks; never rewrite raw data. |
| `src/data_pipeline/split_dataset.py` | Group-safe clip splits; refuse leakage-prone fallbacks. |
| `src/data_pipeline/extract_frames.py` | Configurable frame sampling. |
| `src/data_pipeline/dataset.py` | PyTorch dataset and transforms. |
| `src/models/train_engagement.py` | Transfer learning from torchvision MobileNetV2. |
| `src/models/evaluate_engagement.py` | Held-out metrics and reports. |
| `src/models/predict_engagement.py` | Stable inference dict for later callers. |
| `src/anomaly/student_baseline.py` | Per-student unusualness vs baseline, not a cheat score. |
| `src/dashboard/` and `app.py` | Instructor dashboard: demo data or uploaded prediction CSV. |

## Label policy

- Target: **engagement intensity only**.
- Preserve original annotation values in metadata.
- Map 0–3 to intensity names only after the files and documentation confirm that mapping.
- Boredom, confusion, and frustration are not substitutes for engagement.

## Split policy

Prefer subject IDs so the same student (or clip) cannot appear in more than one split. If identifiers are missing or inconsistent, stop and report rather than randomly splitting frames.

## Model policy

- Backbone: torchvision pretrained MobileNetV2 (ImageNet).
- Replace the final linear layer for the verified class count.
- Stage A: freeze backbone, train the head.
- Optional stage B: unfreeze selected later layers.
- Loss: multi-class cross-entropy.
- Checkpoint selection uses **validation** metrics only.
- Class imbalance: report counts first; weighting or sampling only if justified.
- CPU for smoke tests; GPU optional later. No automatic full training on import.

## Inference contract (planned)

`predict_frame` returns at least:

- predicted class name and index
- class probabilities
- class-name mapping
- model metadata (checkpoint id, preprocess config)

`predict_clip` averages per-frame softmax probabilities, then takes argmax. Documented as a window aggregate, not a sequence model.

## Anomaly scoring (planned)

Numerical session features compared to that student's history, with guards for too few observations and near-zero variance. Output is for human review. No cheating probability.

## Execution

Commands run from the project root, with paths passed as CLI arguments. Default raw location: `data/raw/daisee/`.
