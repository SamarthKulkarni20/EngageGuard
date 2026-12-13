# EngageGuard research workflow

Application and research are separate. `app.py` continues to use the existing inference code and checkpoint. Do not replace it until a new model passes evaluation and integration checks.

`experiments/registry.json` marks historical scripts as archived, compatibility helpers or retained references. Their paths are deliberately unchanged, including the result directories, because imports and model paths depend on them. New experimental entry points belong in `experiments/active/`.

## Evaluation policy
- DAiSEE remains local; no cloud transfer without verified permission.
- Reuse exact training clip IDs and subject-fold assignments for matched pilots.
- Fit preprocessing only within each training fold. Risk label is engagement 0 or 1.
- Report AP and ROC-AUC; pilot advancement requires mean AP >= control + 0.03, wins >= 2/3, worst fold delta >= -0.02, and outperform previous combined linear AP 0.3914689804.
- Enriched pilots are not final quota evaluations. The historical test has been accessed; independent confirmation requires a new held-out dataset.
- Preserve all prior outputs, models and caches; do not stage them wholesale.

## Next research direction
Behaviour-specific facial motion features, followed only if justified by a matched pilot. No generic backbone search.
