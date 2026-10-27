
"""Inspect dataset files without modifying the raw dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFAULT_DATASET_ROOT = Path("data") / "raw" / "daisee"

VIDEO_EXTENSIONS = {".avi", ".mp4", ".mov", ".mkv"}
ANNOTATION_EXTENSIONS = {".csv", ".xlsx", ".xls", ".txt"}


def inspect_dataset(dataset_root: Path) -> dict:
    """Return a JSON-serialisable report of dataset files."""
    dataset_root = dataset_root.resolve()

    if not dataset_root.exists():
        raise FileNotFoundError(
            f"Dataset directory not found: {dataset_root}\n"
            "Download and extract DAiSEE into data/raw/daisee first."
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

    annotations = [
        path for path in files
        if path.suffix.lower() in ANNOTATION_EXTENSIONS
    ]

    report = {
        "dataset_root": str(dataset_root),
        "total_files": len(files),
        "video_count": len(videos),
        "annotation_count": len(annotations),
        "video_extensions": sorted(
            {path.suffix.lower() for path in videos}
        ),
        "annotation_files": [
            {
                "path": str(path.relative_to(dataset_root)),
                "size_bytes": path.stat().st_size,
            }
            for path in annotations
        ],
        "sample_video_paths": [
            str(path.relative_to(dataset_root))
            for path in videos[:10]
        ],
        "top_level_items": sorted(
            path.name for path in dataset_root.iterdir()
        ),
    }

    print(json.dumps(report, indent=2))
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect a dataset without modifying its files."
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
    inspect_dataset(args.dataset_root)


if __name__ == "__main__":
    main()
