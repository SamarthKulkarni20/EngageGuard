
from pathlib import Path

import pandas as pd
import torch
from PIL import Image
from torch.utils.data import Dataset
from torchvision import transforms


class EngagementFrameDataset(Dataset):
    """Load extracted DAiSEE frames and their engagement labels."""

    def __init__(self, metadata_csv: Path, train: bool = False) -> None:
        self.metadata_csv = Path(metadata_csv)
        self.train = train

        if not self.metadata_csv.is_file():
            raise FileNotFoundError(
                f"Manifest not found: {self.metadata_csv}"
            )

        manifest = pd.read_csv(self.metadata_csv)

        required = {"clip_id", "engagement", "frame_dir"}
        missing = required - set(manifest.columns)

        if missing:
            raise ValueError(
                f"Manifest is missing columns: {sorted(missing)}"
            )

        self.samples = []

        for row in manifest.itertuples(index=False):
            clip_id = str(row.clip_id)
            label = int(row.engagement)
            frame_dir = Path(row.frame_dir)

            if label not in (0, 1, 2, 3):
                continue

            for image_path in sorted(frame_dir.glob("frame_*.jpg")):
                self.samples.append(
                    (image_path, label, clip_id)
                )

        if not self.samples:
            raise ValueError(
                f"No usable frames found in {self.metadata_csv}"
            )

        augmentation = (
            [
                transforms.RandomHorizontalFlip(p=0.5),
                transforms.ColorJitter(
                    brightness=0.1,
                    contrast=0.1,
                ),
            ]
            if train
            else []
        )

        self.transform = transforms.Compose(
            [
                transforms.Resize((224, 224)),
                *augmentation,
                transforms.ToTensor(),
                transforms.Normalize(
                    mean=[0.485, 0.456, 0.406],
                    std=[0.229, 0.224, 0.225],
                ),
            ]
        )

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, index: int) -> dict:
        image_path, label, clip_id = self.samples[index]

        with Image.open(image_path) as image:
            image = image.convert("RGB")
            image_tensor = self.transform(image)

        return {
            "image": image_tensor,
            "label": torch.tensor(label, dtype=torch.long),
            "clip_id": clip_id,
            "image_path": str(image_path),
        }
