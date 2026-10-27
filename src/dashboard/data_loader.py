import pandas as pd
from src.dashboard.schema import normalize_flags


def load_uploaded_csv(file_obj) -> pd.DataFrame:
    """Read a CSV upload in memory; do not write it to disk."""
    return normalize_flags(pd.read_csv(file_obj))
