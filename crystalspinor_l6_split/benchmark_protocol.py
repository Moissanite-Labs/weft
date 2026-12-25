"""Training, evaluation and worker support for the split-channel benchmark."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import csv
import gc
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import threading
import tempfile
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

import crystalspinor_model_v2b as model
from crystalspinor_model_v2 import StreamState, q214

PROCESS_START = time.monotonic()

SEEDS = (101, 202, 303)

TASKS = ("T1", "T2", "T3")

BATCH, MICRO, TRAIN_STEPS = 32, 32, 1200

VRAM = int(2.5 * 2**30)

MODES = {"fp32": None, "q115_nearest": model.NEAREST,
         "q115_truncate": model.TRUNCATE, "w8a8": None, "feedback": model.FEEDBACK, "row_pow2": model.NEAREST}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def rng(task, seed, sample):
    return np.random.default_rng(np.random.SeedSequence([20261225, int(task[1]), seed, sample]))

def corpus(directory):
    val_path, test_path = (directory / f"wikitext2_{part}.txt" for part in ("val", "test"))
    val, test = val_path.read_bytes(), test_path.read_bytes()
    split = test.index(b"\n", len(test) - 131072) + 1
    train, held = val + b"\n" + test[:split], test[split:]

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    return tuple(np.frombuffer(part, dtype=np.uint8) for part in (train, held[:16384], held[16384:])) + ({
        "source": "WikiText-2 byte split with disjoint calibration",
        "source_sha256": {val_path.name: digest(val), test_path.name: digest(test)},
        "test_split_byte": split, "calibration_bytes": 16384, "train_sha256": digest(train),
        "calibration_sha256": digest(held[:16384]), "eval_sha256": digest(held[16384:]),
    },)

def lm_batch(stream, random, batch, length):
    starts = random.integers(0, len(stream) - length, size=batch)
    strip = stream[starts[:, None] + np.arange(length + 1)]
    return strip[:, :-1], strip[:, 1:], None

def recall_batch(random, batch, length, needles=1, decoy=False):
    require(length >= 24 and 1 <= needles <= 8, "Invalid recall length or number of needles")
    x = random.integers(32, 64, size=(batch, length))
    x[:, 0] = 113
    slots = np.arange(4 if length < 64 else 8, min(length - 11, 41), 4)
    require(len(slots) >= needles, "Recall layout has too few binding slots")
    positions = np.sort(np.stack([random.choice(slots, needles, replace=False) for _ in range(batch)]), axis=-1)
    keys = np.stack([random.choice(16, needles, replace=False) for _ in range(batch)])
    values = random.integers(0, 16, (batch, needles))
    rows = np.arange(batch)
    choice = random.integers(0, needles, batch)
    wanted = values[rows, choice].copy()
    if decoy:
        # Independently redraw the written values while keeping the old answer.
        redraw = random.integers(0, 16, values.shape)
        values = redraw
    x[rows[:, None], positions] = 80 + keys
    x[rows[:, None], positions + 1] = 96 + values
    x[:, length - 9] = 112
    x[:, length - 8] = 80 + keys[rows, choice]
    return x, 96 + wanted, length - 8

def packed_recall(random, batch, length=256):
    """Eight distinct keys, independent values, random order of eight queries."""
    x = random.integers(32, 64, (batch, length))
    x[:, 0] = 113
    rows = np.arange(batch)[:, None]
    slots = np.sort(random.random((batch, 9)).argsort(1)[:, :8], axis=1) * 4 + 8
    keys = random.random((batch, 16)).argsort(1)[:, :8] + 80
    values = random.integers(96, 112, keys.shape)
    order = random.random(keys.shape).argsort(1)
    pos = np.broadcast_to(np.arange(length-120, length, 16), keys.shape).copy()
    x[rows, slots] = keys
    x[rows, slots + 1] = values
    x[rows, pos - 1] = 112
    x[rows, pos] = keys[rows, order]
    return x, values[rows, order], pos

def packed_math(random, batch):
    # Disjoint causal 32-token slots. Alternate the operation within each row.
    x, y, pos = math_batch(random, batch*8, (1, 4), 32)
    return x.reshape(batch, 256), y.reshape(batch, 8), pos.reshape(batch, 8) + 32*np.arange(8)

def training_batch(task, seed, index, stream):
    random = rng(task, seed, index)
    if task == "T2":
        return packed_recall(random, BATCH)
    if task == "T3":
        return packed_math(random, BATCH)
    return lm_batch(stream, random, BATCH, 256)

def mod_step(value, leaf, modulus):
    return (value + leaf) % modulus

def math_batch(random, batch, depths, length=128):
    """Balanced operations, uniform independent leaves and addition/XOR at every node."""
    require(length >= 2 * depths[1] + 2, "Math expression does not fit")
    # Padding follows a sequence-final answer marker for each row, and is causal-masked
    # implicitly because only states at the row's marker enter the objective.
    x = np.full((batch, length), 127, dtype=np.int64)
    target, pos = np.empty(batch, dtype=np.int64), np.empty(batch, dtype=np.int64)
    for i in range(batch):
        parity = i % 2
        modulus = 2 if parity else 5
        depth = int(random.integers(depths[0], depths[1] + 1))
        value = int(random.integers(modulus))
        expr = [120 + value]
        for _ in range(depth):
            leaf = int(random.integers(modulus))
            other = [120 + leaf]
            expr = (expr + other if random.integers(2) else other + expr) + [114 if parity else 115]
            value = mod_step(value, leaf, modulus)
        x[i, :len(expr)] = expr
        x[i, len(expr)] = 118 if parity else 119
        target[i], pos[i] = 120 + value, len(expr)
    return x, target, pos

def batch_for(task, seed, sample, stream, batch, length, needles=1, decoy=False, depths=(1, 4)):
    random = rng(task, seed, sample)
    if task == "T1":
        return lm_batch(stream, random, batch, length)
    if task == "T2":
        return recall_batch(random, batch, length, needles, decoy)
    return math_batch(random, batch, depths, length)

def to_device(batch, device, slice_rows=slice(None)):
    x, y, position = batch
    x = torch.as_tensor(x[slice_rows].copy(), dtype=torch.long, device=device)
    y = torch.as_tensor(y[slice_rows].copy(), dtype=torch.long, device=device)
    if isinstance(position, np.ndarray):
        position = torch.as_tensor(position[slice_rows], device=device)
        rows = torch.arange(len(x), device=device)
        position = (rows[:, None] if position.ndim == 2 else rows, position)
    return x, y, position

def task_logits(net, state, ids, target, position, task, linear, boundary):
    logits = net.readout(state, position, linear, boundary)
    if task == "T2":
        return logits[..., 96:112], target - 96
    if task == "T3":
        parity = ids[position] == 118
        logits = logits[..., 120:125].masked_fill(
            parity[..., None] & (torch.arange(5, device=ids.device) >= 2), -torch.inf)
        return logits, target - 120
    return logits, target

def objective(net, task, tensors):
    ids, target, position = tensors
    anchor = net.embed(ids)
    state = anchor
    for _ in range(4):
        state = net.refine(state, anchor, model.mixed_linear)
    logits, labels = task_logits(net, state, ids, target, position, task,
                                  model.mixed_linear, model.identity_boundary)
    loss = F.cross_entropy(logits.flatten(0, -2), labels.flatten())
    loss.backward()
    norm = nn.utils.clip_grad_norm_(net.parameters(), 1.0)
    return torch.stack((loss.detach(), norm))

class TrainingGraphs:
    """Capture only the shape-static forward/backward. AdamW and LR stay eager."""
    def __init__(self, net, opt, batches, device):
        self.net, self.opt, self.device = net, opt, device
        self.graphs = {}
        self.inputs = {}
        self.outputs = {}
        side = torch.cuda.Stream()
        side.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(side):
            for i, task in enumerate(TASKS):
                tensors = to_device(batches[i], device)
                self.inputs[task] = tensors
                opt.zero_grad(set_to_none=False)
                objective(net, task, tensors)
        torch.cuda.current_stream().wait_stream(side)
        # Preallocate stable gradient buffers shared by all three tasks.
        grads = [p.grad for p in net.parameters()]
        require(all(x is not None for x in grads), "missing gradient")
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        pool = torch.cuda.graph_pool_handle()
        for task in TASKS:
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, pool=pool, stream=side):
                opt.zero_grad(set_to_none=False)
                self.outputs[task] = objective(net, task, self.inputs[task])
            self.graphs[task] = graph
            require(all(x is p.grad for x,p in zip(grads, net.parameters())), "unstable grad buffer")

    def step(self, step, batch):
        task = TASKS[step%3]
        ids, labels, position = self.inputs[task]
        ids.copy_(torch.from_numpy(batch[0]))
        labels.copy_(torch.from_numpy(batch[1]))
        if position is not None:
            position[1].copy_(torch.from_numpy(batch[2]))
        self.opt.param_groups[0]["lr"] = .003 * (1 + math.cos(math.pi * step / TRAIN_STEPS)) / 2
        self.graphs[task].replay()
        self.opt.step()
        return self.outputs[task].clone()

def training_batches(seed, stream):
    batches = []
    digest = hashlib.sha256()
    for i in range(TRAIN_STEPS):
        batch = training_batch(TASKS[i%3], seed, i, stream)
        for a in batch:
            if a is not None:
                digest.update(a.tobytes())
        batches.append(batch)
    return batches, digest.hexdigest()

class Audit:
    """Collect device-side reductions and copy grouped statistics when the run ends."""
    def __init__(self):
        self.groups = defaultdict(list)
        self.rate_pairs = []
        self.denominators = []
        self.crest = []
        self.dynamic = False
        self.stick = []

    def __call__(self, name, before, after, lsb):
        finite = before.isfinite()
        absolute = torch.where(finite, before.abs(), 0)
        q115 = name != "w8a8"
        low, high = (-32768, 32767) if q115 else (-127, 127)
        if name == "ewald_q411":
            low, high = -16384, 16383
        ratio = before / lsb
        residual = torch.where(finite, ((before - after) / lsb).abs(), 0)
        stats = torch.stack((absolute.amax(), residual.amax(),
                             ((ratio < low) | (ratio > high)).sum().double(), (~(finite & after.isfinite())).sum()))
        self.groups[name].append((stats, before.numel()))

    def stuck(self, old, raw, new):
        changed = old.ne(0) & old.ne(raw)
        self.stick.append(torch.stack(((changed & new.eq(old)).sum(), changed.sum())))

    def kernel(self, name, stats, count):
        if stats.shape[1] == 6:
            self.stick.append(stats[:, 4:].to(torch.int64).sum(0))
            stats = stats[:, :4]
        reduced = torch.cat((stats[:, :2].amax(0), stats[:, 2:].sum(0, dtype=torch.float64)))
        self.groups[name].append((reduced, count))

    def rates(self, rate):
        # For code 1 and 2, compare both rounding rules on the same live rates.
        self.rate_pairs.append(torch.stack((torch.round(rate).eq(1).sum(),
                                            (2 * rate).round().eq(2).sum(),
                                            rate.trunc().eq(1).sum(),
                                            (2 * rate).trunc().eq(2).sum(),
                                            rate.new_tensor(rate.numel(), dtype=torch.int64))))

    def report(self):
        result = {}
        for name, values in self.groups.items():
            reduced = torch.stack([stats for stats, _ in values])
            peak, residual = reduced[:, :2].amax(0).tolist()
            clips, nonfinite = reduced[:, 2:].sum(0,dtype=torch.float64).tolist()
            result[name] = {"pre_store_peak": peak, "max_residual_lsb": residual,
                            "saturation": int(clips), "nonfinite": int(nonfinite),
                            "values": sum(count for _, count in values)}
        if self.rate_pairs:
            n1, n2, t1, t2, total = torch.stack(self.rate_pairs).sum(0).tolist()
            result["r_stick"] = {"nearest_code1": n1, "nearest_code2": n2,
                                 "truncate_code1": t1, "truncate_code2": t2, "rates": total}
        if self.stick:
            same, changed = torch.stack(self.stick).sum(0).tolist()
            result["live_stick"] = dict(stuck=same, eligible=changed,
                                        fraction=same/changed if changed else None)
        if self.crest:
            result["sphere_crest_max"] = torch.stack(self.crest).amax().item()
        if self.denominators:
            result["hopf_denominator_min"] = torch.stack(self.denominators).amin().item()
        return result

class Precision:
    def __init__(self, name, frozen=None, collect=None):
        self.name, self.frozen, self.collect = name, frozen, collect
        self.weights = {}
        self.audit = Audit()
        self.audit.dynamic = name == "row_pow2"

    def linear(self, module, x, *, weight=None):
        if self.collect is not None:
            peak = x.abs().amax()
            self.collect[module] = torch.maximum(self.collect.get(module, peak), peak)
        xw = module.weight if weight is None else weight
        if self.name == "fp32":
            return F.linear(x, xw, module.bias)
        if module not in self.weights:
            if self.name == "w8a8":
                groups = F.pad(xw, (0, (-xw.shape[-1]) % 128)).unflatten(-1, (-1, 128))
                peak = groups.abs().amax(-1, keepdim=True)
                scale = torch.where(peak > 0, (peak / 127) * (1 + 2**-22), 1)
                quant = ((groups / scale).round().clamp(-127, 127) * scale).flatten(1)[:, :xw.shape[-1]]
                self.audit("w8a8", groups, quant.reshape_as(groups) if groups.numel()==quant.numel() else F.pad(quant, (0, (-xw.shape[-1]) % 128)).reshape_as(groups), scale)
                bias = module.bias
            else:
                quant, scale = model.pow2_q115(xw)
                self.audit("linear_weight", xw, quant, scale * model.LSB)
                bias = module.bias
                if bias is not None:
                    quant_bias, bias_scale = model.pow2_q115(bias)
                    self.audit("linear_bias", bias, quant_bias, bias_scale * model.LSB)
                    bias = quant_bias
            self.weights[module] = quant, bias
        quant, bias = self.weights[module]
        if x.is_cuda:
            if self.name == "w8a8":
                return F.linear(model.audited_store(x, 2, self.audit, "w8a8"), quant, bias)
            activated = model.audited_store(x, 1, self.audit, "linear_input")
            raw = F.linear(activated, quant, bias)
            return model.audited_store(raw, 1, self.audit, "linear_output")
        if self.name == "w8a8":
            peak = x.abs().amax()
            scale = torch.where(peak > 0, (peak / 127) * (1 + 2**-22), 1)
            activated = (x / scale).round().clamp(-127, 127) * scale
            self.audit("w8a8", x, activated, scale)
            return F.linear(activated, quant, bias)
        activated, scale = model.pow2_q115(x)
        self.audit("linear_input", x, activated, scale * model.LSB)
        raw = F.linear(activated, quant, bias)
        stored, out_scale = model.pow2_q115(raw)
        self.audit("linear_output", raw, stored, out_scale * model.LSB)
        return stored

    def boundary(self, name, x):
        # Both Q1.15 variants share the linear and sphere policy. Only recurrent
        # stores differ, so the comparison can isolate their effect on BPB.
        if MODES[self.name] is None:
            return x
        if x.is_cuda:
            return model.audited_store(x, 0, self.audit, name)
        sphere = x.unflatten(-1, (-1, 3))
        crest = sphere.abs().amax(-1) / sphere.square().mean(-1).clamp_min(1e-30).sqrt()
        self.audit.crest.append(crest.amax())
        quant = q214(x)
        self.audit(name, x, quant, model.Q214)
        return quant

def eval_cases(seed, stream, smoke):
    sizes = (16, 32, 64) if smoke else (256, 1024)
    # Pair 256 windows by starting byte, scoring each requested length in full.
    big = sizes[-1]
    count = 1 if smoke else 256
    strip = lm_batch(stream, rng("T1", seed, 10001), count, big)
    for length in sizes:
        yield "T1", str(length), (strip[0][:,:length], strip[1][:,:length], None), (4,)
    for needles in ((1,) if smoke else (1, 4, 8)):
        yield "T2", f"recall_{needles}", recall_batch(rng("T2", seed, 10001 + needles),
                                                     2 if smoke else 256, big, needles), (4,)
    x,y,pos = recall_batch(rng("T2", seed, 10002), 2 if smoke else 256, big, 1)
    perm = rng("T2", seed, 10040).permutation(len(y))
    x[:, :44] = x[perm, :44]
    yield "T2", "permutation", (x, y, pos), (4,)
    # Same record layout, same queries and same scored old values as the paired recall set.
    yield "T2", "decoy_1", recall_batch(rng("T2", seed, 10002), 2 if smoke else 256, big, 1, True), (4,)
    for label, depths in (("id", (1, 4)), ("ood", (5, 8))):
        size = 4 if smoke else 256
        yield "T3", label, math_batch(rng("T3", seed, 10001 + depths[0]), size, depths, 32), (1, 4, 8, 12)

def eval_one(net, task, batch, depths, precision, device, smoke, settings):
    out = {k: [] for k in depths}
    micro = 2 if smoke else min(256, 32768 // batch[0].shape[1])
    linear, boundary = precision.linear, precision.boundary
    bad = torch.zeros((),dtype=torch.int64,device=device)
    for offset in range(0, len(batch[0]), micro):
        ids, target, position = to_device(batch, device, slice(offset, offset + micro))
        anchor = net.embed(ids, boundary)
        state = anchor
        for k in range(1, max(depths) + 1):
            state = net.refine(state, anchor, linear, boundary, mode=MODES[precision.name],
                               audit=precision.audit if MODES[precision.name] else None,
                               **settings)
            bad += (~state.isfinite()).sum()
            if k not in out:
                continue
            logits, y = task_logits(net, state, ids, target, position, task, linear, boundary)
            correct = logits.argmax(-1).eq(y)
            loss = F.cross_entropy(logits.flatten(0, -2), y.flatten(), reduction="sum")
            margin = logits.topk(2, dim=-1).values.diff(dim=-1).abs().sum()
            row = [loss, correct.sum(), loss.new_tensor(y.numel()), margin]
            if task == "T3":
                parity = ids[position] == 118
                row += [(correct & parity).sum(), parity.sum(), (correct & ~parity).sum(), (~parity).sum()]
            out[k].append(torch.stack(row))
    require(not bad.item(), "Nonfinite evaluation state")
    result = {}
    for k, rows in out.items():
        loss, correct, total, margin, *separate = torch.stack(rows).sum(0).tolist()
        require(math.isfinite(loss) and math.isfinite(margin), f"Nonfinite loss or margin in {task} at K={k}")
        row = {"n": int(total), "correct": int(correct), "accuracy": correct / total,
               "mean_logit_margin": margin / total}
        if task == "T1":
            row["bpb"] = loss / total / math.log(2)
        if separate:
            row["parity_accuracy"] = separate[0] / separate[1]
            row["mod5_accuracy"] = separate[2] / separate[3]
        result[str(k)] = row
    return result

@torch.inference_mode()
def recovery(net, ids, settings):
    anchor = net.embed(ids)
    state = anchor
    for _ in range(4):
        state = net.refine(state, anchor, **settings)
    spin = state.unflatten(-1, (-1, 3))
    vector = torch.arange(spin.numel(), device=spin.device, dtype=spin.dtype).reshape_as(spin)
    vector = (0.732 * vector).sin()
    tangent = F.normalize(vector - (vector * spin).sum(-1, keepdim=True) * spin, dim=-1)
    kicked = (math.cos(.01) * spin + math.sin(.01) * tangent).flatten(-2)
    if not hasattr(net,"cfg"):
        kicked = state + .01 * F.normalize(vector,dim=-1).flatten(-2)
    distance = torch.linalg.vector_norm(state - kicked).clamp_min(1e-30)
    for _ in range(4):
        # Fuse the two copies in the independent batch dimension.
        state, kicked = net.refine(torch.cat((state, kicked)), torch.cat((anchor, anchor)),
                                  **settings).chunk(2)
    gain = (torch.linalg.vector_norm(state - kicked) / distance).item()
    return math.log(max(gain, 1e-30)) / 4 if math.isfinite(gain) else None

def replay(net, ids, depth, *, seam, mode=None, alpha_recip=1.0, zero_bank=False):
    state = net.initial_state(len(ids), depth, mode, zero_bank=zero_bank)
    outputs = []
    for tick, event in enumerate(ids.unbind(1)):
        if tick == seam:
            serialized = io.BytesIO()
            torch.save({"tick": state.tick, "layers": [tuple(layer) for layer in state.layers]}, serialized)
            serialized.seek(0)
            checkpoint = torch.load(serialized, map_location=ids.device, weights_only=True)
            restored = StreamState(checkpoint["tick"], tuple(model.LayerState(*p)
                                                                    for p in checkpoint["layers"]))
            # Replay a rejected write from the same immutable input state, then roll back.
            net.step((event + 1) % 256, restored, mode=mode, alpha_recip=alpha_recip, zero_bank=zero_bank)
            state = restored
        out, state = net.step(event, state, mode=mode, alpha_recip=alpha_recip, zero_bank=zero_bank)
        outputs.append(out)
    return torch.stack(outputs, 1), state

def equal_carries(left, right):
    if left.tick != right.tick or len(left.layers) != len(right.layers):
        return False
    for a, b in zip(left.layers, right.layers):
        if not torch.equal(a.spin, b.spin) or not torch.equal(a.history, b.history):
            return False
        if (a.bank is None) != (b.bank is None):
            return False
        if a.bank is not None and not torch.equal(a.bank, b.bank):
            return False
    return True

@torch.inference_mode()
def track_e(factory, device, out):
    torch.random.default_generator.manual_seed(101)
    net = factory().to(device).eval()
    ids = torch.arange(34, device=device).reshape(2, 17)
    depth = 4
    for name, decay, zero_bank, mode in (
        ("E0", 1.0, True, None), ("E1", .85, False, None),
        ("E3", 1.0, False, model.NEAREST),
    ):
        streamed, carry = replay(net, ids, depth, seam=8, mode=mode,
                                 alpha_recip=decay, zero_bank=zero_bank)
        direct, direct_carry = replay(net, ids, depth, seam=-1, mode=mode,
                                      alpha_recip=decay, zero_bank=zero_bank)
        exact = torch.equal(streamed, direct) and equal_carries(carry, direct_carry)
        require(exact, f"{name} changed after serialization and rollback")
        anchor = net.embed(ids)
        state = anchor
        for _ in range(depth):
            state = net.refine(state, anchor, mode=mode, alpha_recip=decay, zero_bank=zero_bank)
        whole = net.readout(state)
        diff = (whole - streamed).abs().amax().item()
        tolerance = 1e-5 if mode is None else .01
        require(diff < tolerance, f"{name} streaming trajectory mismatch of {diff}")
        carry_values = sum(s.spin.numel() + (s.bank.numel() if s.bank is not None else 0)
                           for s in carry.layers)
        out[name] = {"passed": True, "serialization_replay_bit_exact": exact,
                     "whole_sequence_max_logit_error": diff,
                     "whole_sequence_decisions_equal": bool(torch.equal(whole.argmax(-1), streamed.argmax(-1))),
                     "whole_sequence_tolerance": tolerance, "allocated_carry_bytes": (carry_values + sum(s.history.numel() for s in carry.layers)) * 4 + 8,
                     "q115_grid_equivalent_carry_bytes": carry_values * 2 + sum(s.history.numel() for s in carry.layers)*4 + 8 if mode else None}
        if mode:
            require(all(torch.equal(layer.spin, model.q115(layer.spin)) and
                        (layer.bank is None or torch.equal(layer.bank, model.q411(layer.bank)))
                        for layer in carry.layers), "E3 state escaped Q1.15 grid")
    # Static orthogonal keys. With beta=1 each write is an exact overwrite, and
    # a same-tick query exposes any accidental read-before-write implementation.
    key = torch.eye(4, device=device).repeat(4, 1).reshape(1, 16, 1, 4)
    value = torch.arange(1, 17, device=device, dtype=torch.float32).reshape(1, 16, 1, 1) / 32
    gate = torch.ones_like(value[..., 0])
    bank = key.new_zeros(1, 1, 1, 4)
    before, after = [], []
    for k, v, g in zip(key.unbind(1), value.unbind(1), gate.unbind(1)):
        old, _ = model.ewald_write(k, k, v, g, bank, read_before_write=True)
        result, bank = model.ewald_write(k, k, v, g, bank)
        before.append(old)
        after.append(result)
    whole, final = (model.ewald_delta_triton if key.is_cuda else model.ewald_delta_chunked)(key, key, value, gate, chunk_size=4)
    require(torch.equal(whole, value) and torch.equal(whole, torch.stack(after, 1))
            and torch.equal(final, bank) and not torch.equal(whole, torch.stack(before, 1)),
            "E2 read-after-write or static key control failed")
    out["E2"] = {"passed": True, "static_key_bit_exact": True, "read_before_write_detected": True}

    out["E4"] = sticking_probe(device)
    # Gamma=0, H=s'(t) on an equatorial circle. Frozen-field exact slices
    # converge to the moving-field trajectory as the sampling step shrinks.
    errors = []
    for n in (8, 32, 128):
        t = torch.arange(n, dtype=torch.float64, device=device) / n
        field = torch.stack((-t.sin(), t.cos(), torch.zeros_like(t)), -1)[None, :, None]
        u, b, _ = model.build_pcs_factors(field, 1.0, 0.0, 1 / n)
        start = model.lift(field.new_tensor([[[1., 0., 0.]]]))
        path, _ = model.pcs_wy_scan_chunked(u, b, start)
        error = torch.linalg.vector_norm(path[0, -1, 0] -
                                         field.new_tensor((math.cos(1), math.sin(1), 0))).item()
        errors.append(error)
    require(errors[2] < errors[1] < errors[0] and errors[2] < .01, "Moving-field probe failed")
    out["E5"] = {"passed": True, "moving_field_gamma0_errors": errors}

def sticking_probe(device):
    # A real PCS slice with a constant protected component and a contracting
    # component resolves the signed scalar witness inside the actual PCS store.
    codes = torch.arange(-2, 3, dtype=torch.float32, device=device)
    psi = torch.zeros(1, len(codes), 2, 2, device=device)
    psi[..., 0, 0] = .5
    psi[..., 1, 0] = codes * model.LSB
    field = torch.zeros(1, 12, len(codes), 3, device=device)
    field[..., 2] = 1
    u, beta, _ = model.build_pcs_factors(field, -math.log(.8), 0.)
    matrix = model.pcs_matrices(u, beta)
    output = {}
    for mode in (model.NEAREST, model.TRUNCATE):
        audit = Audit()
        path, _ = model.pcs_recurrent(matrix, psi, mode, 16, audit)
        final = (path[0, -1, :, 1, 0] / model.LSB).int().tolist()
        first = (path[0, 0, :, 1, 0] / model.LSB).int().tolist()
        output[mode] = {"first_codes": first, "final_codes": final,
                        "fixed_count": sum(x == y for x, y in zip(range(-2, 3), first)),
                        "audit": audit.report()}
    require(output[model.NEAREST]["final_codes"] == [-2, -1, 0, 1, 2]
            and output[model.TRUNCATE]["final_codes"] == [0] * 5,
            "E4 scalar PCS recurrence did not separate rounding modes")
    return {"passed": True, "q": "4/5", "fixture_codes": output}

class NVMLSampler:
    def __init__(self):
        self.points = []
        self.peak_mib = 0.
        self.proc = subprocess.Popen(["nvidia-smi", "-i", "0", "--query-gpu=power.draw,memory.used",
                                      "--format=csv,noheader,nounits", "-lms", "100"],
                                     stdout=subprocess.PIPE, text=True)
        self.thread = threading.Thread(target=self.capture, daemon=True)
        self.thread.start()

    def capture(self):
        for row in csv.reader(self.proc.stdout):
            try:
                watts, memory = map(float, row)
            except ValueError:
                continue
            if math.isfinite(watts) and math.isfinite(memory):
                self.points.append((time.monotonic(), watts, memory))
                self.peak_mib = max(self.peak_mib, memory)

    def finish(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=2)
        self.thread.join(timeout=2)
        self.proc.stdout.close()
        points = self.points[:]
        energy = sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(points, points[1:]))
        span = points[-1][0] - points[0][0] if len(points) > 1 else 0
        return {"method": "NVML, 100 ms, gross board power",
                "samples": len(points), "span_s": span, "joules": energy if span else None,
                "mean_w": energy / span if span else None, "peak_w": max((p[1] for p in points), default=None),
                "peak_vram_mib": self.peak_mib}

def gpu_snapshot():
    gpu = subprocess.check_output(["nvidia-smi", "-i", "0", "--query-gpu=name,memory.total,memory.used",
                                   "--format=csv,noheader,nounits"], text=True, timeout=5)
    name, total, used = (part.strip() for part in next(csv.reader([gpu])))
    raw = subprocess.check_output(["nvidia-smi", "-i", "0", "--query-compute-apps=pid",
                                   "--format=csv,noheader,nounits"], text=True, timeout=5)
    target = "RTX 3080 Laptop GPU"
    return {"name": target if name.endswith(target) else name, "total_mib": int(total), "used_mib": int(used),
            "compute_pids": [int(pid) for pid in raw.splitlines() if pid.strip()]}

def local_training(self,x):
    """Unroll the four depthwise taps for fusion in a static training graph."""
    w=self.taps(self.local)[:,0]
    y=F.pad(x,(0,0,3,0))
    return sum(w[:,j]*y[:,j:j+x.shape[1]] for j in range(4))+self.local.bias

def training_pair(factory, seed, device, glue):
    torch.random.default_generator.manual_seed(seed)
    net = factory().to(device)
    for block in net.blocks:
        for name, func in glue.items():
            setattr(block, name, func.__get__(block, type(block)))
    return net, torch.optim.AdamW(net.parameters(), lr=.003, weight_decay=.01, fused=True)


def save(payload, path):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

def energy(points,start,end,tokens):
    samples = [p for p in points if start<=p[0]<=end]
    require(len(samples)>=2, "Insufficient board power observations")
    trace = [(start,*samples[0][1:]),*samples,(end,*samples[-1][1:])]
    j = sum((b[0]-a[0])*(a[1]+b[1])/2 for a,b in zip(trace,trace[1:]))
    return dict(samples=len(samples),nvml_avg_power_w=j/(end-start),energy_j_per_tok=j/tokens,
                energy_tok_per_j=tokens/j,energy_wh_run=j/3600,
                peak_vram_mib=max(p[2] for p in samples))

def cleanup_cuda():
    """Release captured graphs and compiler caches. Retain every counter reading."""
    readings = []
    for attempt in range(3):
        torch.cuda.synchronize()
        gc.collect()
        torch.compiler.reset()
        if attempt:
            from torch._inductor.codecache import PyCodeCache
            PyCodeCache.cache_clear()
        clear()
        readings.append(dict(allocated=torch.cuda.memory_allocated(),
                             reserved=torch.cuda.memory_reserved()))
        if not any(readings[-1].values()):
            break
        time.sleep(.1)
    return readings

def guarded(script, path, fn, timeout, worker):
    require(os.environ.get("CUDA_VISIBLE_DEVICES") == "0",
            "Explicitly select device 0 for the benchmark")
    if worker:
        data = json.loads(path.read_text())
        require(data["status"] == "PARTIAL" and "worker_complete" not in data, "Expected a new parent run")
        torch.set_num_threads(2)
        device = torch.device("cuda:0")
        torch.cuda.set_device(device)
        torch.cuda.init()
        torch.cuda.set_per_process_memory_fraction(2.2/8.,0)
        torch.cuda.reset_peak_memory_stats(device)
        sampler = NVMLSampler()
        import traceback
        failure = None
        try:
            fn(device,data,sampler)
            torch.cuda.synchronize()
            data["worker_complete"] = True
        except Exception:
            failure = data["interruption"] = traceback.format_exc()
        finally:
            try:
                data["cleanup_samples"] = cleanup_cuda()
            finally:
                telemetry = sampler.finish()
            data.update(peak_torch_allocated_bytes=torch.cuda.max_memory_allocated(),
                        peak_torch_reserved_bytes=torch.cuda.max_memory_reserved(),
                        torch_allocated_after_teardown_bytes=torch.cuda.memory_allocated(),
                        torch_reserved_after_teardown_bytes=torch.cuda.memory_reserved(),
                        telemetry=telemetry)
            save(data,path)
        if failure:
            raise RuntimeError(failure)
        return data
    start = PROCESS_START
    initial = gpu_snapshot()
    require(initial["name"]=="RTX 3080 Laptop GPU" and initial["total_mib"]==8192
            and initial["used_mib"]<50 and not initial["compute_pids"],str(initial))
    with path.open("x", encoding="utf-8") as out:
        json.dump(dict(status="PARTIAL", initial_gpu=initial, torch=torch.__version__), out)
    try:
        proc = subprocess.run([sys.executable,"-I","-B",str(script),*sys.argv[1:],"--worker"],
                              timeout=timeout,env=dict(os.environ, TRITON_DEFAULT_FP_FUSION="1",
                                       PYTORCH_ALLOC_CONF="expandable_segments:True"))
        ok = proc.returncode==0
    except subprocess.TimeoutExpired:
        ok = False
    data = json.loads(path.read_text())
    for _ in range(10):
        post = gpu_snapshot()
        if post["used_mib"]<50 and not post["compute_pids"]:
            break
        time.sleep(.2)
    teardown = (data.get("torch_allocated_after_teardown_bytes")==0 and data.get("torch_reserved_after_teardown_bytes")==0
                and post["used_mib"]-initial["used_mib"]<50 and post["used_mib"]<50
                and not post["compute_pids"])
    data.update(post_exit_gpu=post,teardown_verified=teardown,elapsed_s=time.monotonic()-start)
    save(data,path)
    print("teardown",teardown,post,flush=True)
    require(ok and teardown and data.get("worker_complete"),"Guarded run incomplete")
    data["status"] = "COMPLETE"
    save(data,path)
    return data

def clear():
    gc.collect()
    torch.cuda.synchronize()
    torch.cuda.empty_cache()

def train(factory, arm, seed, batches, digest, device, glue, sampler):
    clear()
    torch.cuda.reset_peak_memory_stats(device)
    setup = time.monotonic()
    net, opt = training_pair(factory, seed, device, glue)
    graph = TrainingGraphs(net, opt, batches, device)
    torch.cuda.synchronize()
    start = time.monotonic()
    logs = []
    for i in range(0, TRAIN_STEPS, 12):
        group = torch.stack([graph.step(j, batches[j]) for j in range(i, i+12)])
        require(bool(group.isfinite().all()), f"nonfinite training loss/norm {arm}/{seed}/{i}")
        logs.append(group.cpu())
        require(sampler.peak_mib <= 2560 and torch.cuda.max_memory_reserved() <= VRAM, "VRAM limit")
    torch.cuda.synchronize()
    end = time.monotonic()
    log = torch.cat(logs)
    tokens = len(log)*BATCH*256
    losses = {t:log[i::3,0].tolist() for i,t in enumerate(TASKS)}
    weights = {k:v.detach().cpu() for k,v in net.state_dict().items()}
    require(all(x.isfinite().all() for x in weights.values()), "nonfinite learned tensor")
    row = dict(arm=arm,seed=seed,steps={t:len(v) for t,v in losses.items()},updates=len(log),
               tokens=tokens,training_sha256=digest,losses=losses,gradient_norms=log[:,1].tolist(),
               graph_setup_s=start-setup,train_seconds=end-start,tokens_per_s=tokens/(end-start),
               peak_allocated_bytes=torch.cuda.max_memory_allocated(),
               peak_reserved_bytes=torch.cuda.max_memory_reserved(),
               train_nonfinite=0,eval={},**energy(sampler.points,start,end,tokens))
    return weights, row

def probe_ids(task, seed, stream, device, fit):
    length = 32 if task=="T3" else 256
    batch = batch_for(task,seed,20001 if fit else 20002,stream,16 if fit else 256,length,depths=(5,8))
    return to_device(batch,device)[0]

@torch.inference_mode()
def pooled_kick(net, ids, cfg):
    # Equal-size groups. Pool squared distance ratios before taking the log.
    gains = []
    for x in ids.split(16384//ids.shape[1]):
        rate = recovery(net, x, cfg)
        require(rate is not None and math.isfinite(rate), "invalid kick")
        gains.append(math.exp(8*rate))
    gain = math.sqrt(sum(gains)/len(gains))
    return math.log(gain)/4, gain

@torch.inference_mode()
def evaluate(net, row, held, device):
    settings = {t:dict(alpha_scale=1.,dt=.5) if row["arm"]=="L4" else {} for t in TASKS}
    row["raw_eval_settings"] = settings
    arm, seed = row["arm"], row["seed"]
    if arm != "L3":
        row["exit"] = model.exit_stats(net)
    row["lambda_L"], row["kick_recovery_pct"], row["tangent_energy"] = {}, {}, {}
    for task in TASKS:
        ids = probe_ids(task, seed, held, device, False)
        row["lambda_L"][task], gain = pooled_kick(net,ids,settings[task])
        row["kick_recovery_pct"][task] = 100*(1-gain)
        if arm in ("L1","L4"):
            log = []
            for block in net.blocks:
                block.tangent_log = log
            for x in ids.split(32768//ids.shape[1]):
                state = anchor = net.embed(x)
                for _ in range(4):
                    state = net.refine(state,anchor,**settings[task])
            for block in net.blocks:
                block.tangent_log = None
            mer,az,n = torch.stack(log).sum(0).tolist()
            row["tangent_energy"][task] = dict(n=int(n),meridian=mer/n,azimuthal=az/n,
                                                sum_meridian=mer,sum_azimuthal=az)
    cases = list(eval_cases(seed,held,False))
    for mode in MODES:
        if (arm=="L3" and mode in ("feedback","q115_truncate") or
                arm!="L1" and mode=="row_pow2"):
            continue
        p = Precision(mode)
        out = row["eval"][mode] = {}
        for task,case,batch,depths in cases:
            # The primary T2 precision comparison is single-needle. Include
            # multi-key precision on L1 for the legacy G3 threshold as well.
            if task=="T2" and mode!="fp32" and case!="recall_1":
                if arm!="L1" or case not in ("recall_4","recall_8"):
                    continue
            out.setdefault(task,{})[case] = eval_one(net,task,batch,depths,p,device,False,settings[task])
        out["audit"] = p.audit.report()
        out["workspace_nonfinite"] = 0
        require(torch.cuda.max_memory_reserved()<=VRAM, "evaluation VRAM limit")
