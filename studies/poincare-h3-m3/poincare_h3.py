"""Causal FP64 spinor updates on triples, with optional per-row quantisation."""

import math

import numpy as np
from numpy.linalg import norm


def quantise(x, bits):
    """Symmetric nearest-even codes, rescaled independently along the last axis."""
    if bits not in (4, 8):
        raise ValueError("expected four or eight bits")
    if not np.isfinite(x).all():
        raise ValueError("quantisation requires finite values")
    hi = 2 ** (bits - 1) - 1
    scale = np.max(abs(x), axis=-1, keepdims=True) / hi
    scale = np.where(scale > 0, scale, 1.)
    return np.clip(np.rint(x / scale), -hi, hi) * scale


def _dot(x, y):
    return (x * y).sum(-1, keepdims=True)


def _rms(x):
    return x / np.sqrt((x * x).mean(-1, keepdims=True) + 1e-6)


def _interior(x):
    # A point strictly inside the ball can round onto its boundary in FP64.
    square = _dot(x, x)
    if np.any(square >= 1):
        if np.any(square > 1 + 1e-13):
            raise ArithmeticError("ball escaped")
        radius = 1 - 4 * np.finfo(float).eps
        x = x * np.where(square >= 1, radius / np.sqrt(np.maximum(square, 1)), 1.)
    if not np.all(_dot(x, x) < 1):
        raise ArithmeticError("invalid ball state")
    return x


def lift(x):
    """Map real triples to x / sqrt(1 + |x|²), even for large finite inputs."""
    x = np.asarray(x, dtype=float)
    if x.shape[-1:] != (3,) or not np.isfinite(x).all():
        raise ValueError("expected finite triples")
    scale = np.max(abs(x), axis=-1, keepdims=True)
    scale = np.where(scale > 1e150, scale, 1.)
    x = x / scale
    return _interior(x / np.sqrt((1 / scale)**2 + _dot(x, x)))


def mobius(a, x):
    """Translate x by a in the closed unit ball, excluding antipodal sphere pairs.

    Raise ValueError if the denominator is at or below FP64 machine epsilon.
    """
    aa, xx, ax = _dot(a, a), _dot(x, x), _dot(a, x)
    denominator = 1 + 2*ax + aa*xx
    if np.any(denominator <= np.finfo(float).eps):
        raise ValueError("singular Möbius translation")
    return ((1 + 2*ax + xx)*a + (1 - aa)*x) / denominator


def _field(field):
    size = np.sqrt(_dot(field, field))
    return field / np.maximum(size, 1e-30), .15 * np.tanh(size)


def poincare_h3(x, field):
    """Cayley rotation followed by a Möbius translation along the field axis."""
    axis, t = _field(field)
    rotated = ((1 - t*t)*x + 2*t*np.cross(axis, x)
               + 2*t*t*_dot(axis, x)*axis) / (1 + t*t)
    return mobius(np.tanh(.5*t)*axis, rotated)


def bounded_llg(x, field):
    """Independent sphere formula for the same frozen field and damping."""
    axis, t = _field(field)
    phi = 2 * np.arctan(t)
    parallel = _dot(axis, x)
    tangent = x - parallel * axis
    c = np.tanh(t)
    return ((parallel + c)*axis + (np.cos(phi)*tangent + np.sin(phi)*np.cross(axis, x))
            / np.cosh(t)) / (1 + parallel*c)


def causal_run(tokens, weights, arm="ball", bits=0, steps=8):
    """Yield (batch, time, width) states. Each weight is a square projection."""
    tokens = np.asarray(tokens, dtype=float)
    batch, length, width = tokens.shape
    if not width or width % 3 or not length or not np.isfinite(tokens).all():
        raise ValueError("expected finite token sequences of triples")
    shape = (batch, length, width // 3, 3)
    triples = tokens.reshape(shape)
    if arm == "ball":
        initial = lift(triples)
    elif arm == "rms_llg":
        size = np.sqrt(_dot(triples, triples))
        if np.any(size == 0):
            raise ValueError("zero triple has no direction on the sphere")
        initial = triples / size
    elif arm == "rms":
        initial = _rms(tokens) / math.sqrt(3)
    else:
        raise ValueError("unknown update rule")

    projections = []
    for w in weights:
        w = np.asarray(w, dtype=float)
        if w.shape != (width, width) or not 0 < norm(w) < math.inf:
            raise ValueError("invalid projection")
        v = quantise(w, bits) if bits else w
        projections.append(v * math.sqrt(width) / norm(w))
    if not projections or steps < 1:
        raise ValueError("expected projections and a positive step count")

    state = initial.reshape(tokens.shape)
    counts = np.arange(1, length + 1)[None, :, None]
    for k in range(steps):
        context = .75 * state + .25 * np.cumsum(state, axis=1) / counts
        inputs = math.sqrt(3) * context if arm == "ball" else _rms(context)
        dense = quantise(inputs, 8) if bits else inputs
        field = dense @ projections[k % len(projections)].T
        if bits:
            field = quantise(field, 8)
        if arm == "rms":
            state = _rms(state + .15 * field) / math.sqrt(3)
        else:
            x, f = state.reshape(shape), field.reshape(shape)
            if arm == "ball":
                updated = _interior(poincare_h3(x, f))
            else:
                updated = bounded_llg(x, f)
                if (np.max(abs(_dot(updated, updated) - 1)) > 1e-11
                        or np.max(abs(updated - poincare_h3(x, f))) > 1e-11):
                    raise ArithmeticError("sphere boundary mismatch")
            state = updated.reshape(tokens.shape)
        if not np.isfinite(state).all():
            raise ArithmeticError("non-finite state")
        yield state
