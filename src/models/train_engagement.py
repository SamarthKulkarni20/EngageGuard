
from pathlib import Path
import argparse
import json
import random

import torch
from torch import nn
from torch.utils.data import DataLoader, Subset
from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
from tqdm import tqdm
from sklearn.metrics import balanced_accuracy_score, f1_score

from src.data_pipeline.dataset import EngagementFrameDataset


CLASS_NAMES = ["Very low", "Low", "High", "Very high"]


def train_engagement(
    splits_dir: Path,
    output_dir: Path,
    epochs: int = 5,
    batch_size: int = 16,
    learning_rate: float = 1e-3,
    seed: int = 42,
    device: str = "cpu",
    max_train_samples: int = 4000,
    max_val_samples: int = 1200,
) -> Path:
    random.seed(seed)
    torch.manual_seed(seed)

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is unavailable.")

    device_obj = torch.device(device)
    output_dir.mkdir(parents=True, exist_ok=True)

    train_data = EngagementFrameDataset(
        splits_dir / "train" / "manifest.csv", train=True
    )
    val_data = EngagementFrameDataset(
        splits_dir / "validation" / "manifest.csv", train=False
    )

    def make_subset(dataset, limit, subset_seed):
        if limit <= 0 or limit >= len(dataset):
            return dataset
        indices = random.Random(subset_seed).sample(
            range(len(dataset)), limit
        )
        return Subset(dataset, indices)

    train_subset = make_subset(train_data, max_train_samples, seed)
    val_subset = make_subset(val_data, max_val_samples, seed + 1)

    # Calculate class frequencies from the training subset.
    train_labels = [train_subset[i]["label"].item()
                    for i in range(len(train_subset))]
    counts = torch.bincount(
        torch.tensor(train_labels), minlength=4
    ).float()

    # Inverse-frequency weights, normalized to mean 1.
    class_weights = counts.sum() / (4 * counts.clamp(min=1))
    class_weights = class_weights / class_weights.mean()

    print("Training class counts:", counts.int().tolist())
    print("Training weights:", [round(x, 3) for x in class_weights.tolist()])
    train_loader = DataLoader(
        train_subset, batch_size=batch_size,
        shuffle=True, num_workers=0
    )
    val_loader = DataLoader(
        val_subset, batch_size=batch_size,
        shuffle=False, num_workers=0
    )

    model = mobilenet_v2(weights=MobileNet_V2_Weights.DEFAULT)

    for parameter in model.features.parameters():
        parameter.requires_grad = False

    for parameter in model.features[-3:].parameters():
        parameter.requires_grad = True

    model.classifier[1] = nn.Linear(model.last_channel, 4)
    model = model.to(device_obj)

    criterion = nn.CrossEntropyLoss(
        weight=class_weights.to(device_obj)
    )

    optimizer = torch.optim.Adam([
        {"params": model.features[-3:].parameters(), "lr": 1e-5},
        {"params": model.classifier.parameters(), "lr": learning_rate},
    ])
    for parameter in model.features.parameters():
        parameter.requires_grad = False

    model.classifier[1] = nn.Linear(model.last_channel, 4)
    model = model.to(device_obj)

    criterion = nn.CrossEntropyLoss(
        weight=class_weights.to(device_obj)
    )
    optimizer = torch.optim.Adam(
        model.classifier.parameters(), lr=learning_rate
    )

    best_score = -1.0
    checkpoint_path = output_dir / "best_model.pt"
    history = []

    for epoch in range(epochs):
        model.train()
        train_loss_sum = 0.0
        train_correct = 0
        train_total = 0

        for batch in tqdm(
            train_loader, desc=f"Train {epoch + 1}/{epochs}"
        ):
            images = batch["image"].to(device_obj)
            labels = batch["label"].to(device_obj)

            optimizer.zero_grad()
            logits = model(images)
            loss = criterion(logits, labels)
            loss.backward()
            optimizer.step()

            train_loss_sum += loss.item() * labels.size(0)
            train_correct += (
                logits.argmax(1) == labels
            ).sum().item()
            train_total += labels.size(0)

        train_loss = train_loss_sum / max(train_total, 1)
        train_accuracy = train_correct / max(train_total, 1)

        model.eval()
        val_loss_sum = 0.0
        val_total = 0
        all_true = []
        all_pred = []

        with torch.no_grad():
            for batch in tqdm(
                val_loader, desc=f"Validate {epoch + 1}/{epochs}"
            ):
                images = batch["image"].to(device_obj)
                labels = batch["label"].to(device_obj)

                logits = model(images)
                loss = criterion(logits, labels)
                predictions = logits.argmax(1)

                val_loss_sum += loss.item() * labels.size(0)
                val_total += labels.size(0)
                all_true.extend(labels.cpu().tolist())
                all_pred.extend(predictions.cpu().tolist())

        val_loss = val_loss_sum / max(val_total, 1)
        val_accuracy = sum(
            a == b for a, b in zip(all_true, all_pred)
        ) / max(val_total, 1)

        balanced_acc = balanced_accuracy_score(all_true, all_pred)
        macro_f1 = f1_score(
            all_true, all_pred, labels=[0, 1, 2, 3],
            average="macro", zero_division=0
        )

        metrics = {
            "epoch": epoch + 1,
            "train_loss": train_loss,
            "train_accuracy": train_accuracy,
            "validation_loss": val_loss,
            "validation_accuracy": val_accuracy,
            "validation_balanced_accuracy": balanced_acc,
            "validation_macro_f1": macro_f1,
        }
        history.append(metrics)
        print(json.dumps(metrics, indent=2))

        # Select using macro F1, which accounts for all four classes.
        if macro_f1 > best_score:
            best_score = macro_f1
            torch.save(
                {
                    "model_state_dict": model.state_dict(),
                    "architecture": "mobilenet_v2",
                    "num_classes": 4,
                    "class_names": CLASS_NAMES,
                    "image_size": 224,
                    "mean": [0.485, 0.456, 0.406],
                    "std": [0.229, 0.224, 0.225],
                    "best_validation_accuracy": val_accuracy,
                    "best_validation_balanced_accuracy": balanced_acc,
                    "best_validation_macro_f1": macro_f1,
                    "epoch": epoch + 1,
                },
                checkpoint_path,
            )

    (output_dir / "training_history.json").write_text(
        json.dumps(history, indent=2), encoding="utf-8"
    )

    print(f"Best checkpoint: {checkpoint_path}")
    print(f"Best validation macro F1: {best_score:.4f}")
    return checkpoint_path


def build_parser():
    parser = argparse.ArgumentParser(
        description="Train a MobileNetV2 engagement classifier."
    )
    parser.add_argument(
        "--splits-dir", type=Path,
        default=Path(r"D:\EngageGuardData\processed\daisee")
    )
    parser.add_argument("--output-dir", type=Path, default=Path("models"))
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--max-train-samples", type=int, default=4000)
    parser.add_argument("--max-val-samples", type=int, default=1200)
    return parser


def main():
    args = build_parser().parse_args()
    train_engagement(
        splits_dir=args.splits_dir,
        output_dir=args.output_dir,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        seed=args.seed,
        device=args.device,
        max_train_samples=args.max_train_samples,
        max_val_samples=args.max_val_samples,
    )


if __name__ == "__main__":
    main()
