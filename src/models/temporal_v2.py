"""Binary model compatible with the original EngageGuard temporal checkpoint."""
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torchvision import transforms
from torchvision.models import mobilenet_v2

CLASS_NAMES = ['At-Risk / Disengaged', 'Engaged']
FEATURE_DIM = 1280

class BinaryTemporalModel(nn.Module):
    def __init__(self):
        super().__init__()
        self.backbone = mobilenet_v2(weights=None)
        self.backbone.classifier = nn.Identity()
        self.backbone.requires_grad_(False)
        self.gru = nn.GRU(1280, 256, num_layers=2, batch_first=True,
                          bidirectional=True, dropout=0.3)
        self.classifier = nn.Sequential(nn.LayerNorm(512), nn.Dropout(0.4),
            nn.Linear(512,64), nn.ReLU(), nn.Dropout(0.3), nn.Linear(64,1))

    def forward(self, features):
        _, h = self.gru(features.float())
        return self.classifier(torch.cat((h[-2], h[-1]), dim=1)).squeeze(-1)


def load_model(path, device='cpu'):
    checkpoint = torch.load(Path(path), map_location='cpu', weights_only=True)
    if checkpoint.get('sequence_length') != 12:
        raise ValueError('Expected a 12-frame binary checkpoint')
    threshold = float(checkpoint['optimal_threshold'])
    if not 0 <= threshold <= 1:
        raise ValueError('Invalid checkpoint threshold')
    model = BinaryTemporalModel()
    model.load_state_dict(checkpoint['model_state_dict'], strict=True)
    model.to(device).eval()
    return model, checkpoint


def frame_transform():
    return transforms.Compose([transforms.Resize((224,224)), transforms.ToTensor(),
        transforms.Normalize([0.485,0.456,0.406], [0.229,0.224,0.225])])


def sample_paths(paths, length=12):
    paths = list(paths)
    if not paths:
        raise ValueError('No supported image frames found')
    if len(paths) >= length:
        return [paths[i] for i in np.linspace(0,len(paths)-1,length).round().astype(int)]
    return paths + [paths[-1]] * (length-len(paths))
