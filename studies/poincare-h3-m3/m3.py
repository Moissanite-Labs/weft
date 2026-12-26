"""Additive M₃ memory edits with fixed keys and identity value transport."""

from dataclasses import dataclass

import numpy as np
from numpy.linalg import norm


def perpendicular(anchors, v):
    """Project away the span of orthonormal anchor columns."""
    return v - anchors @ (anchors.T @ v)


@dataclass
class Layer:
    inputs: np.ndarray
    base: np.ndarray
    anchors: np.ndarray
    free_key: np.ndarray

    @classmethod
    def prepare(cls, weight, key, anchors):
        """Keep the original inputs for measuring the actual change in readout."""
        key, anchors = np.asarray(key, dtype=float), np.asarray(anchors, dtype=float)
        if key.ndim != 1 or anchors.ndim != 2 or not anchors.shape[1]:
            raise ValueError("expected a key vector and at least one anchor column")
        inputs = np.column_stack((key, anchors))
        x = inputs[:, 1:]
        if not (abs(norm(key) - 1) < 1e-12 and
                norm(x.T @ x - np.eye(x.shape[1])) < 1e-12):
            raise ValueError("expected a unit key and orthonormal anchors")
        q = np.linalg.qr(x)[0]
        return cls(inputs, weight @ inputs, q, perpendicular(q, inputs[:, 0]))


def capped(update, tau):
    """Leave room for rounding when enforcing the Frobenius norm budget."""
    size = norm(update)
    if not np.isfinite(size) or not 0 <= tau < np.inf:
        raise ValueError("invalid update or cap")
    if size:
        update *= min(1., tau * (1 - 8 * np.finfo(float).eps) / size)
    if norm(update) > tau:
        raise ArithmeticError("layer cap exceeded")
    return update


def inject(layers, target, tau):
    """Return rank-one weight edits. A single multiplier prevents overshoot."""
    target = np.asarray(target, dtype=float)
    if (not layers or target.shape != (layers[0].base.shape[0],)
            or not abs(norm(target) - 1) < 1e-12):
        raise ValueError("expected layers and a unit target")
    updates = []
    for layer in layers:
        key = layer.free_key
        size = norm(key, axis=0)
        direction = key / size if size > 1e-14 else np.zeros_like(key)
        updates.append(capped(tau * np.outer(target, direction), tau))
    return fit(layers, updates, target)


def fit(layers, updates, target, anchor_cap=None):
    """Scale the edits together, then measure the change against the base outputs."""
    changes = [edit @ layer.inputs for edit, layer in zip(updates, layers, strict=True)]
    base = sum(layer.base for layer in layers)
    change = sum(changes)
    y = change[:, 0]
    square = y @ y
    scale = float(np.clip((target @ y) / square, 0., 1.)) if square else 0.
    if anchor_cap is not None:
        if not 0 <= anchor_cap < np.inf:
            raise ValueError("invalid anchor cap")
        drift = norm((base + scale*change - base)[:, 1:], axis=0).max()
        scale *= min(1., anchor_cap / max(drift, 1e-15))
    actual = base + scale*change - base
    error = norm(actual[:, 0] - target) / norm(target)
    stats = dict(recall=float(1 - error), scale=scale,
                 anchor=float(norm(actual[:, 1:], axis=0).max()),
                 layer_anchor=float(scale * max(norm(v[:, 1:], axis=0).max() for v in changes)))
    return [scale * edit for edit in updates], stats


def compact_wy(reflectors):
    """Householder product H₁…Hₙ in compact I - V T Vᵀ form."""
    v = np.column_stack(reflectors)
    if v.shape[0] != 5 or not np.isfinite(v).all():
        raise ValueError("expected five-dimensional reflectors")
    t = np.zeros((v.shape[1], v.shape[1]))
    for i, h in enumerate(v.T):
        if not 0 < h @ h < np.inf:
            raise ValueError("zero reflector")
        beta = 2 / float(h @ h)
        t[i, i] = beta
        t[:i, i] = -beta * t[:i, :i] @ (v[:, :i].T @ h)
    return np.eye(5) - v @ t @ v.T


def wy_cycle():
    """Four adjacent swaps send k → c → d → e → b → k."""
    eye = np.eye(5)
    return compact_wy([eye[i] - eye[i+1] for i in range(4)])


def rotate(frame, block, x):
    """Apply the O(5) block within the frame, leaving its complement fixed."""
    return x + frame @ ((block - np.eye(5)) @ (frame.T @ x))
