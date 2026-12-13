"""Binary temporal inference; uses saved backbone weights, no external downloads."""
from pathlib import Path
import re
import torch
from PIL import Image
from src.models.temporal_v2 import CLASS_NAMES, load_model, frame_transform, sample_paths


def predict_clip_temporal(frame_dir, checkpoint_path, sequence_length=None, device='cpu'):
    model, checkpoint = load_model(checkpoint_path, device)
    length = int(checkpoint['sequence_length'])
    if sequence_length is not None and sequence_length != length:
        raise ValueError(f'Checkpoint requires {length} frames, received {sequence_length}')
    def natural_key(p):
        return [int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)', p.name)]
    paths = sorted((p for p in Path(frame_dir).iterdir()
                    if p.is_file() and p.suffix.lower() in {'.jpg','.jpeg','.png'}), key=natural_key)
    selected = sample_paths(paths, length)
    transform = frame_transform()
    images = []
    for path in selected:
        with Image.open(path) as im:
            images.append(transform(im.convert('RGB')))
    with torch.inference_mode():
        features = model.backbone(torch.stack(images).to(device)).half().float()
        p_engaged = float(torch.sigmoid(model(features.unsqueeze(0))).item())
    threshold = float(checkpoint['optimal_threshold'])
    label = int(p_engaged >= threshold)
    probabilities = [1-p_engaged, p_engaged]
    return {
        'predicted_engagement': CLASS_NAMES[label],
        'binary_status': CLASS_NAMES[label],
        'confidence': round(probabilities[label], 4),
        'probabilities': {k: round(v,4) for k,v in zip(CLASS_NAMES,probabilities)},
        'frames_analyzed': len(selected), 'distinct_input_frames': len(set(selected)),
        'input_frames': len(paths), 'engaged_threshold': threshold,
        'score_is_calibrated': False,
    }
