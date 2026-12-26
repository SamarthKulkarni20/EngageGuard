# EngageGuard — Final Research Handover

26 December 2026 · Primary factual source for the final project report, manuscript, presentation and viva · Controlled adult-volunteer demonstration · Windows CPU deployment

> **Claim boundary for the abstract and presentation.** EngageGuard investigates whether denser facial-blendshape summaries help an instructor prioritise short video windows for human review when lower engagement ratings are rare. On a **secondary diagnostic** evaluation of 1,784 DAiSEE clips (21 subjects, 88 lower-rated), ranking the top 20% (356 clips) captured 53 of 88 lower-rated clips (R@20 = 60.23%). The fixed threshold captured 27 with 61 false positives (precision = 30.68%, recall = 30.68%). The candidate missed both validation advancement comparisons, and the original test decoding audit failed (19/1,784 clips missing one frame). Present these findings strictly as qualified retrospective evidence for review prioritisation—never as validated attention sensing, misconduct detection, or classroom efficacy.

Always separate three distinct questions in writing and during the viva:
1. **Predictive / ranking evidence:** How well did the frozen facial-feature classifier rank annotated DAiSEE clips? (Qualified retrospective evidence; modest performance.)
2. **Engineering reliability:** Did the live Windows meeting application preserve the frozen computation, consent gates, worker bounds and durable exports? (Tested across automated, simulated-browser and connected runs.)
3. **Physical-device & construct validity:** How accurately do physical phones, webcams and microphones measure engagement, head motion, typing or sound? (Unvalidated; requires a labelled prospective study.)

---

## 1. Problem statement and motivation

Online and hybrid instruction limits an instructor’s visibility into whether learners appear disengaged, while manual review of continuous video is costly and privacy-intrusive. Binary engagement classification is severely affected by class imbalance: in the official DAiSEE dataset, lower engagement ratings (levels 0 and 1 combined) represent only 4.61% of training clips and 4.93% of test clips, so naïve accuracy exceeds 95% by predicting the majority class everywhere. Rather than automating high-stakes decisions or attempting covert proctoring, this mini-project studies a human-in-the-loop review-prioritisation workflow backed by explicit consent, strict abstention on incomplete observations, and transparent separation between model scores and contextual meeting signals.

## 2. Project objectives

1. Benchmark sparse appearance, temporal deep-learning, geometric, and dense facial-blendshape representations on DAiSEE under subject-disjoint evaluation without target leakage.
2. Freeze a reproducible, CPU-feasible classifier with an explicit abstention rule (minimum 24/32 valid single-face samples) and capacity-aligned review budget (`floor(20% × completed windows)`).
3. Build a consent-first Windows meeting and analysis workspace supporting LiveKit Cloud media, shared student invitations with isolated seats, local recording/webcam analysis, bounded persistent CPU workers, optional contextual Guard reporting (keyboard activity, sustained sound level, page visibility), durable human review, and clean CSV/JSON exports.
4. Preserve scientific integrity by recording negative experiments, failed advancement checks, protocol deviations, uncalibrated probabilities, and physical-device limitations without retraining on the test set or fabricating ground truth.

## 3. Research contribution and limitations

**What this project contributes (engineering and methodological transparency):**
- A controlled, subject-disjoint comparison from eight-frame MobileNetV2/Bi-GRU baselines through DINOv2, geometry, fusion, CMOSE transfer, structured multitask learning, CAPRA swap loss, simulated student-relative personalisation, and dense 32-frame MediaPipe blendshape summaries.
- Complete preservation of the winning training-fold candidate together with explicit reporting of its **failed validation comparisons** and **failed original test decoding gate** (secondary diagnostic retained transparently).
- A working Windows CPU demonstration that preserves exact 32 × 52 → 156-feature parity with the offline pipeline while adding a separate 10 Hz visual sampling clock, strict epoch/consent invalidation, bounded queues, optional privacy-minimised Guard channels, and auditable session history.

**What this project does NOT establish:**
- Novelty sufficient for a top-tier ML or affective-computing venue without an independent, prospectively collected dataset and stronger methodological baselines.
- Validated real-world detection of attention, cognitive engagement, intent, honesty, or misconduct.
- Calibration of output probabilities or reliability across unseen cameras, demographics, lighting, glasses, or multi-device classrooms.
- Practical utility of the experimental per-participant personal-reference deviation module (Section 10).

## 4. Complete system architecture

```text
Instructor Windows account
  └─ Start EngageGuard.cmd (single-instance lock, port & asset preflight)
       └─ single-use DPAPI entry ticket → Streamlit Studio (loopback 127.0.0.1:8541)
            ├─ Meetings (host controls, DPAPI LiveKit & tunnel settings, invitations)
            ├─ Live analytics (live snapshot, charts, Guard timeline, collapsed experimental references)
            ├─ Session history (filtering, Guard review persistence, CSV/JSON export, deletion)
            └─ Local analysis (recording upload/path, experimental webcam, synthetic sample)
                 │
                 ├─ Managed host subprocess (.venv-livekit: EngageGuard_Host/session.py)
                 │    ├─ aiohttp guest gateway (loopback 127.0.0.1:8765 — ONLY port forwarded)
                 │    │    ├─ Static Meet assets (index.html, meet.js, ready.js, meet.css)
                 │    │    ├─ GET /health, POST /join, POST /guard
                 │    │    └─ Managed ngrok / Cloudflare Named / Cloudflare Quick / local-only tunnel
                 │    ├─ Scoped LiveKit Cloud JWT issuance (90 s guest, 180 s observer)
                 │    └─ Selective camera observer (livekit_analyzer.py)
                 │         ├─ Consent & epoch gating → 10 s startup wait → 10 s fixed capture
                 │         ├─ Dual clock: 32-slot model grid + 10 Hz visual grid (SamplingWindow)
                 │         ├─ Persistent geometry worker (.venv-geometry: MediaPipe 0.10.21, IMAGE mode)
                 │         └─ Persistent scoring worker (.venv: scikit-learn 1.5.2 frozen candidate.joblib)
                 │
                 └─ Atomic local JSON persistence (outputs/, gitignored)
                      ├─ live_meetings/<room>.json       (derived records, guard_events, guard_status)
                      ├─ meeting_status/<room>.json      (lifecycle state & timestamps)
                      ├─ guard_reviews/<room>.json       (separate human review overlay)
                      ├─ live_references/<room>.json     (explicitly approved live references)
                      └─ local_sessions/local-*.json     (local recording / webcam batches)
```

Three isolated Python 3.11.9 environments prevent dependency conflicts: `.venv` (Streamlit 1.66.0, scikit-learn 1.5.2, joblib 1.6.0, NumPy 1.26.4, pandas 2.2.3, SciPy 1.17.1, PyTorch 2.5.1+cpu for legacy models), `.venv-geometry` (MediaPipe 0.10.21, OpenCV 4.10.0, NumPy 1.26.4, SciPy 1.17.1), and `.venv-livekit` (livekit 1.3.0, livekit-api 2.0.1, aiohttp 3.14.5, NumPy 2.4.6). The root `requirements.txt` describes only the earlier prototype; exact versions live in [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md).

## 5. Dataset and preprocessing

The primary benchmark uses DAiSEE [Gupta et al., 2016](https://arxiv.org/abs/1609.01885) ([dataset portal](https://people.iith.ac.in/vineethnb/resources/daisee/index.html)), which publishes 9,068 ten-second clips across 112 participants annotated on four 4-level affective dimensions (engagement, boredom, confusion, frustration). The local processed manifests contain **8,571 clips from 109 subjects** (verified directly from `D:\EngageGuardData\processed\daisee\{train,validation,test}\manifest.csv`). The discrepancy from the published 9,068 total has no verified explanation in this audit and should be disclosed in any manuscript.

| Local split | Clips | Subjects | Level 0 | Level 1 | Level 2 | Level 3 | Lower (0 or 1) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Train | 5,358 | 69 | 34 | 213 | 2,617 | 2,494 | 247 (4.61%) |
| Validation | 1,429 | 19 | 23 | 143 | 813 | 450 | 166 (11.62%) |
| Test | 1,784 | 21 | 4 | 84 | 882 | 814 | 88 (4.93%) |
| **Total** | **8,571** | **109** | **61** | **440** | **4,312** | **3,758** | **501 (5.85%)** |

**Target encoding:** Lower engagement (levels 0 or 1) is the minority reporting positive class; higher engagement (levels 2 or 3) is the majority class. Inside the frozen scikit-learn estimator, class `0` corresponds to lower engagement (`risk_score = P(class 0 | x)`) and class `1` to higher engagement.

**Leakage checks:** Direct manifest verification confirmed **zero pairwise overlap** in both subject IDs (first 6 characters / subject prefix) and clip IDs across `train–validation`, `train–test`, and `validation–test`. However:
- Multiple clips from the same subject remain correlated within each split.
- Development repeatedly reused three outer subject-disjoint folds inside `train`.
- Official `validation` and `test` splits were historically inspected across project phases, limiting claims of independent confirmatory generalisation.

**Preprocessing and feature extraction (deployed pipeline):**
1. For a clip with $F \ge 32$ frames, select uniform midpoint indices $i_t = \lfloor (t + 0.5) F / 32 \rfloor$ for $t \in \{0, \dots, 31\}$. Live streams select the nearest received RGBA frame to each slot midpoint within a fixed 10 s window after upright orientation correction and bounded resizing (max `640 × 480` pixels; rejects `> 1920 × 1080`).
2. Run [MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker/python) (`0.10.21`, OpenCV `4.10.0`, `IMAGE` mode, `num_faces = 2`, asset SHA-256 `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`). Accept a slot only when **exactly one face** yields 52 finite blendshape coefficients in $[0, 1]$ in frozen alphabetical order; otherwise retain `NaN` for the entire row.
3. Cache protocol identifier: `uniform-midpoints-32-native-resolution-image-mode-2faces-v1`. Training-set dense feature coverage reached **99.96%** (validation **99.97%**; secondary test **99.89%**).

## 6. Experimental methodology

- **Partitioning and threshold selection:** Inside the 5,358-clip training set, three outer subject-disjoint folds were paired with inner 3-fold `StratifiedGroupKFold` (`shuffle=True`, `random_state = 100 + k`) to generate out-of-fold predictions for macro-F1 threshold selection. The final operating threshold came from pooled training out-of-fold predictions (`engaged_threshold = 0.8375002814657821`), and the final candidate was refit on all 5,358 training clips.
- **Class imbalance handling:** No `class_weight` (`class_weight=None`) or oversampling is used in the deployed logistic regression. Imbalance is addressed through prevalence-sensitive evaluation metrics (Average Precision, R@20, P@20, Balanced Accuracy, Macro-F1) and macro-F1 threshold tuning on inner OOF predictions. Earlier imbalance-handling experiments (weighted BCE, weighted sampler, focal loss) were tested on the 8-frame MobileNetV2 pipeline and did not outperform unweighted BCE (Section 8).
- **Metrics:** Average Precision (AP, per [scikit-learn](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html)), ROC-AUC, Balanced Accuracy (BA), Macro-F1, minority precision and recall at the locked threshold, and fixed-budget ranking yield: **R@20** (fraction of lower-rated clips inside the top `floor(20% × N)` scored clips) and **P@20** (fraction of flagged budget clips that are lower-rated). Note that accuracy alone is misleading under ~5% minority prevalence.
- **Selection gates (training-fold comparison):** Required gains over matched sparse features of AP ≥ +3 pp, R@20 ≥ +5 pp, BA ≥ −2 pp, AP wins in ≥ 2/3 folds, worst fold AP delta ≥ −2 pp, and mean AP above the best sparse baseline.
- **Validation & test rules:** Validation and test sets were evaluated with frozen weights and thresholds (no fitting or threshold tuning). Original test protocol allowed at most 1% affected decode clips; **19/1,784 (1.065%)** failed one frame (slot 31, all from one subject). That original gate remains **failed**. A documented secondary diagnostic retained all 1,784 clips with original missing-value handling and computed 1,000 paired subject bootstrap resamples (seed 2026) conditional on fixed predictions.

## 7. Deployed model and mathematical formulation

> **Clarification:** Earlier prototype checkpoints under `models/` (`models/best_model.pt`, `models/full_data/best_model.pt`, `models/clip_balanced/`, `models/temporal_gru/`, `models/temporal_binary/`) belong to legacy MobileNetV2 / Bi-GRU experiments and are **NOT** loaded by EngageGuard Studio or Live Meeting.

The **actual deployed model** is `experiments/results/dense_behavioral_full_20261209_130603_175567/candidate.joblib` (7,287 bytes; SHA-256 `7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a`), verified directly at runtime in [src/models/dense_runtime.py](../src/models/dense_runtime.py).

Given a slot matrix $A \in (\mathbb{R} \cup \{\text{NaN}\})^{32 \times 52}$ with valid-row mask $V = \{t \in \{0,\dots,31\} : A_{t,j} \in [0,1] \;\forall j\}$ and $|V| \ge 24$:

1. **Temporal summary** $x \in \mathbb{R}^{156}$ concatenates three 52-dimensional blocks computed per blendshape $j \in \{0,\dots,51\}$:
   - Mean: $\mu_j = \frac{1}{|V|} \sum_{t \in V} A_{t,j}$
   - Population standard deviation (for $|V| \ge 2$): $\sigma_j = \sqrt{\frac{1}{|V|} \sum_{t \in V} (A_{t,j} - \mu_j)^2}$
   - Mean absolute adjacent change over **originally adjacent** valid slot pairs $P = \{t \in \{0,\dots,30\} : t \in V \land t+1 \in V\}$ (never bridging missing slots):
     $$d_j = \frac{1}{|P|} \sum_{t \in P} |A_{t+1,j} - A_{t,j}|$$
   Empty blocks remain `NaN`.

2. **Preprocessing & L2-regularised logistic regression** (`scikit-learn 1.5.2`):
   - `SimpleImputer(strategy='median', keep_empty_features=True)` → $\tilde{x}$
   - `StandardScaler(with_mean=True, with_std=True)` → $z$
   - `LogisticRegression(penalty='l2', C=0.01, solver='lbfgs', class_weight=None, max_iter=1000, random_state=42)` (converged in 19 iterations; 156 coefficients, intercept $b = 3.44304727$, classes `[0, 1]`).

3. **Displayed risk score and operating rule:**
   The class `1` probability represents higher engagement; the displayed uncalibrated **review risk score** is the class `0` probability:
   $$r(x) = P(y=0 \mid x) = 1 - \frac{1}{1 + \exp(-(w^\top z + b))}$$
   A window crosses the review threshold iff:
   $$1 - r(x) < 0.8375002814657821 \quad (\text{equivalently } r(x) > 0.1624997185342179)$$
   The strict `<` inequality is preserved without rounding.

4. **Abstention and review queue:**
   - If $|V| < 24$, emit `risk_score = null`, `threshold_alert = null`, `status = 'insufficient_observation'`.
   - Separate from the threshold, the session review queue ranks scored windows by descending `risk_score` (tie-break by `clip_id`) with capacity `floor(0.20 × completed windows)`.

## 8. Results and model comparisons

### 8.1 Exploratory historical experiments (not deployed)

All directories below are relative to `experiments/results/`.

| Experiment family | Protocol / split | Recorded metrics | Outcome |
| --- | --- | --- | --- |
| MobileNetV2 [Sandler et al., 2018](https://arxiv.org/abs/1801.04381) 8-frame MLP / [GRU](https://arxiv.org/abs/1406.1078) / Bi-GRU (3 seeds: 42, 123, 2026) | Validation AP mean ± std (`architecture_summary_20261208_124130_845664.csv`) | `mlp8`: 0.1605 ± 0.0073; `gru8`: 0.1598 ± 0.0064; `bigru8`: 0.1657 ± 0.0118; `bigru8_shuffled`: 0.1644 ± 0.0136; `bigru12`: 0.1652 ± 0.0118 | Shuffled order matched ordered Bi-GRU; no consistent temporal gain. |
| Loss / sampling / raw-image (seed 42) | Validation AP (`best_validation.json`) | BCE: 0.1649; weighted BCE: 0.1598; weighted sampler: 0.1641; focal: 0.1571; raw frozen: 0.1648; raw fine-tuned: 0.1681 | No clear improvement from imbalance reweighting or single-seed fine-tuning. |
| Appearance & motion (`dino_compare_*`, `geometry_compare_*`, `fusion_nested_*`) | Validation AP ([DINOv2](https://arxiv.org/abs/2304.07193) `facebook/dinov2-small`) | MobileNet mean: 0.1768; DINOv2 mean: 0.1938; motion: 0.1350; mean+motion: 0.1896; geometry: 0.2266; quality alone: 0.1165; historical fusion (384-D DINOv2 + 24 geometry): 0.2447 | Fusion became the historical validation reference (`lr_C0.01`). |
| Enriched dense pilot (`dense_behavioral_pilot_*`) | 988 train clips, 247 lower (25% prevalence!), 67 subjects; 3-fold mean AP | Control: 0.3816; sparse facial: 0.4788; sparse fusion: 0.4417; dense facial: 0.5589; dense fusion: 0.5051 | **Do not compare AP with full split** (enriched prevalence). Motivated full-train extraction. |
| CMOSE transfer pilot (`cmose_transfer_pilot_*`) | Enriched pilot (same 988 clips); 3-fold mean AP | Dense control: 0.5589; scratch: 0.4049; transfer: 0.4495; scratch fusion: 0.5317; transfer fusion: 0.5540 | Did not surpass dense facial baseline. |
| Structured multitask (`help_structured_*`) | Full train 3-fold mean AP | Dense ref: 0.1919; original-only: 0.1349; direct multitask: 0.1440; structured multitask: 0.1392 | Rejected (`advance: false`). |
| CAPRA swap loss (`capra_final_*`) | Full train 3-fold mean AP | Control: 0.1178; sparse fusion: 0.1486; dense ref: 0.1919; BCE: 0.1245; AP-loss: 0.0799; CAPRA: 0.1261 | Rejected (`advance: false`; all 8 gates failed). |
| **Student-relative personalisation** (`student_relative_behavior_20261209_155125_595349`) | Train-only exploratory enrollment/query (640 enroll / 4,688 query, 64 subjects; unverified chronology) | Absolute control: AP 0.1525, ROC 0.6867, R@20 0.5020, within-subj AUC 0.6086. Student-relative: AP **0.1248**, ROC **0.6373**, R@20 **0.4083**, within-subj AUC **0.5811** | **Rejected (`advance: false`; all 6 gates failed).** AP delta −0.0277 (fold deltas +0.0010, −0.0278, −0.0564). |

### 8.2 Full training-fold comparison (primary candidate selection)

3 subject-disjoint outer folds on 5,358 clips (247 lower, 69 subjects) — `dense_behavioral_full_20261209_130603_175567/evaluation.json`:

| Representation | Mean AP | Mean ROC-AUC | Mean BA | Mean Macro-F1 | Mean Recall | Mean Precision | Mean R@20 | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Historical control (408-D) | 0.1178 | 0.6679 | 0.5710 | 0.5515 | 0.2036 | 0.2711 | 0.3728 | — |
| Sparse facial (8-frame, 156-D) | 0.1472 | 0.6873 | 0.5591 | 0.5682 | 0.1439 | 0.2089 | 0.4703 | — |
| Sparse fusion (564-D) | 0.1486 | 0.6839 | 0.5881 | 0.5759 | 0.2316 | 0.2260 | 0.4331 | — |
| **Dense facial (32-frame, 156-D)** | **0.1919** | **0.7236** | **0.5995** | **0.5807** | **0.2404** | **0.2259** | **0.5288** | **PASS** |
| Dense fusion (564-D) | 0.1686 | 0.7186 | 0.5835 | 0.5771 | 0.2106 | 0.2024 | 0.4804 | FAIL |

**Per-fold `dense_behavior` results (training outer folds):**
- Fold 0 ($n=1{,}723$, 65 lower): AP 0.1884, ROC 0.7089, BA 0.6341, F1 0.5980, R@20 0.5231 (`TP=21, FP=91, FN=44, TN=1,567`).
- Fold 1 ($n=1{,}999$, 120 lower): AP 0.1753, ROC 0.7267, BA 0.5394, F1 0.5537, R@20 0.4667 (`TP=11, FP=24, FN=109, TN=1,855`).
- Fold 2 ($n=1{,}636$, 62 lower): AP 0.2121, ROC 0.7353, BA 0.6250, F1 0.5905, R@20 0.5968 (`TP=19, FP=89, FN=43, TN=1,485`).

Dense facial gained +4.47 pp AP, +5.85 pp R@20, +4.04 pp BA over sparse facial, winning 3/3 folds (smallest fold AP delta +0.28 pp). Note that sparse→dense also changed source input (up to 8 cached JPEGs vs 32 native video frames), confounding frame count with image source.

### 8.3 Official validation split (historically inspected — candidate FAILED advancement)

`dense_behavioral_validation_20261209_132436_682941/evaluation.json` (1,429 clips, 166 lower, 0 decode failures, weights & thresholds frozen):

| Model | AP | ROC-AUC | BA | Macro-F1 | Recall | Precision | R@20 | P@20 | Confusion (TP / FP / FN / TN) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Historical fusion | **0.2447** | 0.6879 | 0.6281 | 0.5754 | 0.4699 | 0.2241 | 0.4217 | 0.2456 | 78 / 270 / 88 / 993 |
| Sparse fusion | 0.2142 | 0.6972 | **0.6506** | **0.5952** | **0.5000** | **0.2485** | **0.4398** | **0.2561** | 83 / 251 / 83 / 1,012 |
| Dense facial | 0.2316 | **0.7186** | 0.6020 | 0.5849 | 0.3434 | 0.2446 | 0.4096 | 0.2386 | 57 / 176 / 109 / 1,087 |

Dense facial lost −1.32 pp AP, −1.20 pp R@20, and −2.60 pp BA against historical fusion (though ROC-AUC rose +3.07 pp). **Do not claim it won validation.**

### 8.4 Secondary diagnostic on official test split (original decode gate FAILED)

Original 1% decode gate **FAILED**: **19/1,784 clips (1.065%)**, all from one subject, missed slot 31 (31 valid samples each; 0 clips fell below the 24-sample operational gate). The documented secondary diagnostic (`dense_final_test_secondary_v1/evaluation.json`, 1,784 clips, 88 lower, 21 subjects) retained every clip with frozen weights and thresholds:

| Model | AP | ROC-AUC | BA | Macro-F1 | Recall | Precision | R@20 | P@20 | Accuracy (maj. 95.07%) | Confusion (TP / FP / FN / TN) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Historical fusion | 0.1413 | 0.7055 | 0.5778 | 0.5726 | 0.2045 | 0.1782 | 0.4318 | 0.1067 | 91.42% | 18 / 83 / 70 / 1,613 |
| Dense facial | **0.2027** | **0.7950** | **0.6354** | **0.6354** | **0.3068** | **0.3068** | **0.6023** | **0.1489** | 93.16% | 27 / 61 / 61 / 1,635 |
| *Original target* | — | *80%* | *70%* | *70%* | *65%* | *40%* | *60%* | — | — | **1 of 6 targets met** (R@20 only) |

In the top 20% budget (**356 clips**), dense facial captured **53/88** lower-rated clips (303 non-minority selections) versus **38/88** for historical fusion.

**Paired subject bootstrap 95% CIs** (1,000 draws, conditional on frozen predictions, percentile intervals):

| Metric | Dense facial 95% CI | Historical fusion 95% CI | Dense − Fusion 95% CI |
| --- | --- | --- | --- |
| AP | [0.1027, 0.2729] | [0.0476, 0.2579] | **[−0.0053, +0.1066]** (crosses 0) |
| ROC-AUC | [0.7056, 0.8495] | [0.5847, 0.7894] | [+0.0004, +0.1966] |
| BA | [0.5468, 0.7072] | [0.5100, 0.6243] | [+0.0055, +0.0941] |
| Macro-F1 | [0.5568, 0.6769] | [0.5081, 0.6181] | [+0.0217, +0.0899] |
| Recall | [0.1129, 0.4804] | [0.0500, 0.3200] | **[−0.0167, +0.1899]** (crosses 0) |
| Precision | [0.1667, 0.3707] | [0.0461, 0.3056] | [+0.0195, +0.2115] |
| R@20 | [0.4285, 0.7088] | [0.2199, 0.6113] | **[−0.0173, +0.3276]** (crosses 0) |

Intervals conditional on fixed predictions do not reflect refitting variance and rest on only 21 test subjects. AP, Recall, and R@20 difference intervals include zero.

## 9. Observation acquisition pipeline

- **Live scheduling:** The observer subscribes exclusively to consenting student cameras (single layer, student target `640 × 360` at 15 fps). It allows up to 10 s for the first valid upright RGBA frame, then captures exactly 10 s without extending for blackouts. One observer-side subscription refresh occurs after a zero-frame startup timeout.
- **Dual sampling clocks (`src/models/live_sampling.py`):** The 32-slot model grid and a separate 100-slot (10 Hz) visual grid share MediaPipe IMAGE detections whenever a frame wins both grids. A 16-job pending ceiling bounds queued RGBA payloads (shedding optional behavioural frames at 12 pending jobs); the 4-window score queue receives numeric arrays only. `behaviour_quality` marks `'reduced'` whenever drops, errors, or `< 100` visual slots occur (strict — even 99/100 marks `'reduced'`).
- **Offline / webcam (`src/models/dense_worker.py`):** Recordings use exact midpoint indices with up to 100 bounded behavioural slots. Experimental webcam capture uses nearest-in-slot selection on real camera reads (avoiding phase-locked half-slot misses). Both run inside `.venv-geometry` with credential-stripped subprocess environments.
- **Latest physical-device observation reliability (26 Dec 2026 read-only aggregate inspection):**
  - *Latest 10-minute phone session (30 s interval):* **15/16 scored** (`valid_samples`: one `21`, one `31`, fourteen `32/32`; `0` no-face, `0` multi-face, `0` geometry errors; `hz` 6.2 then 9.1–10.0; `head_motion_pairs` 58–99; `0` Guard events). Shows reliable continuous delivery is achievable on a phone over a stable connection.
  - *Immediately preceding 8-minute phone session (20 s interval):* **4/17 scored** (`valid_samples` 0–32, 6 startup timeouts, `camera_refresh_requested: 6`, `180×320`–`360×640` portrait shifts, 1 withdrawal, 3 `keyboard_count` events with `edit_count` 14/15/17 and `keydown_count` 0, 1 full `page_visibility` cycle hidden → 30.1 s warning → 33.3 s return).
  - *Earlier 11-minute phone session (60 s interval):* **4/7 scored**, 5 `keyboard_count` events (`edit_count` 1/2/87/65/10), 2 visibility hides + 1 returned (14.1 s) + 1 warning (30.2 s).
  - *Earlier 25 Dec sessions:* 5/5 scored (32/32 each, 0 Guard events) and 1/7 scored (delivery-gap failure mode that motivated 15 fps + startup refresh).

## 10. Guard monitoring and behavioural analysis

- **Head pose & movement (`src/models/visual_signals.py`):** Validates finite, orthogonal, positive-determinant 3 × 3 rotation blocks (`facial_transformation_matrixes`), applies SVD projection for tiny drift, and computes adjacent principal rotation angle $\theta = \text{atan2}(\|[Q_{32}-Q_{23}, Q_{13}-Q_{31}, Q_{21}-Q_{12}]\|, \text{tr}(Q)-1)$ in $[0^\circ, 180^\circ]$ ([SciPy Rotation.magnitude convention](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.transform.Rotation.magnitude.html)). Euler angles (`ZYX`) are display-only. Standalone blink counting and EAR extraction are **disabled in production** (unlabelled offline EAR comparison [Soukupová & Čech, CVWW 2016](https://sdrv.si/files/2019/03/CVWW2016_Booklet.pdf#page=16) yielded Pearson $r = -0.9863$ over 100 paired averages on one unlabelled clip—association only, no event-level accuracy).
- **Experimental participant-relative behavioural analysis (`src/anomaly/robust_baseline.py`, `src/dashboard/live_records.py`):** Uses fixed, manually approved reference windows (10–30 scored windows per connection instance; modified Z-score via median and $1.4826 \times \text{MAD}$; sustained alert at $|z| \ge 3.5$ for 3 consecutive comparable windows).
  - **Root cause of persistent `insufficient_data`:** No live reference has ever been approved (`outputs/live_references/` does not exist). The latest 10-minute session was the *first* archive with ≥10 scored windows (15/16 scored, all containing finite `jawOpen` ∈ [0.0014, 0.0062] and `browInnerUp` ∈ [0.0712, 0.3341] with nonzero scaled MAD), yet live approval is disabled once a meeting ends to prevent retroactive selection. Two real code defects were also corrected in this closure pass: (1) `summarize_room()` no longer passes hidden `eyeBlink*` features into `analyze_deviations()` (preventing phantom `insufficient_data` or blank-descriptor alerts), and (2) `pages/Live_Meeting.py` now evicts stale per-room entries from `st.session_state.live_approved`.
  - **Scientific status:** **Experimental / limited practical value** (Phase 31 student-relative features failed all 6 advancement gates, AP 0.1248 vs 0.1525 absolute control; 10 scored windows take ~5–10+ minutes at 30–60 s intervals). Relocated into a **collapsed** `Advanced analysis (experimental): Personal references` expander in Live Meeting with explicit prerequisite diagnostics; minimum 10-window rule and manual non-retrospective approval preserved intact.
- **Guard channels (`meet/meet.js`, `EngageGuard_Host/session.py`):** Require unified observation consent; never enter the engagement model.
  - *Keyboard:* Native editable pad counts `input` / `compositionupdate` edits without reading text, key identities or clipboard (clears on blur/hide/withdrawal); separate non-repeated meeting-control `keydown` count; 5 s aggregates (`edit_count`, derived `keydown_count`), cap 1,000/interval.
  - *Sustained sound:* Web Audio `AnalyserNode` computes `10 log10(mean(x²))` every 250 ms; 5 consecutive seconds ≥ threshold (default −30 dBFS, range −80 to −5) sends one warning containing rounded dBFS and threshold (no waveform/audio uploaded through Guard).
  - *Page visibility:* Meeting document Page Visibility API only; pairs `hidden` / `returned` by random `absence_id`, sends at most one `sustained_absence` warning (default 30 s, range 1–3,600 s), rejects clock reversals / >1 s monotonic-vs-wall divergence / >24 h spans, bounded 32-event in-memory retry queue.

## 11. Meeting infrastructure

`Start EngageGuard.cmd` launches `EngageGuard_Host.launch` (single-instance lock, checks 3 Python envs + model assets + port 8541, strips `LIVEKIT_*` / `NGROK_*` / `TUNNEL_TOKEN`), starting Streamlit on `127.0.0.1:8541` unlocked via single-use DPAPI ticket. `EngageGuard_Host/session.py` hosts the aiohttp guest gateway on `127.0.0.1:8765`, issues isolated student admissions from a shared code (plus private instructor and 95 s-delayed seat recovery codes), connects the observer to LiveKit Cloud, and optionally manages ngrok (persistent dev domain), Cloudflare Named Tunnel, or Cloudflare Quick Tunnel forwarding **exclusively** port 8765. Both guest and observer share a bounded 75 s reconnect recovery policy; on observer recovery, the host cross-checks seat IDs, participant sessions, and permission attributes against LiveKit REST before refreshing a read-only observer socket (never reissuing guest tokens or copying REST attributes into RTC authority). See [APPLICATION.md](APPLICATION.md), [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md), and [LIVE_MEET_SETUP.md](../LIVE_MEET_SETUP.md).

## 12. Privacy, consent and security

- **Explicit opt-in & withdrawal priority:** Joining requires adult-volunteer confirmation only; camera, microphone, and observation start **OFF**. One **Allow observation** grant enables all available channels without turning on devices. **Withdraw** aborts in-flight requests, clears pads/audio/replay/absence queues, revokes consent, turns off the camera, and purges queued host camera work + bumps the capture epoch.
- **Data minimisation:** Raw video/audio frames are never persisted by EngageGuard (enabled call media still transits LiveKit Cloud). Guard sends only numeric counts, dBFS warnings, and visibility metadata. No pad text, clipboard contents, key identities, or destination URLs are read, logged, or stored.
- **Storage & transport:** Credentials (`host_profile.dpapi`, `tunnel_profile.dpapi`) are encrypted with Windows DPAPI bound to the host Windows account. Guest gateway serves strict CSP headers, `Cache-Control: no-store`, `512`-byte body limit, origin checks, constant-time code/session checks, 35 s heartbeat lease, stable idempotent event IDs, atomic temp-file writes, write rollback on snapshot failure, and 4,000-event room cap.
- **Known security boundaries:** Windows account compromise exposes DPAPI profiles and Studio. Local video uploads create a temporary local copy during decoding (normally deleted on exit; use local path to avoid copying). A `revocation_error` during room close requires manual LiveKit dashboard verification.

## 13. Performance benchmarks

Measured on Windows, Intel Core i5-1135G7 (8 logical processors), CPU inference, 12 looped authorised `640 × 480` frames at nominal 15 fps, warmed persistent workers, one 10 s window per seat (full 12-row matrix in [FINAL_SYSTEM_VERIFICATION.md](FINAL_SYSTEM_VERIFICATION.md)):

| Target Hz | Seats | CPU % (of 8 cores) | Peak MiB (driver / geom / score) | Geometry s | Dispatch ms | Tail s | Effective Hz | Drops |
| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 3.2 (batch control) | 1 | 0.22 | 180.1 / 172.3 / 139.7 | 0.547 | — | 0.672 | 3.20 | 0 |
| 3.2 (batch control) | 4 | 0.96 | 292.3 / 172.1 / 140.2 | 0.607 | — | 2.859 | 3.20 | 0 |
| **10.0 (deployed)** | **1** | **2.02** | **80.1 / 135.5 / 139.8** | **2.742** | **37.25** | **0.140** | **10.00** | **0** |
| **10.0 (deployed)** | **2** | **3.61** | **88.2 / 135.9 / 140.1** | **3.583** | **148.80** | **0.125** | **9.85** | **1.5** |
| **10.0 (deployed)** | **4** | **2.71** | **95.6 / 136.4 / 139.7** | **2.119** | **226.21** | **0.390** | **8.40** | **16** |

Across the matrix: 28/28 windows scored, 0 skipped, 0 failures. Overlap stress (4 seats × 2 windows, 15 s interval, 6 s startup delay): 8/8 scored, 9.84 Hz mean effective rate, max tail 0.266 s, peak MiB 96.0 / 136.1 / 140.0. These are short single-run synthetic benchmarks excluding browsers, real cameras, and network transit; long-session thermal/memory endurance remains uncharacterised.

## 14. Verification methodology

Latest closure run (26 December 2026) — **217 automated tests passed**, plus replay, visual parity, local Chrome, and Studio browser suites:
- **Reconciliation of 204 vs 143:** The earlier full release pass ran 204 tests (`158` pytest + `19` `test_session` + `27` JS). The focused phone follow-up ran 143 tests (a **subset** of `88` affected pytest tests + `21` `test_session` + `34` JS). This closure pass added 2 regression tests for Phase 1 and ran the **complete** suites: `162` pytest + `21` `test_session` + `34` JS = **217 passed**.
- **Parity & boundary suites:** `replay_acceptance.py --fixture` (32/32 authorised replay, 99 head pairs, simulated webcam 32/32 + release, blank AVI 0 valid / null score) and `visual_fixture_acceptance.py` (32/32 parity, score delta `0.0`, 100 upright samples, 99 motion pairs, 24 scored / 23 insufficient, eye processing off).
- **Simulated browser / Studio suites:** `browser_guard_local.py` (390×844 Chrome, 49 pad edits + 1 control keydown, sound, replay, simulated visibility, withdrawal), `ui_capture.py check studio upload`, and `ui_capture.py check studio reports`.
- **Previous real-connected & physical evidence (distinct from today’s local runs):** Earlier 600.1 s LiveKit Cloud test sustained reconnection and withdrawal; a separate 96.1 s connected run verified instructor termination (`ended`) and JSON export; physical phone sessions on 25–26 Dec are summarised in Section 9. See [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md) for full run breakdowns and failures.

## 15. Scientific limitations & publication-readiness assessment

**Key scientific limitations:**
1. Small minority count (247 train, 166 val, 88 test) and only 21 test subjects produce wide CIs (AP difference vs historical fusion includes zero).
2. Candidate **failed** validation advancement checks and original test 1% decode gate; prior split inspection limits confirmatory claims.
3. No calibration curve validation, subgroup fairness audit, inter-rater reliability analysis, or cross-dataset generalization test (beyond the negative CMOSE pilot).
4. Ground-truth DAiSEE labels measure human ratings of 10 s clips, not true cognitive attention, learning outcome, or misconduct.
5. Physical-device blink, head-pose, keyboard, microphone, and visibility accuracies remain unlabelled.

**Honest academic publication-readiness assessment:**
- **Course mini-project / technical report / capstone demo:** **Ready** (strong engineering, reproducible pipeline, transparent negative results, complete audit trail).
- **Peer-reviewed workshop / conference paper (ML / affective computing):** **Not yet ready.** Strength lies in careful failure reporting and privacy-minimised systems design, *not* predictive breakthrough. Key gaps: (a) modest predictive performance (AP 0.203, R@20 0.602, missed 5/6 original targets, lost on validation), (b) single historically inspected benchmark with an unexplained 9,068→8,571 discrepancy and failed decode gate, (c) zero new consented prospective dataset or labelled human-factors/usability study, (d) unvalidated sensor accuracy (blinks disabled, head pose uncalibrated, Guard event accuracy unlabelled).

## 16. Future research directions

1. Preregister a protocol and collect an independent, consented multi-device cohort with predefined decode-failure handling, subgroup audits, and probability calibration evaluation.
2. Benchmark modern pretrained video/AU encoders end-to-end against dense blendshapes under identical native-video sampling (removing the JPEG-vs-video confound).
3. Obtain synchronised ground-truth annotations for blinks, calibrated head rotations, mobile keyboard actions, and controlled sound conditions across Android/iOS hardware.
4. Run multi-hour endurance, thermal, and multi-phone uplink capacity benchmarks plus a formal instructor usability and review-burden study.

---

## Inventory of plots, tables, screenshots, experimental outputs and reproducibility scripts

> **No generated plots/charts (`.png`/`.svg`/`.pdf`) exist inside `experiments/`.** Figures for a report must be rendered from the preserved JSON/CSV/NPZ arrays below. All experimental result binaries (`experiments/results/`) and UI screenshots (`docs/ui_redesign/`) are local and excluded from Git.

| Asset category | Exact path(s) | Git status |
| --- | --- | --- |
| Deployed predictor & metadata | `experiments/results/dense_behavioral_full_20261209_130603_175567/{candidate.joblib,evaluation.json,training_oof_predictions.npz}` | Excluded (local) |
| Validation & test diagnostic outputs | `experiments/results/dense_behavioral_validation_20261209_132436_682941/evaluation.json`, `experiments/results/dense_final_test_v1/protocol.json`, `experiments/results/dense_final_test_secondary_v1/{protocol_deviation.json,evaluation.json,test_predictions.npz}` | Excluded (local) |
| Comparative & negative experiments | `experiments/results/{architecture_summary_*.csv,architecture_runs_*.csv,ordinal_summary_*.csv,dense_behavioral_pilot_*,cmose_transfer_pilot_*,help_structured_*,capra_final_*,student_relative_behavior_20261209_155125_595349/,dino_compare_*,geometry_compare_*,fusion_nested_*,locked_fusion_evaluation_v1/}` | Excluded (local) |
| Data manifests & Face Landmarker | `D:\EngageGuardData\processed\daisee\{train,validation,test}\manifest.csv`, `D:\EngageGuardData\pretrained\face_landmarker_v1.task`, `D:\EngageGuardData\cache\blendshapes_dense32_full_train_v1\complete.json` | External |
| Performance & probe outputs | `outputs/dense_runtime_smoke_*.json`, `outputs/dense_system_benchmark_*.json`, `outputs/livekit_transport_probe_*.json` | Excluded (local) |
| UI screenshots (synthetic, pre-keyboard-fix) | `docs/ui_redesign/before/` (51 PNGs), `docs/ui_redesign/after/` (61 PNGs); index in [UI_REDESIGN.md](UI_REDESIGN.md) | Excluded (local) |
| Reproducibility scripts (primary) | `experiments/active/{dense_behavioral_pilot.py,dense_behavioral_full.py,dense_behavioral_validation.py,dense_final_test.py,dense_test_secondary.py,behavioral_full_training.py,behavioral_temporal_pilot.py,behavioral_validation.py,student_relative_behavior.py,cmose_temporal_pretrain.py,cmose_transfer_pilot.py,help_structured_learning.py,capra_final.py,engageguard_bottleneck_audit.py,openface_fast_benchmark.py}` | Tracked |
| Reproducibility scripts (earlier) | `experiments/{architecture_experiments.py,spatial_baselines.py,dino_experiments.py,geometry_experiments.py,fusion_nested_selection.py,fusion_reliability.py,fusion_locked_evaluation.py,ordinal_experiments.py,multitask_experiment.py,raw_finetune.py,prepare_raw_frames.py,temporal_experiments.py,anomaly_hybrid.py,auxiliary_spatial.py,cmose_grouped.py,continuous_capture.py,evaluate_deviations.py,feature_review_experiments.py,feature_review_experiments_fixed.py,mc3_local_adaptation.py,residual_supcon_pilot.py,video_encoder_pilot.py,video_replay_benchmark.py,videomae_local_pilot.py}` | Tracked |
| Runtime, benchmark & parity scripts | `src/models/{dense_runtime.py,dense_worker.py,live_geometry_worker.py,live_score_worker.py,live_sampling.py,visual_signals.py,dense_system_benchmark.py}`, `tests/{benchmark_observation.py,visual_fixture_acceptance.py,replay_acceptance.py,observation_quality.py}` | Tracked |
