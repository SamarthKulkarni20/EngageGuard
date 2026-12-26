"""Read-only summaries of recorded windows. Never recompute or impute scores."""
from collections import defaultdict
from html import escape
import math

import streamlit as st

from src.models.dense_runtime import MIN_VALID, THRESHOLD

LABELS = ("Lower estimated risk", "Elevated review risk", "Insufficient observation")
COLOURS = ("#0b9480", "#d3752d", "#98a6bf")
SERIES = ("#5945ce", "#127d95", "#ae4883", "#426da9")
SKIP = {"opted_out", "no_permission", "permission_missing", "permission_denied", "permission_off",
        "permission_withdrawn", "disconnected", "waiting_for_camera", "capturing", "processing", "queued"}


def participant(row):
    return str(row.get("participant_instance") or row.get("student_id") or row.get("participant") or "Participant")


def cancelled(row):
    return any("cancelled" in str(row.get(k, "")) or "canceled" in str(row.get(k, ""))
               for k in ("status", "observation_state", "event"))


def completed(rows):
    # A later withdrawal does not erase earlier permitted results.
    return [r for r in rows if not cancelled(r) and r.get("permission") not in (False, "denied", "withdrawn")
            and r.get("consent") not in (False, "denied", "withdrawn")
            and r.get("status") not in SKIP and r.get("observation_state") not in SKIP]


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def score(row):
    value = row.get("risk_score")
    valid = row.get("valid_samples")
    if (not finite(value) or not 0 <= value <= 1 or row.get("status") == "insufficient_observation"
            or (valid is not None and (not finite(valid) or not MIN_VALID <= valid <= 32))):
        return None
    return value


def category(row):
    value = score(row)
    if value is None:
        return 2
    return int(1 - value < THRESHOLD)


def distribution(rows):
    counts = [0, 0, 0]
    for row in completed(rows):
        counts[category(row)] += 1
    total = sum(counts)
    return [(n, 100*n/total if total else None) for n in counts]


def participant_stats(rows, events=()):
    """Aggregate per connection so a new instance never inherits another's data."""
    groups = defaultdict(list)
    guard = defaultdict(list)
    for row in completed(rows):
        groups[participant(row)].append(row)
    for event in events:
        guard[participant(event)].append(event)
    results = {}
    for who in sorted(groups.keys() | guard.keys()):
        own = groups[who]
        assessed = sum(score(row) is not None for row in own)
        changes = [r["mean_head_angle_change_deg"] for r in own if finite(r.get("mean_head_angle_change_deg"))
                   and r.get("head_motion_pairs", 1) != 0]
        results[who] = dict(total=len(own), assessed=assessed, coverage=assessed/len(own) if own else None,
                            elevated=sum(category(r) == 1 for r in own),
                            queued=sum(r.get("review_rank") is not None for r in own),
                            movement=sum(changes)/len(changes) if changes else None,
                            reports=len(guard[who]),
                            pending=sum(e.get("review_status") != "Reviewed" for e in guard[who]))
    return results


def _key(colour, text):
    return f'<span><i style="background:{colour}"></i>{escape(str(text))}</span>'


def donut(rows):
    values = distribution(rows)
    total = sum(n for n, _ in values)
    if not total:
        return '<p class="eg-sub">No completed windows</p>'
    arcs, legend = [], []
    offset = 0.
    for label, colour, (count, pct) in zip(LABELS, COLOURS, values):
        if count:
            arcs.append(f'<circle cx="80" cy="80" r="62" fill="none" stroke="{colour}" stroke-width="18" '
                        f'pathLength="100" stroke-dasharray="{pct:.8f} 100" stroke-dashoffset="{-offset:.8f}" '
                        f'transform="rotate(-90 80 80)"><title>{label} · {count}</title></circle>')
        offset += pct
        legend.append(f'<div>{_key(colour,label)}<strong>{count} · {pct:.1f}%</strong></div>')
    unit = "window" if total == 1 else "windows"
    return (f'<svg class="eg-chart eg-share" viewBox="0 0 160 160" role="img" aria-label="Distribution of {total} completed {unit}">'
            + ''.join(arcs) + f'<text x="80" y="82" text-anchor="middle" font-size="32" font-weight="700">{total}</text>'
            f'<text x="80" y="101" text-anchor="middle" font-size="13">{unit}</text></svg>'
            + '<div class="eg-breakdown">' + ''.join(legend) + '</div>')


def trend(rows, interval=None):
    """Use true start times. Draw independent segments without bridging gaps or reconnects."""
    groups = defaultdict(list)
    for row in completed(rows):
        groups[participant(row)].append(row)
    times = [r['window_start_sec'] for group in groups.values() for r in group if finite(r.get('window_start_sec'))]
    if not times:
        return '<p class="eg-chart-empty">Window times unavailable.</p>'
    lo, hi = min(times), max(times)
    peak = max((score(r) or 0 for group in groups.values() for r in group), default=0)
    ceiling = max(.25, math.ceil(4*peak)/4) if peak else 1.
    def x(t):
        return 299 if lo == hi else 48 + 506*(t-lo)/(hi-lo)
    def y(v):
        return 183 - 161*v/ceiling
    parts = ['<svg class="eg-chart eg-timeline" viewBox="0 0 600 237" role="img" aria-label="Model score by window start in seconds">']
    for tick in (ceiling*i/5 for i in range(6)):
        parts.append(f'<path d="M48 {y(tick)}H554" stroke="#dfe5f1"/><text x="39" y="{y(tick)+5}" text-anchor="end">{tick:.2f}</text>')
    ticks = [lo] if hi == lo else [lo + i*(hi-lo)/4 for i in range(5)]
    for t in ticks:
        parts.append(f'<text x="{x(t)}" y="228" text-anchor="middle">{t:.1f}s</text>')
    parts.append(f'<path d="M48 {y(1-THRESHOLD)}H554" stroke="#bf5b19" stroke-width="2" stroke-dasharray="6 5"/>')
    legend, points = [], []
    for i, (who, group) in enumerate(sorted(groups.items())):
        colour = SERIES[i % len(SERIES)]
        legend.append(_key(colour, who))
        prev = None
        # An undated observation has no safe position in a connected sequence.
        connect = all(finite(r.get("window_start_sec")) for r in group)
        for row in sorted(group, key=lambda r: r.get("window_start_sec") if finite(r.get("window_start_sec")) else math.inf):
            t, value = row.get("window_start_sec"), score(row)
            if not finite(t):
                continue
            xx = x(t)
            label = f'{escape(who)} · {t:g}s'
            if value is None:
                points.append(f'<path d="M{xx-4} 196l8 8m0-8-8 8" stroke="{colour}" stroke-width="2.4"><title>{label} · Unavailable</title></path>')
                prev = None
                continue
            yy = y(value)
            if prev is not None and connect:
                old, px, py = prev
                gap = t - old["window_start_sec"]
                if (gap > 0 and (not finite(interval) or gap <= interval+2)
                        and old.get("capture_epoch") == row.get("capture_epoch")):
                    parts.append(f'<path class="eg-segment" d="M{px} {py}L{xx} {yy}" stroke="{colour}" stroke-width="2.5"/>')
            points.append(f'<circle cx="{xx}" cy="{yy}" r="4.5" fill="{colour}" stroke="white" stroke-width="1.5">'
                          f'<title>{label} · {value:.4f}</title></circle>')
            prev = row, xx, yy
    return (''.join(parts + points) + '</svg><div class="eg-legend">' + ''.join(legend)
            + f'<span>– – Review threshold ≈ {1-THRESHOLD:.4f}</span><span>× Unavailable</span></div>')


def charts(rows, *, interval=None, key=None, participants=(), context=None):
    actual = completed(rows)
    options = sorted(set(participants) | {participant(r) for r in actual})
    if key and len(options) > 1:
        if context:
            left, right = st.columns([1.8,1], vertical_alignment="center")
            left.caption(context)
        else:
            right = st
        chosen = right.selectbox("Chart view", [None, *options], key=key,
                                 label_visibility="collapsed" if context else "visible",
                                 format_func=lambda who: who if who is not None else "All participants")
        if chosen is not None:
            actual = [row for row in actual if participant(row) == chosen]
    elif context:
        st.caption(context)
    if not actual:
        st.caption("No completed observations in this view. Only permitted windows enter the charts.")
        return actual
    scored = sum(score(r) is not None for r in actual)
    note = "Uncalibrated score by window start" if scored else "No scores yet. Crosses show unavailable windows."
    content = (f'<div class="eg-analysis"><section class="eg-card"><h3>Engagement distribution</h3>{donut(actual)}</section>'
               f'<section class="eg-card"><h3>Score trend</h3><div class="eg-sub">{note}</div>'
               f'{trend(actual, interval)}</section></div>')
    st.markdown(content, unsafe_allow_html=True)
    st.caption("Percentages count completed windows. Insufficient data gives no engagement estimate. Scores are uncalibrated review cues.")
    return actual
