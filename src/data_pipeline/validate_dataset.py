
"""Validate dataset files without modifying the raw dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.data_pipeline.inspect_dataset import (
    DEFAULT_DATASET_ROOT,
    VIDEO_EXTENSIONS,
)


def validate_dataset(dataset_root: Path) -> dict:
    """Check dataset availability and basic video-file consistency."""
    dataset_root = dataset_root.resolve()

    if not dataset_root.exists():
        raise FileNotFoundError(
            f"Dataset directory not found: {dataset_root}\n"
            "Download and extract DAiSEE before validating it."
        )

    if not dataset_root.is_dir():
        raise NotADirectoryError(
            f"Dataset root is not a directory: {dataset_root}"
        )

    files = [path for path in dataset_root.rglob("*") if path.is_file()]
    videos = [
        path for path in files
        if path.suffix.lower() in VIDEO_EXTENSIONS
    ]

    empty_videos = [
        str(path.relative_to(dataset_root))
        for path in videos
        if path.stat().st_size == 0
    ]

    report = {
        "dataset_root": str(dataset_root),
        "total_files": len(files),
        "video_count": len(videos),
        "empty_video_files": empty_videos,
        "status": (
            "No video files found"
            if not videos
            else "Validation completed; annotation checks pending"
        ),
        "notes": [
            "Annotation labels and duplicate records will be checked "
            "after the actual annotation format is inspected.",
            "Zero-byte checks do not confirm that a video is decodable.",
        ],
    }

    print(json.dumps(report, indent=2))
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate dataset files without modifying them."
    )
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=DEFAULT_DATASET_ROOT,
        help="Dataset directory (default: data/raw/daisee).",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    validate_dataset(args.dataset_root)


if __name__ == "__main__":
    main()
