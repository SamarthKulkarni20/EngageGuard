# EngageGuard

EngageGuard is a Windows instructor workspace for a controlled adult-volunteer demonstration. It combines a frozen engagement predictor, sampled visual measurements and optional meeting-page keyboard and sound reports. All observations require human interpretation. They cannot establish attention, intent or misconduct.

## Start on the configured laptop

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
& '.\Start EngageGuard.cmd'
```

Leave the launcher open. It opens **Meetings** in the private workspace at loopback port 8541 using a single-use ticket. Students use the guest invitation. Only the guest gateway on 8765 is forwarded by the saved tunnel. End the meeting for everyone before closing the launcher.

- [Demo and one-minute phone check](docs/DEMO_INSTRUCTIONS.md) · [First-time setup](docs/FIRST_TIME_SETUP.md) · [Application guide](docs/APPLICATION.md)
- [Final system verification and benchmarks](docs/FINAL_SYSTEM_VERIFICATION.md) · [Release checklist and exact staging commands](docs/RELEASE_CHECKLIST.md)
- [Research handover for the paper, project report and viva](docs/FINAL_RESEARCH_HANDOVER.md)
- [Behavioural analysis](docs/BEHAVIOURAL_ANALYSIS.md) · [Guard verification](docs/GUARD_VERIFICATION.md) · [Known limitations](docs/KNOWN_LIMITATIONS.md)

The live model still uses 32 scheduled samples per ten seconds and requires 24 valid single-face detections. The independent visual clock targets 10 Hz and reports reduced coverage. Guard starts disabled and requires separate opt-ins. The instructor can acknowledge and review reports in **Live analytics** and export derived records under **Observed sessions**.

The application uses three Python 3.11 environments, local frozen assets, LiveKit Cloud and the configured guest tunnel. The root requirements file belongs to the earlier research setup. Restore the versions and assets in the verification guide before using a new machine. Keep credentials, media, history, weights and research data out of release staging.

## Research status

The deployed model is logistic regression on 156 summaries of MediaPipe facial coefficients. Earlier recurrent networks and appearance-based fusion were experiments. The dense candidate passed the training-fold comparison and missed both validation advancement checks. The original test decoding audit failed. Report the later 1,784-clip results only as a secondary diagnostic. The [research handover](docs/FINAL_RESEARCH_HANDOVER.md) includes the evidence, comparison tables and uncertainty intervals.

## Historical research notes

<details>
<summary>Original Stage 1 planning and dashboard setup</summary>

These preserved notes describe an earlier stage. Use the guides above for the current application and verification status.

College mini-project: a **student-conditioned engagement and integrity-risk analyzer** with an explainable instructor dashboard.

The **instructor dashboard** (Section 2) runs now on deterministic synthetic demo data, or on an uploaded prediction-results CSV. The engagement **training pipeline** (Section 1) is still stubbed and has not been trained.

DAiSEE engagement labels are **not** cheating labels. This project will not invent cheating ground truth. A later anomaly module will flag unusual patterns for human review.

## Planned pipeline

1. Inspect and validate the local DAiSEE tree (schema discovered from files, not assumed).
2. Use the **engagement** annotation only (four intensity levels, mapping confirmed from the files).
3. Create leakage-safe, subject-independent train / validation / test clip splits.
4. Sample a small number of frames per clip.
5. Train pretrained **MobileNetV2** (torchvision) with a new classification head.
6. Evaluate on the held-out **test** split (validation is for model selection only).
7. Expose a stable frame/clip inference API.
8. Keep student-baseline anomaly scoring separate from the classifier.

Training is CPU-capable for smoke tests. A full run can later use a GPU on Google Colab. Training does not start when you install packages.

## Repository layout

```
EngageGuard/
├── data/
│   ├── raw/              # put DAiSEE under data/raw/daisee/ (not in Git)
│   ├── processed/        # sampled frames + metadata
│   └── splits/           # clip manifests
├── app.py                # Streamlit instructor dashboard
├── docs/
│   ├── dashboard_contract.md
│   └── system_architecture.md
├── models/               # saved checkpoints (not in Git)
├── notebooks/
├── src/
│   ├── anomaly/          # student baseline scoring (separate module)
│   ├── dashboard/        # CSV contract, demo data, loaders
│   ├── data_pipeline/    # inspect, validate, split, frames, dataset
│   └── models/           # train, evaluate, predict
├── tests/
├── requirements.txt
├── pytest.ini
└── README.md
```

## Requirements

- Windows PowerShell
- Python **3.11** (this machine already has 3.11.9)
- A virtual environment (do not install packages globally)

PyTorch is pinned to official **CPU** wheels so the project runs without CUDA. Other packages come from PyPI.

## Setup (PowerShell)

From the project root `C:\Users\user\Desktop\EngageGuard`.

A `.venv` with Python 3.11 already exists here. Reuse it:

```powershell
Set-Location C:\Users\user\Desktop\EngageGuard
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If execution policy blocks `Activate.ps1` in this session only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

If you prefer a fresh environment instead of the existing `.venv`:

```powershell
Set-Location C:\Users\user\Desktop\EngageGuard
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Install can take several minutes (PyTorch CPU wheel). Do not use `pip install` without the venv activated.

## Verify the environment

With `.venv` activated, from the project root:

```powershell
python --version
python -c "import sys; print(sys.executable)"
python -c "import torch, torchvision, cv2, pandas, numpy, sklearn, PIL, matplotlib, tqdm, pytest; print('torch', torch.__version__, 'cuda', torch.cuda.is_available()); print('torchvision', torchvision.__version__)"
python -m src.data_pipeline.inspect_dataset --help
python -m pytest tests/test_foundation.py tests/test_dashboard_schema.py
```

Expected:

- `python --version` is `Python 3.11.x`
- `sys.executable` points at `EngageGuard\.venv\Scripts\python.exe`
- `cuda` may be `False` on this machine; that is acceptable
- `--help` prints the inspect CLI (the command itself is still a stub)
- `pytest` collects and passes `test_foundation.py`

If `pip install` fails, copy the full error text before changing versions.

## Instructor dashboard

The dashboard does not require DAiSEE or trained weights. It never writes uploaded CSVs to disk.

With `.venv` activated, from the project root:

```powershell
python -m pip install -r requirements.txt
python -m pytest tests/test_dashboard_schema.py
python -m streamlit run app.py
```

Then open the URL Streamlit prints (usually `http://localhost:8501`).

- Default source: **Synthetic demo data**, with a visible DEMO MODE warning.
- Alternative: **Upload prediction results (CSV)** matching `docs/dashboard_contract.md`.
- Filters in the sidebar apply to metrics, charts, the review queue and the table.
- Download exports the **currently filtered** rows only.

Do not read demo metrics as model accuracy. Evaluation scores are not shown on this dashboard.

## What is not implemented yet

| Stage | Module | Status |
| --- | --- | --- |
| 3 | `inspect_dataset.py`, `validate_dataset.py` | stub |
| 4–5 | engagement mapping, `split_dataset.py` | stub |
| 6 | `extract_frames.py`, `dataset.py` | stub |
| 7–8 | `train_engagement.py`, `evaluate_engagement.py` | stub |
| 9 | `predict_engagement.py` | stub |
| 10 | `student_baseline.py` | stub |
| — | Streamlit dashboard | Section 2 implemented (demo / CSV upload) |

Place DAiSEE under `data/raw/daisee/` when you have it. Do not commit videos or checkpoints.

## Google Colab (later)

On Colab with a GPU, install the default CUDA PyTorch build from that environment instead of the `+cpu` pins in `requirements.txt`. Keep the rest of the scientific stack the same. Do not start a full training run until Stage 7 is implemented and the dataset is validated.

</details>
