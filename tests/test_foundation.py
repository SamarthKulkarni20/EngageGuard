"""Checks that the Stage 1 tree exists. Does not require PyTorch."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_expected_directories_exist() -> None:
    expected = [
        ROOT / "src" / "data_pipeline",
        ROOT / "src" / "models",
        ROOT / "src" / "anomaly",
        ROOT / "src" / "dashboard",
        ROOT / "tests",
        ROOT / "notebooks",
        ROOT / "docs",
        ROOT / "data" / "raw",
        ROOT / "data" / "processed",
        ROOT / "data" / "splits",
        ROOT / "models",
    ]
    missing = [str(path) for path in expected if not path.is_dir()]
    assert missing == [], f"Missing directories: {missing}"


def test_expected_source_files_exist() -> None:
    expected = [
        ROOT / "requirements.txt",
        ROOT / ".gitignore",
        ROOT / "README.md",
        ROOT / "docs" / "system_architecture.md",
        ROOT / "src" / "data_pipeline" / "inspect_dataset.py",
        ROOT / "src" / "data_pipeline" / "validate_dataset.py",
        ROOT / "src" / "data_pipeline" / "split_dataset.py",
        ROOT / "src" / "data_pipeline" / "extract_frames.py",
        ROOT / "src" / "data_pipeline" / "dataset.py",
        ROOT / "src" / "models" / "train_engagement.py",
        ROOT / "src" / "models" / "evaluate_engagement.py",
        ROOT / "src" / "models" / "predict_engagement.py",
        ROOT / "src" / "anomaly" / "student_baseline.py",
        ROOT / "src" / "dashboard" / "schema.py",
        ROOT / "app.py",
        ROOT / "docs" / "dashboard_contract.md",
    ]
    missing = [str(path) for path in expected if not path.is_file()]
    assert missing == [], f"Missing files: {missing}"


def test_inspect_cli_help_is_wired() -> None:
    from src.data_pipeline.inspect_dataset import build_parser

    parser = build_parser()
    help_text = parser.format_help()
    assert "--dataset-root" in help_text
