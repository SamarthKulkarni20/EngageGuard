import numpy as np
import pandas as pd
from src.dashboard.schema import ENGAGEMENT_CLASSES


def make_demo_data(seed: int = 17) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(1, 6):
        student = f"STU-{i:03d}"
        for session_no in (1, 2):
            session = f"DEMO-{i:03d}-S{session_no}"
            for w in range(8):
                p = rng.dirichlet([1.4, 2.0, 2.5, 1.8])
                flagged = bool((w == 5 and i in (2, 4)) or (w == 2 and i == 5 and session_no == 2))
                rows.append({
                    "session_id": session, "student_id": student,
                    "window_start_sec": w * 10, "window_end_sec": (w + 1) * 10,
                    "engagement_pred": ENGAGEMENT_CLASSES[int(np.argmax(p))],
                    "prob_very_low": float(p[0]), "prob_low": float(p[1]),
                    "prob_high": float(p[2]), "prob_very_high": float(p[3]),
                    "anomaly_score": float(rng.uniform(1.7, 3.1) if flagged else rng.uniform(0, 1.5)),
                    "anomaly_flag": flagged,
                    "explanation": "DEMO PLACEHOLDER: deviation from a synthetic baseline." if flagged else "",
                })
    return pd.DataFrame(rows)
