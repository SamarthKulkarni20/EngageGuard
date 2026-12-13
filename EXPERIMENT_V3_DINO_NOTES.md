# EngageGuard V3 — frozen DINOv2 comparison

## Sources used in this implementation

- M. Oquab et al., “DINOv2: Learning Robust Visual Features without Supervision,” Transactions on Machine Learning Research, 2024. https://arxiv.org/abs/2304.07193 — pretrained visual representation; official code https://github.com/facebookresearch/dinov2 ; checkpoint https://huggingface.co/facebook/dinov2-small/tree/ed25f3a31f01632728cabb09d1542f84ab7b0056 . This is not a reproduction of DINOv2 pretraining.
- F. Pedregosa et al., “Scikit-learn: Machine Learning in Python,” Journal of Machine Learning Research, vol. 12, pp. 2825–2830, 2011. https://www.jmlr.org/papers/v12/pedregosa11a.html — implementation of PCA, logistic regression, and grouped evaluation.
- T. Saito and M. Rehmsmeier, “The Precision-Recall Plot Is More Informative than the ROC Plot When Evaluating Binary Classifiers on Imbalanced Datasets,” PLoS ONE, vol. 10, no. 3, Art. no. e0118432, 2015. https://doi.org/10.1371/journal.pone.0118432 — evaluation rationale, not a claim of engagement validity.

## Protocol

Training and validation only. Frozen DINOv2 ViT-S/14 CLS representation; 224x224 resize without center crop; same frame files used by the audited MobileNetV2 pipeline. Float16 cache, original clip IDs, length-aware aggregation. Model revision fixed. Thirty-two clip shards saved atomically and checked before reuse. Metadata fingerprints paths, sizes and modification timestamps, not full image content hashes. If source images or manifest change, use a new cache directory. Do not change cached source files mid-extraction.

Compare three representations per backbone: mean, standard deviation plus mean absolute adjacent difference, and combination. The latter two are visual feature variation proxies, not measured physical motion or attention. Use same grouped folds and fixed standardisation, 64-component PCA, logistic regression C=0.01 as previous grouped experiments. Use training OOF Macro-F1 threshold, report validation AP and recall at 20% maximum review capacity. Ties kept intact. OOF score threshold is exploratory, not calibrated; validation was already repeatedly examined. No independent test claims. Save model pipelines and aligned OOF/validation predictions. Do not distribute participant frames or embeddings without dataset permission.

## Verification

Python compilation, synthetic shard creation/resumption/load, and synthetic six-configuration grouped comparison passed. Real DINOv2 extraction on the user's dataset remains to be performed. Reuse the installed architecture_experiments.py and feature_review_experiments_fixed.py. This is a research-only prototype; no deployment or use for grading, discipline or individual attention judgments.
