# EngageGuard research and engineering handover

20 December 2026 · Controlled adult-volunteer demonstration · Windows CPU deployment

## Claim suitable for the abstract

EngageGuard explores whether denser facial measurements can help an instructor prioritise short video windows for review when lower engagement ratings are rare. It combines a frozen classifier, independently sampled visual measurements and optional meeting-page activity reports. On a **secondary diagnostic** evaluation of 1,784 DAiSEE clips, ranking the top 356 found 53 of 88 lower-rated clips. The fixed threshold found 27 and produced 61 false positives. The candidate had missed its validation advancement criteria, and the original test decoding audit failed. These results support further study of review prioritisation. They establish neither reliable individual assessment nor detection of misconduct.

For a presentation, separate three questions. How well did a model rank annotated clips? Did the meeting software preserve the frozen computation while enforcing permission? How accurately did physical devices measure blinks, pose and sound? The first has qualified retrospective evidence. The second has engineering tests. The third still needs a labelled study.

## 1. Research objective and data

The target is the engagement annotation of a short video. The other DAiSEE dimensions are boredom, confusion and frustration. Each dimension has four levels. The [DAiSEE paper by Gupta, D’Cunha, Awasthi and Balasubramanian](https://arxiv.org/abs/1609.01885) and the [dataset maintainers](https://people.iith.ac.in/vineethnb/resources/daisee/index.html) describe 9,068 clips from 112 participants. Use the actual manifest denominators below for this implementation. The difference from the published total has no verified explanation in this audit.

| Local split | Clips | Subjects | Level 0 | Level 1 | Level 2 | Level 3 | Lower (0 or 1) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Training | 5,358 | 69 | 34 | 213 | 2,617 | 2,494 | 247 (4.61%) |
| Validation | 1,429 | 19 | 23 | 143 | 813 | 450 | 166 (11.62%) |
| Test | 1,784 | 21 | 4 | 84 | 882 | 814 | 88 (4.93%) |
| Total | 8,571 | 109 | 61 | 440 | 4,312 | 3,758 | 501 (5.85%) |

The three processed manifests had zero pairwise overlap in subject IDs and clip IDs. Clips from one person remain correlated. Repeated development on the same folds and prior inspection of validation and test results limit generalisation claims even with disjoint people. Lower ratings form the positive class for reporting. The saved predictor encodes that class as **0** and higher ratings as **1**. No training label describes cheating, keyboard use, sound or a student's intentions.

**Metrics.** Average precision (AP) sums precision weighted by increments in recall over the ranking, following [scikit-learn’s AP definition](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html). ROC AUC measures ranking across classes. Balanced accuracy (BA) averages sensitivity and specificity. Macro F1 averages the two class F1 scores. Precision and recall below refer to lower ratings. Review recall at 20% (R@20) counts positives in the highest-scoring fifth divided by all positives. P@20 divides by the review budget. Threshold results and fixed-budget results answer different questions. AP and budget yield depend on prevalence.

## 2. What was tried

These are historical experiments. The runtime loads only the estimator in section 3. All result directory names here are relative to `experiments/results/`. The saved reports are local research evidence excluded from Git.

| Experiment | Recorded outcome | Interpretation |
| --- | --- | --- |
| Eight-frame, 1,280-dimensional [MobileNetV2](https://arxiv.org/abs/1801.04381) features, MLP and [GRU](https://arxiv.org/abs/1406.1078) variants | Validation AP by seed 42 / 123 / 2026 was MLP 0.1525 / 0.1620 / 0.1669, GRU 0.1591 / 0.1538 / 0.1665, bidirectional GRU 0.1750 / 0.1524 / 0.1697, shuffled control 0.1789 / 0.1518 / 0.1624 and 12-step bidirectional GRU 0.1724 / 0.1516 / 0.1716. | Shuffling sometimes matched or exceeded ordered input. No consistent temporal advantage across seeds. See `arch_*_seed*/best_validation.json`. |
| Loss and sampling experiments | Seed 42 validation AP for BCE, weighted BCE, weighted sampler and focal loss was 0.1649, 0.1598, 0.1641 and 0.1571 respectively. Frozen and fine-tuned raw-image runs gave 0.1648 and 0.1681. | Single-seed comparisons. Other pilots explored ordinal and multitask targets. |
| Appearance and motion | MobileNet mean 0.17684, [DINOv2](https://arxiv.org/abs/2304.07193) mean 0.19375, motion alone 0.13497, mean plus motion 0.18963 validation AP. | See `dino_compare_20261208_170848_661321/`. |
| Geometry and fusion | Geometry 0.22655, quality alone 0.11647, historical fusion 0.24475 validation AP. | See `geometry_compare_20261208_172608_107414/` and `fusion_nested_20261209_042035_105670/selection.json`. The historical control combines a 384-dimensional DINOv2 mean with 24 geometry features. |
| Enriched dense pilot | 988 training clips, 247 lower, 67 subjects. Mean fold AP for control, sparse facial features, sparse fusion, dense facial features and dense fusion was 0.3816, 0.4788, 0.4417, 0.5589 and 0.5051. | `dense_behavioral_pilot_20261209_104540_848585/evaluation.json`. Enrichment changes prevalence. Do not compare these AP values directly with the full split. |

Further development included CMOSE transfer (enriched pilot AP 0.4049 from scratch, 0.4495 transfer, 0.5540 transfer fusion), a simulated personal-reference query (0.1248 relative versus 0.1525 absolute, chronology unverified), structured learning (0.1392 versus 0.1440 direct multitask) and a capacity-oriented swap loss (0.1261 versus 0.1919 dense). These runs used different protocols. The last run did not advance or save a replacement candidate. See `cmose_transfer_pilot_20261209_154104_354939/`, `student_relative_behavior_20261209_155125_595349/`, `help_structured_20261210_130856_110728/` and `capra_final_20261210_133818_808207/`.

### Full training comparison

The dense study reused three subject-disjoint outer development folds. Within each outer training portion, three shuffled stratified group folds (seed 100 + fold index) produced out-of-fold predictions for macro-F1 threshold selection. A final threshold came from pooled training out-of-fold predictions and the candidate was refit on the training split. These are **means of training fold results**, separate from validation and test. Sparse extraction used up to eight cached JPEGs. Dense extraction sampled 32 positions in native video. The comparison changes source representation as well as sample count.

| Representation | AP | ROC AUC | BA | Macro F1 | R@20 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Historical control | 0.11781 | 0.66793 | 0.57105 | 0.55153 | 0.37284 |
| Sparse facial | 0.14722 | 0.68733 | 0.55913 | 0.56820 | 0.47033 |
| Sparse fusion | 0.14862 | 0.68386 | 0.58809 | 0.57587 | 0.43306 |
| **Dense facial** | **0.19194** | **0.72364** | **0.59950** | **0.58072** | **0.52884** |
| Dense fusion | 0.16864 | 0.71865 | 0.58346 | 0.57706 | 0.48038 |

The training gate required gains over matched sparse features of at least 3 percentage points AP and 5 points R@20, BA loss at most 2 points, AP wins in at least two folds, worst AP loss at most 2 points and better mean AP than the best sparse option. Dense facial features gained 4.47, 5.85 and 4.04 points in AP, R@20 and BA. They won all three folds with a smallest AP gain of 0.28 points. Dense fusion failed the gate. This explains the candidate choice for further evaluation. The application preserves that candidate to reproduce the project’s existing demonstration.

## 3. Frozen method and runtime contract

1. For a ten-second file with F frames, sample native frame indices `floor((i + 0.5) × F / 32)` for i from 0 through 31. In a live window, choose the nearest arrival to the midpoint within each slot. A slot with no valid input remains missing. Correct camera orientation before detection.
2. Run [MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker/python) in IMAGE mode with capacity for two faces. Accept exactly one face and 52 finite coefficients in [0, 1] in the frozen alphabetical order. Preserve missing rows in the 32 × 52 array.
3. For each coefficient compute the mean, population standard deviation and mean absolute change between adjacent original usable slots. Never bridge a missing slot. Concatenate three ordered blocks of 52. The pipeline imputes missing feature values using training medians with empty features retained, then standardises the 156 inputs.
4. The saved [logistic regression](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.LogisticRegression.html) uses C = 0.01, maximum 1,000 iterations, random state 42 and scikit-learn 1.5.2. The displayed score is the uncalibrated class-0 probability. The exact decision is `1 - score < 0.8375002814657821`. Preserve the strict comparison.
5. The live application requires at least 24 usable rows. At 23 the score and threshold flag are null. The separate review queue budgets the floor of 20% of all windows, excludes unscored candidates and breaks ties by clip ID. A threshold flag and a position in the queue can differ.
6. Optional personal comparison uses 10–30 explicitly approved reference observations. For left and right eye blink, jaw opening and inner brow raise, compare against the fixed median and 1.4826-scaled median absolute deviation. A sustained deviation uses the 3.5 cutoff and three observations in the same direction. This is contextual review information. It does not retrain the model.

The runtime authority is [dense_runtime.py](../src/models/dense_runtime.py). The frozen `candidate.joblib` SHA-256 is `7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a`. Older temporal entries in `experiments/registry.json` and legacy PyTorch weights describe separate work. Neither the faster visual grid, EAR, movement, activity reports nor the personal reference changes any classifier input.

## 4. Validation and the test protocol deviation

### Previously inspected validation set

| Model | AP | ROC AUC | BA | Macro F1 | Recall | Precision | R@20 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical fusion | 0.244745 | 0.687896 | 0.628051 | 0.575386 | 0.469880 | 0.224138 | 0.421687 |
| Sparse fusion | 0.214169 | 0.697154 | 0.650633 | 0.595177 | 0.500000 | 0.248502 | 0.439759 |
| Dense facial | 0.231551 | 0.718642 | 0.602011 | 0.584907 | 0.343373 | 0.244635 | 0.409639 |

**The candidate failed both validation advancement comparisons.** Against historical fusion it lost 1.32 points AP, 1.20 points R@20 and 2.60 points BA despite a higher ROC AUC. The dense confusion counts were TP 57, FP 176, FN 109 and TN 1,087. Do not describe deployment as evidence that it won validation.

### Secondary test diagnostic only

The original protocol allowed at most 1% of clips to have a decode problem. **19/1,784 (1.065%) failed**, each missing one sample and all from one subject. The original gate remains failed. A separate documented diagnostic retained every clip with existing missing values, thresholds and weights. It required the exact observed exception and at least 99% usable single-face coverage. Coverage was 99.8914% and no clip fell below 24 samples. The operational 24-sample rule therefore explains no exclusions here. This was a historically inspected test population. It cannot serve as independent confirmation.

| Model | AP | ROC AUC | BA | Macro F1 | Recall | Precision | R@20 | P@20 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical fusion | 0.141285 | 0.705483 | 0.577803 | 0.572598 | 0.204545 | 0.178218 | 0.431818 | 0.106742 |
| Dense facial | 0.202671 | 0.795026 | 0.635426 | 0.635426 | 0.306818 | 0.306818 | 0.602273 | 0.148876 |

Dense threshold counts were TP 27, FP 61, FN 61 and TN 1,635. Accuracy was 93.16% against 95.07% for always predicting the majority. The fixed review budget captured 53/88 versus 38/88, with 303 of the 356 dense selections outside the lower class. Only R@20 reached its 0.60 target. BA and macro F1 each missed 0.70, recall missed 0.65, precision missed 0.40 and ROC AUC missed 0.80.

Paired subject resampling used 1,000 draws with seed 2026. Percentile 95% intervals conditional on fixed predictions were AP [0.10275, 0.27295], ROC AUC [0.70555, 0.84946], BA [0.54685, 0.70723], macro F1 [0.55680, 0.67692], recall [0.11289, 0.48036], precision [0.16667, 0.37069] and R@20 [0.42853, 0.70876]. Dense minus historical fusion intervals included zero for AP [−0.00531, 0.10664] and R@20 [−0.01734, 0.32761]. The small subject count and lack of refitting in this bootstrap limit inference about future cohorts.

## 5. Application architecture and privacy

```text
Instructor Windows account → single-use entry ticket → Streamlit Studio (loopback 8541)
    → managed Python session → room creation, scoped tokens and shutdown
Guest browser → saved ngrok HTTPS origin → aiohttp gateway (loopback 8765)
    → Meet assets, health, invitation redemption, Guard status and reports
Instructor and guest browsers ↔ LiveKit Cloud ↔ selective camera observer
    → first valid frame → two sampling grids → persistent geometry worker
    → 32 numeric rows → persistent scoring worker → derived snapshot
Guard receipt → same session snapshot → Studio timeline + separate review overlay
    → Observed sessions → observation CSV, Guard CSV and combined JSON
```

The [Windows application guide](APPLICATION.md) covers shared invitations, private instructor access, recovery codes, presentation, local replay and termination. Only the guest gateway is forwarded. Windows DPAPI protects stored settings for the host account. An instructor can host two to four student seats, share a screen, inspect live results and finish the room. Roles and connection instances are separate. The observer uses [LiveKit track subscriptions](https://docs.livekit.io/transport/media/subscribe/) for permitted student cameras. An enabled meeting microphone still sends meeting audio through LiveKit. Student-initiated camera replay stays in the tab for up to 30 seconds. Local video and experimental webcam batches use the geometry environment.

Observation, keyboard and sound start off. A permission change, replaced participant or lost camera invalidates affected work. The observer waits up to ten seconds for startup. The first usable camera frame starts a fixed ten-second capture, independent of face visibility. No extra time is added to fill a blackout. Stop cancels pending work and tunnel retries, closes workers and the gateway and requests revocation and room deletion. Previously completed snapshots and reviews survive withdrawal. Check Cloud cleanup if the host cannot confirm it. Keep derived records, invitations and exports private.

### Visual measurements

A second grid targets 100 samples per window. Shared winners reuse one detection. The [behavioural specification](BEHAVIOURAL_ANALYSIS.md) gives the exact missing-data rules and equations.

- **Blinks.** Both blink coefficients must go from below 0.30 to above 0.65 and back below 0.30. Missing or invalid samples, orientation changes, non-increasing time or gaps over 1.75 nominal periods break the run. Fewer than three consecutive usable samples yields null. Zero means no completed sequence in observed runs. Report valid eye seconds and effective sampling rate with any count.
- **Comparison.** A six-landmark eye aspect ratio motivated by [Soukupová and Čech, CVWW 2016](https://sdrv.si/files/2019/03/CVWW2016_Booklet.pdf#page=16) correlated at −0.9863 with the blink coefficients over 100 paired averages on one unlabelled training clip. Both use the same detector. EAR is a diagnostic only. This comparison measures association, with no event-level accuracy estimate.
- **Head movement.** Validate the 3 × 3 rotation, correct small numerical drift and take the [principal angle](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.transform.Rotation.magnitude.html) of the relative rotation between adjacent valid poses. Average degrees per valid pair. No pairs gives null. Euler angles serve display only. Device motion and sample spacing affect this measure. It cannot estimate gaze.
- **Quality.** Camera coverage, single-face coverage, eye coverage, movement pairs and processing drops have separate denominators. An observation can have a null score and valid independent measurements.

### Guard and instructor review

The meeting page counts visible, non-repeated keydown events outside private and editable controls. A dedicated empty pad handles mobile insertion and deletion through [W3C Input Events](https://www.w3.org/TR/input-events-2/). No key identities, field values or clipboard contents are collected. The local check is excluded. An enabled channel reports aggregate counts over five seconds.

The optional [Web Audio](https://www.w3.org/TR/webaudio-1.0/) analyser samples the current microphone every 250 ms. It computes 10 log10 of mean squared unit-scale amplitude. Five consecutive seconds at or above the selected threshold (default −30 dBFS) produce a warning. Silence, suspension, threshold change or a gap over 500 ms resets progress. Only aggregate level and threshold leave the analyser through Guard. The level cannot identify speech or a source.

A 15-second heartbeat expires after 35 seconds. Admission, participant instance, permission generation and channel revisions protect against stale reports. A stable event ID permits up to three attempts. The host acknowledges an activity after atomic storage and returns the same receipt on an identical retry. A failed write rolls back. Acknowledging an alert in Studio leaves review open. Marking it reviewed closes it. The separate overlay persists across restart and appears in exports. [Guard verification](GUARD_VERIFICATION.md) details failure states and limits.

## 6. Performance and verification evidence

The original four-window queue could retain 150 MiB of normalised frames. Streaming selected frames to persistent CPU workers allows just numbers to enter the live scoring queue. At 12 pending frame jobs, optional samples can be shed. A 16-job ceiling bounds queued RGBA payload at 18.75 MiB, excluding candidates, copies, transport and processes. A late start now defers one due observation until capture finishes.

The experiment used a Windows i5-1135G7 with eight logical processors. Each simulated seat looped 12 authorised 640 × 480 training frames at 15 fps. One ten-second window per seat ran with warmed workers in each fresh process. The control used the retained 3.2 Hz batch protocol. Each cell below gives control → 10 Hz target. CPU is summed driver and worker CPU time as a fraction of wall time across eight processors. Tail is the last inference completion after capture.

| Seats | Effective Hz | Peak driver MiB | Tail seconds | CPU % |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 3.2 → 10.0 | 180.1 → 80.1 | 0.672 → 0.140 | 0.22 → 2.02 |
| 2 | 3.2 → 9.85 | 217.1 → 88.2 | 1.312 → 0.125 | 0.40 → 3.61 |
| 4 | 3.2 → 8.4 | 292.3 → 95.6 | 2.859 → 0.390 | 0.96 → 2.71 |

At four seats mean geometry work rose from 0.607 to 2.119 s per window. More of it ran during capture. The geometry and scoring worker peaks changed from 172.1 to 136.4 and 140.2 to 139.7 MiB respectively. Peaks need not coincide. Four seats reached 5.95 Hz at a 6.4 target and 10.0 Hz at a 15 target. The 10 Hz choice balanced temporal detail and fraction of planned slots delivered. These single runs exclude browsers, actual cameras and network transit. See [all 12 configurations and reproduction commands](FINAL_SYSTEM_VERIFICATION.md).

- **Load.** 28/28 windows scored across the matrix. A separate six-second delay at a 15-second interval caused four deferrals. All 8/8 windows scored with no skips. Long-term endurance remains unknown.
- **Parity.** The rotated training fixture reproduced 32/32 coefficient rows and score delta 0.0, with 100 behavioural samples, 99 motion pairs and 9.9 valid eye seconds. The 24/32 and 23/32 boundary checks passed.
- **Software.** 136 pytest cases, 16 managed-service tests and 19 JavaScript tests passed. The 171 total excludes performance and acceptance runs. Generated signals verified keyboard handling and brief versus sustained audio. Separate browser contexts with real Cloud media yielded three Guard reports across two categories from the consenting seat only. Review, JSON and reopening Studio passed. The public guest health check used saved ngrok. Browser invitations used loopback. Final tunnel cancellation and narrow-screen changes were covered by subsequent automated and local checks.
- **Physical evidence.** The prior phone archive contained three 360 × 640 windows. Each received 32 frames. Usable counts were 28, 1 and 32. Scores were 0.58866, unavailable and 0.25457. Historical movement used Euler differences. The old zero blink fields and empty Guard history lack deliberate event labels and channel activation evidence. No causal diagnosis follows from them. The updated client still needs [phone acceptance](DEMO_INSTRUCTIONS.md).

## 7. Contributions, limitations and proposed work

The engineering contributions are separable from predictive performance. The demonstration preserves a fixed model input while adding a faster visual clock with explicit coverage, runs bounded CPU observation with participant isolation, and connects optional aggregate reports to durable human review. The research contribution is a documented comparison of sparse and dense facial representations, including failed advancement checks and the limits of a review budget. Avoid claims of novelty, classroom effectiveness or sensor accuracy without evidence.

For future work, freeze a protocol before collecting an independent, consented cohort. Predefine decoding failure handling, evaluate calibration and subgroup uncertainty, and report abstention alongside ranking. Obtain synchronised event annotations for blinks, camera-relative rotations and controlled sound conditions on several physical devices. Measure event precision, recall and timing error. Repeat load tests across hardware, network conditions and longer sessions. Evaluate review burden and retention policies with instructors and volunteers. None of those studies was completed in this release. See [known limitations](KNOWN_LIMITATIONS.md).

## 8. Evidence map for the paper and viva

| Use | Source to keep |
| --- | --- |
| Population and methods | `D:\EngageGuardData\processed\daisee\{train,validation,test}\manifest.csv` or equivalent data root. See [population and protocol code](../experiments/active/dense_final_test.py), [pilot extraction](../experiments/active/dense_behavioral_pilot.py) and [full comparison](../experiments/active/dense_behavioral_full.py). |
| Training tables and predictor | `dense_behavioral_full_20261209_130603_175567/` contains `evaluation.json`, `training_oof_predictions.npz` and `candidate.joblib`. Preserve the original extractor and training cache metadata listed in the [runtime inventory](FINAL_SYSTEM_VERIFICATION.md). |
| Validation table | `dense_behavioral_validation_20261209_132436_682941/evaluation.json` and [validation code](../experiments/active/dense_behavioral_validation.py). |
| Test table and uncertainty | Keep `dense_final_test_v1/protocol.json`, the original failed decode audit and `dense_final_test_secondary_v1/{protocol_deviation.json,evaluation.json,test_predictions.npz}` together. See [secondary analysis](../experiments/active/dense_test_secondary.py). Never overwrite the historical run. |
| Implementation and figures | [System verification](FINAL_SYSTEM_VERIFICATION.md), [visual methods](BEHAVIOURAL_ANALYSIS.md), [Guard](GUARD_VERIFICATION.md), [benchmark harness](../tests/benchmark_observation.py) and [parity fixture](../tests/visual_fixture_acceptance.py). Use aggregate tables and diagrams. Keep raw records, personal identifiers, credentials and individual predictions off slides and out of public Git. |

For an IEEE-style report, place the population and target definition before model comparisons. Present the failed validation decision and decoding deviation alongside the secondary table. Put runtime measurements in a separate systems section. For the viva, demonstrate the difference between an unavailable measurement, a measured zero and an acknowledged report. Cite the linked primary works for background and the preserved experiment reports for project-specific numbers.
