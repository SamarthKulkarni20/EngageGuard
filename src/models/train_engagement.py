from pathlib import Path
import argparse
import json
import random
from collections import defaultdict

import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader, Subset, WeightedRandomSampler
from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
from tqdm import tqdm

from src.data_pipeline.dataset import EngagementFrameDataset

CLASS_NAMES = ["Very low", "Low", "High", "Very high"]


class OneFramePerClip(Dataset):
    """Randomly select one frame from each clip on every training epoch."""

    def __init__(self, frame_dataset):
        self.dataset = frame_dataset
        self.groups = defaultdict(list)

        for index, (_, label, clip_id) in enumerate(frame_dataset.samples):
            self.groups[clip_id].append(index)

        self.clip_ids = sorted(self.groups)
        self.labels = {
            clip_id: frame_dataset.samples[self.groups[clip_id][0]][1]
            for clip_id in self.clip_ids
        }

    def __len__(self):
        return len(self.clip_ids)

    def __getitem__(self, index):
        clip_id = self.clip_ids[index]
        frame_index = random.choice(self.groups[clip_id])
        return self.dataset[frame_index]


def evaluate_clips(model, dataset, indices, device, batch_size):
    """Aggregate frame probabilities into one prediction per clip."""
    loader = DataLoader(
        Subset(dataset, indices),
        batch_size=batch_size,
        shuffle=False,
        num_workers=0,
    )

    clip_probabilities = defaultdict(list)
    clip_labels = {}

    model.eval()
    with torch.inference_mode():
        for batch in loader:
            images = batch["image"].to(device)
            probabilities = torch.softmax(model(images), dim=1).cpu()

            for i, clip_id in enumerate(batch["clip_id"]):
                clip_id = str(clip_id)
                clip_probabilities[clip_id].append(probabilities[i])
                clip_labels[clip_id] = int(batch["label"][i])

    y_true, y_pred = [], []

    for clip_id, probabilities in clip_probabilities.items():
        mean_probability = torch.stack(probabilities).mean(dim=0)
        y_true.append(clip_labels[clip_id])
        y_pred.append(int(mean_probability.argmax()))

    return {
        "clips_evaluated": len(y_true),
        "accuracy": accuracy_score(y_true, y_pred),
        "balanced_accuracy": balanced_accuracy_score(y_true, y_pred),
        "macro_f1": f1_score(
            y_true, y_pred, labels=[0, 1, 2, 3],
            average="macro", zero_division=0
        ),
    }


def train_engagement(
    splits_dir,
    output_dir,
    epochs=5,
    batch_size=32,
    learning_rate=3e-4,
    seed=42,
    device="cpu",
):
    random.seed(seed)
    torch.manual_seed(seed)

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but unavailable.")

    device = torch.device(device)
    output_dir.mkdir(parents=True, exist_ok=True)

    train_frames = EngagementFrameDataset(
        splits_dir / "train" / "manifest.csv", train=True
    )
    val_frames = EngagementFrameDataset(
        splits_dir / "validation" / "manifest.csv", train=False
    )

    train_clips = OneFramePerClip(train_frames)

    # Use every available frame for consistent clip-level evaluation.
    val_groups = defaultdict(list)
    for index, (_, _, clip_id) in enumerate(val_frames.samples):
        val_groups[clip_id].append(index)

    val_indices = [
        index
        for clip_id in sorted(val_groups)
        for index in val_groups[clip_id]
    ]

    counts = torch.bincount(
        torch.tensor(list(train_clips.labels.values())),
        minlength=4,
    ).float()

    # Square-root inverse-frequency sampling.
    sample_weights = torch.tensor([
        1.0 / torch.sqrt(counts[train_clips.labels[clip_id]])
        for clip_id in train_clips.clip_ids
    ], dtype=torch.double)

    sampler = WeightedRandomSampler(
        weights=sample_weights,
        num_samples=len(train_clips),
        replacement=True,
    )

    train_loader = DataLoader(
        train_clips,
        batch_size=batch_size,
        sampler=sampler,
        num_workers=0,
    )

    print("Training class counts:", counts.int().tolist())
    print("Sampling strategy: square-root inverse frequency")

    print("Training clips:", len(train_clips))
    print("Training class counts:", counts.int().tolist())
    print("Validation clips:", len(val_groups))
    print("Validation frames used:", len(val_indices))

    model = mobilenet_v2(weights=MobileNet_V2_Weights.DEFAULT)

    for parameter in model.features.parameters():
        parameter.requires_grad = False

    # Fine-tune the final two feature blocks.
    for parameter in model.features[-2:].parameters():
        parameter.requires_grad = True

    model.classifier[1] = nn.Linear(model.last_channel, 4)
    model = model.to(device)

    criterion = nn.CrossEntropyLoss()

    optimizer = torch.optim.Adam([
        {"params": model.features[-2:].parameters(), "lr": 1e-5},
        {"params": model.classifier.parameters(), "lr": learning_rate},
    ])

    checkpoint_path = output_dir / "best_model.pt"
    history = []
    best_score = -1.0

    for epoch in range(epochs):
        model.train()
        # Keep frozen feature blocks and their batch-normalization stats fixed.
        model.features[:-2].eval()

        loss_sum = 0.0
        correct = 0
        total = 0

        progress = tqdm(train_loader, desc=f"Train {epoch + 1}/{epochs}")

        for batch in progress:
            images = batch["image"].to(device)
            labels = batch["label"].to(device)

            optimizer.zero_grad()
            logits = model(images)
            loss = criterion(logits, labels)
            loss.backward()
            optimizer.step()

            loss_sum += loss.item() * labels.size(0)
            correct += (logits.argmax(1) == labels).sum().item()
            total += labels.size(0)

            progress.set_postfix(loss=f"{loss.item():.4f}")

        train_loss = loss_sum / max(total, 1)
        train_accuracy = correct / max(total, 1)

        val_metrics = evaluate_clips(
            model, val_frames, val_indices, device, batch_size
        )

        metrics = {
            "epoch": epoch + 1,
            "train_clips": total,
            "train_loss": train_loss,
            "train_accuracy": train_accuracy,
            "validation_clips": val_metrics["clips_evaluated"],
            "validation_accuracy": val_metrics["accuracy"],
            "validation_balanced_accuracy": val_metrics["balanced_accuracy"],
            "validation_macro_f1": val_metrics["macro_f1"],
        }

        history.append(metrics)
        print(json.dumps(metrics, indent=2))

        if val_metrics["macro_f1"] > best_score:
            best_score = val_metrics["macro_f1"]

            torch.save({
                "model_state_dict": model.state_dict(),
                "architecture": "mobilenet_v2",
                "num_classes": 4,
                "class_names": CLASS_NAMES,
                "image_size": 224,
                "mean": [0.485, 0.456, 0.406],
                "std": [0.229, 0.224, 0.225],
                "best_validation_accuracy": val_metrics["accuracy"],
                "best_validation_balanced_accuracy": val_metrics["balanced_accuracy"],
                "best_validation_macro_f1": best_score,
                "validation_frames_per_clip": "all",
                "training_strategy": "sqrt_inverse_frequency_clip_sampling",
                "epoch": epoch + 1,
            }, checkpoint_path)

    (output_dir / "training_history.json").write_text(
        json.dumps(history, indent=2), encoding="utf-8"
    )

    print("\nTraining complete.")
    print("Best checkpoint:", checkpoint_path)
    print(f"Best validation clip-level macro-F1: {best_score:.4f}")

    return checkpoint_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--splits-dir",
        type=Path,
        default=Path(r"D:\EngageGuardData\processed\daisee"),
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("models/clip_balanced")
    )
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=3e-4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = parser.parse_args()

    train_engagement(
        splits_dir=args.splits_dir,
        output_dir=args.output_dir,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        seed=args.seed,
        device=args.device,
    )


if __name__ == "__main__":
    main()
