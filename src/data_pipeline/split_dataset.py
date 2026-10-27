"""Create leakage-safe train, validation, and test clip manifests.

Stage 5 will split by subject (or the strongest available group id) so that
frames from the same clip never appear in more than one split.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def split_dataset(
    dataset_root: Path,
    output_dir: Path,
    seed: int = 42,
) -> dict:
    """Write split manifests and return clip/class counts per split.

    Raises:
        NotImplementedError: until Stage 5 is implemented.
        ValueError: if a valid group-based split cannot be constructed.
    """
    raise NotImplementedError(
        "split_dataset is not implemented yet (Stage 5). "
        "It will refuse a random frame-level split if group ids are missing."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create subject-independent train/val/test manifests."
    )
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=Path("data") / "raw" / "daisee",
        help="Path to the dataset root.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data") / "splits",
        help="Directory for clip manifests (default: data/splits).",
    )
    parser.add_argument("--seed", type=int, default=42, help="RNG seed.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    split_dataset(args.dataset_root, args.output_dir, seed=args.seed)


if __name__ == "__main__":
    main()
