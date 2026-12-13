from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from PIL import Image
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import transforms
from torchvision.models import MobileNet_V2_Weights, mobilenet_v2
from tqdm import tqdm

CLASS_NAMES = ["At-Risk / Disengaged", "Engaged"]
IMAGE_SIZE = 224
FEATURE_DIM = 1280
DEFAULT_SPLITS = Path(r"D:\EngageGuardData\processed\daisee")
DEFAULT_CACHE = Path(r"D:\EngageGuardData\cache\engageguard_mobilenet_v2")
DEFAULT_OUTPUT = Path("models/temporal_binary")


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def select_frames(frame_dir: Path, sequence_length: int) -> list[Path]:
    paths = sorted(frame_dir.glob("frame_*.jpg"))
    if not paths:
        return []
    if len(paths) >= sequence_length:
        indices = np.linspace(0, len(paths) - 1, sequence_length).round().astype(int)
        return [paths[int(i)] for i in indices]
    return paths + [paths[-1]] * (sequence_length - len(paths))


class ClipManifest(Dataset):
    def __init__(self, manifest_path: Path, sequence_length: int):
        manifest = pd.read_csv(manifest_path)
        required = {"clip_id", "engagement", "frame_dir"}
        missing = required - set(manifest.columns)
        if missing:
            raise ValueError(f"{manifest_path} is missing columns: {sorted(missing)}")

        self.items = []
        for row in manifest.itertuples(index=False):
            label = int(row.engagement)
            if label not in range(4):
                continue
            binary_label = 0 if label < 2 else 1
            frame_paths = select_frames(Path(row.frame_dir), sequence_length)
            if len(frame_paths) == sequence_length:
                self.items.append({
                    "clip_id": str(row.clip_id),
                    "label": binary_label,
                    "frames": [str(p) for p in frame_paths],
                })
        if not self.items:
            raise ValueError(f"No usable clips found in {manifest_path}")

    def __len__(self):
        return len(self.items)

    def __getitem__(self, index):
        return self.items[index]


def make_backbone(device: torch.device, fine_tune: bool = True):
    weights = MobileNet_V2_Weights.DEFAULT
    model = mobilenet_v2(weights=weights)
    model.classifier = nn.Identity()
    
    if fine_tune:
        # Freeze early layers, unfreeze the final blocks (features[14:]) for fine-tuning
        for param in model.parameters():
            param.requires_grad = False
        for param in model.features[14:].parameters():
            param.requires_grad = True
    else:
        for param in model.parameters():
            param.requires_grad = False

    model.to(device)
    return model, weights.transforms()


def extract_split_features(
    split_name: str,
    manifest_path: Path,
    cache_dir: Path,
    sequence_length: int,
    batch_size: int,
    device: torch.device,
    backbone: nn.Module,
    preprocessing,
    force: bool = False,
):
    cache_path = cache_dir / f"{split_name}_seq{sequence_length}_features.pt"
    if cache_path.exists() and not force:
        print(f"Using cached {split_name} features (seq={sequence_length}): {cache_path}")
        return cache_path

    clips = ClipManifest(manifest_path, sequence_length)
    transform = transforms.Compose([
        transforms.Resize((IMAGE_SIZE, IMAGE_SIZE)),
        transforms.ToTensor(),
        transforms.Normalize(
            mean=[0.485, 0.456, 0.406],
            std=[0.229, 0.224, 0.225],
        ),
    ])

    sequences, labels, clip_ids = [], [], []
    backbone.eval()

    for item in tqdm(clips.items, desc=f"Extracting {split_name} (seq={sequence_length})"):
        image_tensors = []
        for frame_path in item["frames"]:
            with Image.open(frame_path) as image:
                image_tensors.append(transform(image.convert("RGB")))

        batch = torch.stack(image_tensors).to(device)
        with torch.inference_mode():
            features = backbone(batch).cpu().float()
        sequences.append(features)
        labels.append(item["label"])
        clip_ids.append(item["clip_id"])

    payload = {
        "features": torch.stack(sequences).half().contiguous(),
        "labels": torch.tensor(labels, dtype=torch.long),
        "clip_ids": clip_ids,
        "sequence_length": sequence_length,
        "feature_dim": FEATURE_DIM,
        "class_names": CLASS_NAMES,
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    torch.save(payload, cache_path)
    print(f"Saved {split_name}: {len(labels)} clips, tensor shape {tuple(payload['features'].shape)}")
    return cache_path


class CachedClipDataset(Dataset):
    def __init__(self, cache_path: Path, indices=None):
        payload = torch.load(cache_path, map_location="cpu", weights_only=False)
        self.features = payload["features"].float()
        orig_labels = payload["labels"].tolist()
        
        labels = []
        for l in orig_labels:
            val = int(l)
            if val <= 1:
                labels.append(val)
            else:
                labels.append(1 if val >= 2 else 0)
        
        if indices is not None:
            self.features = self.features[indices]
            self.labels = torch.tensor([labels[i] for i in indices], dtype=torch.float)
        else:
            self.labels = torch.tensor(labels, dtype=torch.float)

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, index):
        return self.features[index], self.labels[index]


class BinaryTemporalEngagementModel(nn.Module):
    def __init__(self, backbone, input_dim=FEATURE_DIM, hidden_dim=256, fine_tune_backbone=True):
        super().__init__()
        self.backbone = backbone
        self.fine_tune_backbone = fine_tune_backbone
        self.gru = nn.GRU(
            input_size=input_dim,
            hidden_size=hidden_dim,
            num_layers=2,
            batch_first=True,
            bidirectional=True,
            dropout=0.3,
        )
        self.classifier = nn.Sequential(
            nn.LayerNorm(hidden_dim * 2),
            nn.Dropout(0.4),
            nn.Linear(hidden_dim * 2, 64),
            nn.ReLU(),
            nn.Dropout(0.3),
            nn.Linear(64, 1),
        )

    def forward(self, sequence):
        # If sequence is raw frames (B, T, C, H, W) during end-to-end training
        if sequence.dim() == 5:
            b, t, c, h, w = sequence.shape
            flat_images = sequence.view(b * t, c, h, w)
            if self.fine_tune_backbone:
                features = self.backbone(flat_images)
            else:
                with torch.inference_mode():
                    features = self.backbone(flat_images)
            sequence = features.view(b, t, -1)

        _, hidden = self.gru(sequence)
        representation = torch.cat((hidden[-2], hidden[-1]), dim=1)
        return self.classifier(representation).squeeze(-1)


class FocalLoss(nn.Module):
    def __init__(self, alpha=0.75, gamma=2.0):
        super().__init__()
        self.alpha = alpha
        self.gamma = gamma
        self.bce = nn.BCEWithLogitsLoss(reduction='none')

    def forward(self, logits, targets):
        bce_loss = self.bce(logits, targets)
        probs = torch.sigmoid(logits)
        pt = torch.where(targets == 1, probs, 1 - probs)
        focal_weight = self.alpha * torch.pow(1.0 - pt, self.gamma) + (1 - self.alpha) * torch.pow(pt, self.gamma)
        loss = focal_weight * bce_loss
        return loss.mean()


def find_best_threshold(model, dataset, device, batch_size):
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)
    y_true, all_probs = [], []
    model.eval()
    with torch.inference_mode():
        for features, labels in loader:
            logits = model(features.to(device))
            probs = torch.sigmoid(logits).cpu()
            y_true.extend(labels.long().tolist())
            all_probs.extend(probs.tolist())
            
    best_thresh = 0.5
    best_f1 = -1.0
    for thresh in np.linspace(0.1, 0.9, 81):
        preds = [1 if p >= thresh else 0 for p in all_probs]
        score = f1_score(y_true, preds, labels=[0, 1], average="macro", zero_division=0)
        if score > best_f1:
            best_f1 = score
            best_thresh = float(thresh)
            
    return best_thresh


def evaluate(model, dataset, device, batch_size, threshold=0.5):
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)
    y_true, y_pred = [], []
    model.eval()
    with torch.inference_mode():
        for features, labels in loader:
            logits = model(features.to(device))
            probs = torch.sigmoid(logits).cpu()
            preds = (probs >= threshold).long()
            y_true.extend(labels.long().tolist())
            y_pred.extend(preds.tolist())

    return {
        "clips": len(y_true),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, labels=[0, 1], average="macro", zero_division=0)),
        "classification_report": classification_report(
            y_true, y_pred, labels=[0, 1], target_names=CLASS_NAMES, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
        "optimal_threshold": threshold,
    }


def train(args):
    seed_everything(args.seed)
    torch.set_num_threads(args.cpu_threads)
    device = torch.device(args.device)
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    manifests = {
        split: args.splits_dir / split / "manifest.csv"
        for split in ("train", "validation", "test")
    }
    for path in manifests.values():
        if not path.is_file():
            raise FileNotFoundError(f"Missing split manifest: {path}")

    backbone, preprocessing = make_backbone(device, fine_tune=True)
    cache_paths = {}
    for split in ("train", "validation", "test"):
        cache_paths[split] = extract_split_features(
            split_name=split,
            manifest_path=manifests[split],
            cache_dir=args.cache_dir,
            sequence_length=args.sequence_length,
            batch_size=args.frame_batch_size,
            device=device,
            backbone=backbone,
            preprocessing=preprocessing,
            force=args.rebuild_cache,
        )

    train_payload = torch.load(cache_paths["train"], map_location="cpu", weights_only=False)
    raw_labels = train_payload["labels"].tolist()
    
    train_labels = []
    for l in raw_labels:
        val = int(l)
        if val <= 1:
            train_labels.append(val)
        else:
            train_labels.append(1 if val >= 2 else 0)
    
    at_risk_indices = [i for i, l in enumerate(train_labels) if l == 0]
    engaged_indices = [i for i, l in enumerate(train_labels) if l == 1]
    
    min_count = min(len(at_risk_indices), len(engaged_indices))
    sampled_at_risk = random.sample(at_risk_indices, min_count)
    sampled_engaged = random.sample(engaged_indices, min_count)
    balanced_train_indices = sampled_at_risk + sampled_engaged
    random.shuffle(balanced_train_indices)

    print(f"Balanced 1:1 Train Set (seq={args.sequence_length}) -> At-Risk (0): {len(sampled_at_risk)}, Engaged (1): {len(sampled_engaged)}")

    train_data = CachedClipDataset(cache_paths["train"], indices=balanced_train_indices)
    val_data = CachedClipDataset(cache_paths["validation"])
    test_data = CachedClipDataset(cache_paths["test"])

    train_loader = DataLoader(train_data, batch_size=args.batch_size, shuffle=True, num_workers=0)

    model = BinaryTemporalEngagementModel(backbone=backbone, fine_tune_backbone=True).to(device)
    criterion = FocalLoss(alpha=0.90, gamma=2.0)
    
    # Differential learning rate: smaller LR for fine-tuning backbone layers, standard LR for GRU/Classifier
    optimizer = torch.optim.AdamW([
        {"params": [p for p in model.backbone.parameters() if p.requires_grad], "lr": 1e-5},
        {"params": [p for p in model.gru.parameters() if p.requires_grad], "lr": args.learning_rate},
        {"params": [p for p in model.classifier.parameters() if p.requires_grad], "lr": args.learning_rate},
    ], weight_decay=1e-4)

    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="max", factor=0.5, patience=3)

    best_metric = -1.0
    epochs_without_improvement = 0
    checkpoint_path = args.output_dir / "best_binary_temporal_model.pt"

    for epoch in range(1, args.epochs + 1):
        model.train()
        running_loss, correct, total = 0.0, 0, 0
        progress = tqdm(train_loader, desc=f"Epoch {epoch}/{args.epochs}")

        for features, labels in progress:
            features = features.to(device)
            labels = labels.to(device).float()
            optimizer.zero_grad(set_to_none=True)
            logits = model(features)
            loss = criterion(logits, labels)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

            running_loss += loss.item() * labels.size(0)
            preds = (torch.sigmoid(logits) >= 0.5).long()
            correct += (preds == labels.long()).sum().item()
            total += labels.size(0)
            progress.set_postfix(loss=f"{loss.item():.4f}")

        best_thresh = find_best_threshold(model, val_data, device, args.batch_size)
        val = evaluate(model, val_data, device, args.batch_size, threshold=best_thresh)
        
        scheduler.step(val["macro_f1"])
        print(f"Epoch {epoch} Results -> Loss: {running_loss/total:.4f} | Thresh: {best_thresh:.2f} | Val F1: {val['macro_f1']:.4f} | Val Bal Acc: {val['balanced_accuracy']:.4f}")

        if val["macro_f1"] > best_metric:
            best_metric = val["macro_f1"]
            epochs_without_improvement = 0
            torch.save({
                "model_state_dict": model.state_dict(),
                "best_validation_macro_f1": best_metric,
                "optimal_threshold": best_thresh,
                "sequence_length": args.sequence_length,
                "epoch": epoch,
            }, checkpoint_path)
        else:
            epochs_without_improvement += 1

        if epochs_without_improvement >= args.patience:
            print(f"Early stopping at epoch {epoch}.")
            break

    checkpoint = torch.load(checkpoint_path, map_location=device, weights_only=False)
    model.load_state_dict(checkpoint["model_state_dict"])
    saved_threshold = checkpoint.get("optimal_threshold", 0.5)

    val_result = evaluate(model, val_data, device, args.batch_size, threshold=saved_threshold)
    test_result = evaluate(model, test_data, device, args.batch_size, threshold=saved_threshold)

    report = {
        "architecture": f"MobileNetV2 (Fine-tuned) + Bi-GRU (Seq={args.sequence_length}, 1:1 Balanced + Focal Loss + Threshold Tuning)",
        "best_epoch": checkpoint["epoch"],
        "optimal_threshold": saved_threshold,
        "validation": val_result,
        "test": test_result,
    }
    (args.output_dir / "evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\n--- FINAL TEST METRICS ({args.sequence_length}-FRAME SEQUENCES - FINE-TUNED) ---")
    print(json.dumps(report["test"], indent=2))


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--splits-dir", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--sequence-length", type=int, default=12)
    parser.add_argument("--frame-batch-size", type=int, default=32)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--learning-rate", type=float, default=3.0e-4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--rebuild-cache", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    train(parse_args())