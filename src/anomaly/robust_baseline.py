"""Statistical review of comparable numeric observations; not misconduct detection."""
from math import isfinite
from statistics import median


def _number(value):
    try:
        v = float(value)
        return v if isfinite(v) else None
    except (TypeError, ValueError, OverflowError):
        return None


def analyze_deviations(history, observations, *, features, window=30,
                       min_observations=10, threshold=3.5, consecutive=3,
                       scale_floors=None):
    """Use the last `window` *approved historical* rows in chronological order.

    The reference is fixed during the current sequence. Floors, if supplied,
    must be positive measurement scales in the corresponding feature's units.
    No observation is automatically incorporated into the baseline.
    """
    features = list(features)
    if not features or len(set(features)) != len(features) or any(not isinstance(f,str) or not f for f in features):
        raise ValueError('Provide unique, nonempty feature names.')
    if any(type(x) is not int for x in (window, min_observations, consecutive)) or not 2 <= min_observations <= window or consecutive < 1:
        raise ValueError('Invalid window, minimum observations or persistence.')
    if _number(threshold) is None or float(threshold) <= 0:
        raise ValueError('Threshold must be finite and positive.')
    threshold = float(threshold)
    floors = dict(scale_floors or {})
    for f, floor in floors.items():
        if f not in features or _number(floor) is None or float(floor) <= 0:
            raise ValueError('Scale floors must be positive and correspond to selected features.')
    history = list(history)[-window:]
    stats = {}
    for f in features:
        values = [v for row in history if (v := _number(row.get(f))) is not None]
        if len(values) < min_observations:
            stats[f] = {'count': len(values), 'center': None, 'scale': None, 'status': 'insufficient_history'}
            continue
        center = median(values)
        mad = median(abs(v-center) for v in values)
        scale = 1.4826 * mad
        if f in floors:
            scale = max(scale, float(floors[f]))
        stats[f] = {'count': len(values), 'center': center, 'mad': mad,
                    'scale': scale if scale > 0 and isfinite(scale) else None,
                    'status': 'available' if scale > 0 and isfinite(scale) else 'zero_or_invalid_scale'}
    streak = {f: (0, 0) for f in features}
    steps = []
    for i, row in enumerate(observations):
        scores, reasons, crossings, sustained = {}, {}, [], []
        for f in features:
            v, s = _number(row.get(f)), stats[f]
            z = (v - s['center']) / s['scale'] if v is not None and s['scale'] is not None else None
            if z is None or not isfinite(z):
                scores[f] = None
                reasons[f] = s['status'] if s['scale'] is None else 'missing_or_invalid_observation'
                streak[f] = (0, 0)
                continue
            scores[f] = z
            direction = (1 if z > 0 else -1) if abs(z) >= threshold else 0
            prior, n = streak[f]
            count = (n+1 if prior == direction else 1) if direction else 0
            streak[f] = (direction, count)
            if direction:
                crossings.append(f)
                if count >= consecutive:
                    sustained.append(f)
        usable = sum(v is not None for v in scores.values())
        status = ('sustained_deviation' if sustained else 'isolated_deviation' if crossings else
                  'insufficient_data' if usable < len(features) else 'no_threshold_crossing')
        steps.append({'index': i, 'status': status, 'scores': scores, 'unavailable_reasons': reasons,
                      'coverage': usable/len(features), 'crossing_features': crossings,
                      'sustained_features': sustained, 'streaks': {f: n for f, (_,n) in streak.items()}})
    return {'baseline': stats, 'history_rows_used': len(history), 'threshold': threshold,
            'consecutive': consecutive, 'steps': steps,
            'review_suggested': any(s['sustained_features'] for s in steps),
            'interpretation': 'Statistical deviations from supplied comparable observations; not evidence of misconduct.'}
