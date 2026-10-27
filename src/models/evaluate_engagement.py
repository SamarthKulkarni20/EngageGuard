
from pathlib import Path
import argparse
import json

import torch
from torch import nn
from torch.utils.data import DataLoader, Subset
from torchvision.models import mobilenet_v2
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from tqdm import tqdm

from src.data_pipeline.dataset import EngagementFrameDataset


CLASS_NAMES = ["Very low", "Low", "High", "Very high"]


def evaluate_engagement(
    checkpoint_path: Path,
    split: str = "test",
    splits_dir: Path = Path(r"D:\EngageGuardData\processed\daisee"),
    batch_size: int = 16,
    device: str = "cpu",
    max_samples: int = 0,
) -> dict:
    checkpoint_path = Path(checkpoint_path)

    if not checkpoint_path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {checkpoint_path}")

    if split not in {"validation", "val", "test"}:
        raise ValueError("Split must be 'validation', 'val', or 'test'.")

    split_name = "validation" if split in {"validation", "val"} else "test"

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but unavailable.")

    device_obj = torch.device(device)
    checkpoint = torch.load(
    checkpoint_path,
    map_location=device_obj,
    weights_only=False,
)

    model = mobilenet_v2(weights=None)
    model.classifier[1] = nn.Linear(model.last_channel, 4)
    model.load_state_dict(checkpoint["model_state_dict"])
    model.to(device_obj)
    model.eval()

    dataset = EngagementFrameDataset(
        Path(splits_dir) / split_name / "manifest.csv",
        train=False,
    )

    if max_samples > 0:
        dataset = Subset(dataset, range(min(max_samples, len(dataset))))

    loader = DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=False,
        num_workers=0,
    )

    y_true, y_pred = [], []

    with torch.inference_mode():
        for batch in tqdm(loader, desc=f"Evaluating {split_name}"):
            images = batch["image"].to(device_obj)
            labels = batch["label"]

            predictions = model(images).argmax(dim=1).cpu()

            y_true.extend(labels.tolist())
            y_pred.extend(predictions.tolist())

    labels = [0, 1, 2, 3]
    report = classification_report(
        y_true,
        y_pred,
        labels=labels,
        target_names=CLASS_NAMES,
        output_dict=True,
        zero_division=0,
    )

    results = {
        "checkpoint": str(checkpoint_path),
        "split": split_name,
        "samples_evaluated": len(y_true),
        "accuracy": accuracy_score(y_true, y_pred),
        "balanced_accuracy": balanced_accuracy_score(y_true, y_pred),
        "macro_f1": f1_score(
            y_true, y_pred, labels=labels, average="macro", zero_division=0
        ),
        "class_names": CLASS_NAMES,
        "classification_report": report,
        "confusion_matrix": confusion_matrix(
            y_true, y_pred, labels=labels
        ).tolist(),
    }

    print(json.dumps(results, indent=2))
    return results


def build_parser():
    parser = argparse.ArgumentParser(
        description="Evaluate a saved engagement classifier."
    )
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument(
        "--split",
        choices=("validation", "val", "test"),
        default="test",
    )
    parser.add_argument(
        "--splits-dir",
        type=Path,
        default=Path(r"D:\EngageGuardData\processed\daisee"),
    )
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument(
        "--max-samples",
        type=int,
        default=0,
        help="Maximum frames to evaluate; 0 evaluates the entire split.",
    )
    return parser


def main():
    args = build_parser().parse_args()
    evaluate_engagement(
        checkpoint_path=args.checkpoint,
        split=args.split,
        splits_dir=args.splits_dir,
        batch_size=args.batch_size,
        device=args.device,
        max_samples=args.max_samples,
    )


if __name__ == "__main__":
    main()
