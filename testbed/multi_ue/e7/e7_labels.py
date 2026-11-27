"""Shared label definitions for E7 (used by e7_check.py and e7_analysis.py), per UE series.

starved   ratio = dl_served_bytes / dl_offered_bytes < 0.5, with 2-bin hysteresis: the state changes only after
          2 consecutive bins on the other side of the threshold (the first of those bins keeps the old state).
onset     not starved at bin t AND starved at bin t + 4 (4 bins = 1 s radio time), all bins t..t+4 present.
segments  a series is split wherever `bin` jumps by more than 1 (missing gNB report / UE gone); hysteresis restarts
          in every segment and no label or window crosses a split.
"""
import numpy as np

THR, HYST, HORIZON, WIN = 0.5, 2, 4, 10


def segments(bins):
    """Index ranges [a, b) of gap-free runs of consecutive bins."""
    bins = np.asarray(bins)
    cut = np.flatnonzero(np.diff(bins) != 1) + 1
    edges = np.concatenate([[0], cut, [len(bins)]])
    return list(zip(edges[:-1], edges[1:]))


def starved_hyst(ratio, thr=THR, h=HYST):
    raw = np.asarray(ratio) < thr
    out = np.zeros(len(raw), bool)
    if len(raw) == 0:
        return out
    state, run = bool(raw[0]), 0
    for i, x in enumerate(raw):
        if x != state:
            run += 1
            if run >= h:
                state, run = bool(x), 0
        else:
            run = 0
        out[i] = state
    return out


def label_series(bins, ratio):
    """-> starved (bool), onset (bool; False where t+4 not available) for one UE series sorted by bin."""
    bins, ratio = np.asarray(bins), np.asarray(ratio, float)
    st = np.zeros(len(bins), bool); on = np.zeros(len(bins), bool)
    for a, b in segments(bins):
        s = starved_hyst(ratio[a:b])
        st[a:b] = s
        if b - a > HORIZON:
            on[a:b - HORIZON] = (~s[:-HORIZON]) & s[HORIZON:]
    return st, on


def events(bins, onset):
    """Events = runs of consecutive onset windows (same segment). -> list of (first_idx, last_idx)."""
    ev, i, n = [], 0, len(onset)
    bins = np.asarray(bins)
    while i < n:
        if onset[i]:
            j = i
            while j + 1 < n and onset[j + 1] and bins[j + 1] == bins[j] + 1:
                j += 1
            ev.append((i, j)); i = j + 1
        else:
            i += 1
    return ev
