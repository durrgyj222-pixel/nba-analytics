"""Experimental V3. Fit points minus first line on prior settled dates only."""
import numpy as np


def features(row):
    line = row['line']
    # Fixed scales. Bound the leverage of unusual roles or stale projections.
    gaps = [(row[k] - line) / 3 for k in ('projection', 'season')]
    return [1., (line - 15) / 10, *np.clip(gaps, -2, 2)]


def fit(records, scores, target):
    first = {}
    for row in sorted(records, key=lambda r: r['saved']):
        if row['date'] < target and scores.get(row['id']) is not None:
            first.setdefault(row['id'], row)
    rows = list(first.values())
    if not rows:
        return None
    x = np.array([features(r) for r in rows])
    y = np.array([scores[r['id']] - r['line'] for r in rows])
    # Shrink all effects, including the intercept, toward the market baseline.
    beta = np.linalg.solve(x.T @ x + 250 * np.eye(x.shape[1]), x.T @ y)
    return dict(method='market_residual_v1', weights=beta.tolist(),
                n=len(rows), through=max(r['date'] for r in rows))


def predict(model, row, prices):
    gap = float(np.dot(model['weights'], features(row)))
    p = round(max(0., row['line'] + gap), 3)
    side = int(p > row['line']) - int(p < row['line'])
    return dict(model, projection=p, side=side, tier='Uncalibrated' if side else 'Tie',
                over=prices['Over'] if side > 0 else None,
                under=prices['Under'] if side < 0 else None)
