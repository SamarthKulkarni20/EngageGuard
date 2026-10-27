
from pathlib import Path
import argparse
import json

import torch
from PIL import Image
from torchvision import transforms
from torchvision.models import mobilenet_v2


CLASS_NAMES = ["Very low", "Low", "High", "Very high"]


def load_model(checkpoint_path: Path, device: str):
    device_obj = torch.device(device)

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is unavailable.")

    if not checkpoint_path.is_file():
        raise FileNotFoundError(
            f"Checkpoint not found: {checkpoint_path}"
        )

    # Only load checkpoints created by your own trusted training script.
    checkpoint = torch.load(
        checkpoint_path,
        map_location=device_obj,
        weights_only=False,
    )

    model = mobilenet_v2(weights=None)
    model.classifier[1] = torch.nn.Linear(
        model.last_channel, checkpoint["num_classes"]
    )
    model.load_state_dict(checkpoint["model_state_dict"])
    model.to(device_obj)
    model.eval()

    preprocessing = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(
            mean=checkpoint.get("mean", [0.485, 0.456, 0.406]),
            std=checkpoint.get("std", [0.229, 0.224, 0.225]),
        ),
    ])

    return model, preprocessing, device_obj


def predict_images(
    input_path: Path,
    checkpoint_path: Path,
    device: str = "cpu",
):
    model, preprocessing, device_obj = load_model(
        checkpoint_path, device
    )

    if input_path.is_file():
        image_paths = [input_path]
    elif input_path.is_dir():
        image_paths = sorted(
            path for path in input_path.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
        )
    else:
        raise FileNotFoundError(f"Input not found: {input_path}")

    if not image_paths:
        raise ValueError(
            "No supported images found. Provide an image or a folder "
            "containing JPG, JPEG, or PNG files."
        )

    results = []

    for image_path in image_paths:
        try:
            with Image.open(image_path) as image:
                tensor = preprocessing(image.convert("RGB")).unsqueeze(0)
        except Exception as exc:
            print(f"Skipping unreadable image {image_path}: {exc}")
            continue

        with torch.no_grad():
            logits = model(tensor.to(device_obj))
            probabilities = torch.softmax(logits, dim=1)[0].cpu()

        predicted_index = int(probabilities.argmax().item())

        results.append({
            "image": str(image_path),
            "predicted_engagement": CLASS_NAMES[predicted_index],
            "confidence": round(
                float(probabilities[predicted_index]), 4
            ),
            "probabilities": {
                CLASS_NAMES[i]: round(float(probabilities[i]), 4)
                for i in range(len(CLASS_NAMES))
            },
        })

    if not results:
        raise RuntimeError("No images could be processed successfully.")

    # Mean probabilities provide a simple clip/folder-level estimate.
    mean_probabilities = {
        name: sum(item["probabilities"][name] for item in results)
        / len(results)
        for name in CLASS_NAMES
    }

    mean_index = max(
        range(len(CLASS_NAMES)),
        key=lambda i: mean_probabilities[CLASS_NAMES[i]],
    )

    return {
        "input": str(input_path),
        "checkpoint": str(checkpoint_path),
        "frames_processed": len(results),
        "aggregation": "mean frame probabilities",
        "predicted_engagement": CLASS_NAMES[mean_index],
        "mean_probabilities": {
            name: round(value, 4)
            for name, value in mean_probabilities.items()
        },
        "frame_predictions": results,
        "limitation": (
            "Experimental visual engagement estimate, not a measure "
            "of cheating or a definitive assessment of a student."
        ),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Predict engagement from an image or frame folder."
    )
    parser.add_argument(
        "--input", type=Path, required=True,
        help="Image path or folder containing extracted frames."
    )
    parser.add_argument(
        "--checkpoint", type=Path,
        default=Path("models/best_model.pt")
    )
    parser.add_argument(
        "--device", choices=["cpu", "cuda"], default="cpu"
    )
    parser.add_argument(
        "--output", type=Path, default=None,
        help="Optional JSON output file."
    )

    args = parser.parse_args()

    result = predict_images(
        args.input, args.checkpoint, args.device
    )
    output = json.dumps(result, indent=2)

    print(output)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
        print(f"\nSaved predictions to: {args.output}")


if __name__ == "__main__":
    main()
