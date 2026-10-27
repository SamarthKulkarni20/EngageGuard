
from pathlib import Path
import argparse
import json

import cv2
import pandas as pd
from tqdm import tqdm


SPLITS = ["Train", "Validation", "Test"]



def find_video(video_root: Path, clip_id: str):
    filename = Path(clip_id).name
    stem = Path(filename).stem

    for extension in (".avi", ".mp4"):
        matches = list(video_root.rglob(f"{stem}{extension}"))
        if matches:
            return matches[0]

    return None



def extract_clip_frames(video_path, output_dir, frames_per_clip=8):
    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        cap.release()
        return 0

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if total_frames <= 0:
        cap.release()
        return 0

    indices = sorted(set(
        round(i * (total_frames - 1) / max(frames_per_clip - 1, 1))
        for i in range(frames_per_clip)
    ))

    saved = 0

    for index in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        success, frame = cap.read()

        if not success:
            continue

        frame = cv2.resize(frame, (224, 224))
        output_path = output_dir / f"frame_{index:06d}.jpg"

        if cv2.imwrite(str(output_path), frame):
            saved += 1

    cap.release()
    return saved


def main():
    parser = argparse.ArgumentParser(
        description="Extract sampled frames from labelled DAiSEE clips."
    )
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("data/processed/daisee"),
    )
    parser.add_argument("--frames-per-clip", type=int, default=8)
    parser.add_argument("--limit-per-split", type=int, default=0)
    args = parser.parse_args()

    if args.frames_per_clip < 1:
        parser.error("--frames-per-clip must be at least 1")

    dataset_root = args.dataset_root.resolve()
    video_root = dataset_root / "DataSet"
    labels_root = dataset_root / "Labels"

    if not video_root.is_dir() or not labels_root.is_dir():
        parser.error("Dataset root must contain DataSet and Labels folders.")

    summary = {}

    for split in SPLITS:
        labels = pd.read_csv(labels_root / f"{split}Labels.csv")
        labels.columns = labels.columns.str.strip()

        required = {"ClipID", "Engagement"}
        if not required.issubset(labels.columns):
            raise ValueError(f"Missing required columns: {required}")

        labels = labels.dropna(subset=["ClipID", "Engagement"]).copy()
        labels["ClipID"] = labels["ClipID"].astype(str).str.strip()
        labels["Engagement"] = pd.to_numeric(
            labels["Engagement"], errors="coerce"
        )
        labels = labels.dropna(subset=["Engagement"])
        labels = labels[labels["Engagement"].isin([0, 1, 2, 3])]
        labels = labels.drop_duplicates(subset=["ClipID"])

        if args.limit_per_split > 0:
            labels = labels.head(args.limit_per_split)

        output_dir = args.output_root / split.lower()
        output_dir.mkdir(parents=True, exist_ok=True)

        manifest = []
        missing = 0
        failed = 0

        for row in tqdm(
            labels.itertuples(index=False),
            total=len(labels),
            desc=f"Processing {split}",
        ):
            clip_id = row.ClipID
            video_path = find_video(video_root / split, clip_id)

            if video_path is None:
                missing += 1
                continue

            clip_output = output_dir / clip_id
            clip_output.mkdir(parents=True, exist_ok=True)

            frames = list(clip_output.glob("frame_*.jpg"))

            if len(frames) >= args.frames_per_clip:
                saved = len(frames)
            else:
                saved = extract_clip_frames(
                    video_path,
                    clip_output,
                    args.frames_per_clip,
                )

            if saved == 0:
                failed += 1
                continue

            manifest.append({
                "clip_id": clip_id,
                "video_path": str(video_path),
                "engagement": int(row.Engagement),
                "frame_dir": str(clip_output),
                "frame_count": saved,
            })

        manifest_path = output_dir / "manifest.csv"
        pd.DataFrame(manifest).to_csv(manifest_path, index=False)

        summary[split] = {
            "labelled_clips_considered": len(labels),
            "processed_clips": len(manifest),
            "missing_videos": missing,
            "failed_clips": failed,
            "manifest": str(manifest_path),
        }

    args.output_root.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_root / "extraction_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
