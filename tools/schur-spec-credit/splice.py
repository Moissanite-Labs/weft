"""Residual rank constraints, empirical skip costs and greedy draft traces."""

import math
from statistics import median
from time import perf_counter

import torch
from scipy.stats import rankdata, spearmanr
from transformers.models.qwen2.modeling_qwen2 import apply_rotary_pos_emb

POSITIONS = slice(6, 63, 8)
RANK = 32
LAYERS = 24


def forward(model, ids, plan, states=None):
    """A plan maps the first omitted layer to (length, optional low rank factors)."""
    net = model.model
    h = net.embed_tokens(ids)
    pos = torch.arange(ids.shape[1], device=ids.device)[None]
    rope = net.rotary_emb(h, pos)
    i = 0
    while i < LAYERS:
        if states is not None:
            states.append(h)
        if i in plan:
            n, factors = plan[i]
            if factors is not None:
                a, b = factors
                h = h + (h.float() @ a @ b).to(h.dtype)
            i += n
        else:
            h = net.layers[i](
                h,
                position_embeddings=rope,
                position_ids=pos,
                attention_mask=None,
                use_cache=False,
            )
            i += 1
    if states is not None:
        states.append(h)
    return net.norm(h)


def attention_fraction(model, layer, x):
    # Compute the causal attention map on the actual layer inputs.
    attention = layer.self_attn
    x = layer.input_layernorm(x)
    pos = torch.arange(x.size(1), device=x.device)[None]
    q, k = [
        proj(x).view(*x.shape[:2], -1, 64).transpose(1, 2)
        for proj in (attention.q_proj, attention.k_proj)
    ]
    q, k = apply_rotary_pos_emb(q, k, *model.model.rotary_emb(x, pos))
    k = k.repeat_interleave(attention.num_key_value_groups, dim=1)
    score = (q.float() @ k.float().transpose(-1, -2)) * attention.scaling
    eye = torch.eye(x.size(1), device=x.device)
    p = score.masked_fill(
        torch.ones_like(eye, dtype=torch.bool).triu(1), -torch.inf
    ).softmax(-1)
    skew = (p - p.mT).square().sum((-1, -2))
    sym = (p + p.mT - 2 * eye).square().sum((-1, -2))
    return float((skew / (skew + sym)).mean())


def fisher(model, h):
    """Average H^T (diag(p) - p p^T) H across calibration positions."""
    head = model.lm_head.weight.float()
    mass = torch.zeros(head.size(0), device=head.device)
    means = torch.zeros((head.size(1),) * 2, device=head.device)
    for chunk in h[:, POSITIONS].flatten(0, 1).split(64):
        p = model.lm_head(chunk).float().softmax(-1)
        mu = p @ head
        mass += p.sum(0)
        means += mu.T @ mu
    m = (head.T @ (mass[:, None] * head) - means) / mass.sum()
    return (m + m.T).double().cpu() / 2


def inverse_root(g):
    values, vecs = torch.linalg.eigh(g)
    keep = values > values[-1] * 1e-12
    return vecs[:, keep] * values[keep].rsqrt()


def top(g):
    return torch.linalg.eigh(g)[1][:, -RANK:]


def fit(x, y, m, baselines=False, m_device="cuda"):
    # Row vector convention. Z = X L has unit second moment on its support.
    h = x.T @ y / len(x)
    whitening = inverse_root(x.T @ x / len(x))
    c = whitening.T @ h
    factors = {}

    def add(name, a, b):
        factors[name] = (
            a.to(device=m_device, dtype=torch.float32),
            b.to(device=m_device, dtype=torch.float32),
        )

    v = top(c @ m @ c.T)
    add("metric", whitening @ v, v.T @ c)
    if baselines:
        v = top(c @ c.T)
        add("isotropic", whitening @ v, v.T @ c)
        for name, v in (
            ("random", torch.randn(x.size(1), RANK, dtype=x.dtype)),
            ("unwhitened", top(h @ h.T)),
        ):
            z = x @ v
            add(name, v, torch.linalg.solve(z.T @ z, z.T @ y))
    return whitening @ c, factors


def scores(model, ids, plans):
    totals = {key: [] for key in plans}
    for part in ids.split(8):

        def logp(plan, part=part):
            h = forward(model, part, plan)[:, POSITIONS]
            return model.lm_head(h).float().log_softmax(-1)

        ref = logp({})
        p, choices = ref.exp(), ref.argmax(-1)
        for key, plan in plans.items():
            q = logp(plan)
            kl = (p * (ref - q)).sum(-1)
            hit = q.argmax(-1) == choices
            nll = -q.gather(-1, part[:, 7::8, None]).squeeze(-1)
            totals[key].append(torch.stack([kl, hit, nll], -1).cpu())

    def metrics(data):
        kl, agreement, nll = data.double().mean((0, 1)).tolist()
        return dict(kl=kl, agreement=agreement, nll=nll, ppl=math.exp(nll))

    result = {}
    for name, chunks in totals.items():
        data = torch.cat(chunks)
        result[name] = metrics(data)
        if len(ids) == 128:
            for domain, group in zip(
                ("gsm8k", "cpython", "lean"), data.split([64, 32, 32])
            ):
                result[name][domain] = metrics(group)
    return result


def schedule(costs, coupled):
    # Charge the pair cost in place of the two individual costs.
    paths = {(0, 0): (0.0, ())}
    for i in range(LAYERS):
        new = {}
        for (used, run), (loss, path) in paths.items():

            def relax(key, candidate, new=new):
                if key not in new or new[key] > candidate:
                    new[key] = candidate

            relax((used, 0), (loss, path))
            if used < 6 and run < 2:
                extra = costs[i, 1]
                if coupled and run == 1:
                    extra = costs[i - 1, 2] - costs[i - 1, 1]
                relax((used + 1, run + 1), (loss + extra, path + (i,)))
        paths = new
    return min(value for (used, _), value in paths.items() if used == 6)[1]


def profile(model, ids, draft):
    """Synchronized wall times for full prefix, no KV cache, microseconds."""

    def timed(fn):
        torch.cuda.synchronize()
        start = perf_counter()
        fn()
        torch.cuda.synchronize()
        return (perf_counter() - start) * 1e6

    def predict(x, plan, n):
        return model.lm_head(forward(model, x, plan)[:, -n:]).argmax(-1)

    def propose(width):
        x = ids
        for _ in range(width):
            x = torch.cat([x, predict(x, draft, 1)], 1)

    verify, drafting = [], []
    for k in range(7):
        x = torch.cat([ids, ids[:, :k]], 1)

        def check(x=x, k=k):
            predict(x, {}, k + 1)

        for _ in range(4):
            check()
            propose(k)
        v, d = [], []
        for _ in range(200):
            v.append(timed(check))
            d.append(timed(lambda k=k: propose(k)) if k else 0.0)
        verify.append(median(v))
        drafting.append(median(d))
        print("width", k, verify[-1], drafting[-1])
    return dict(verify_us=verify, draft_us=drafting, repeats=200)


def acceptance(model, ids, draft):
    traces = []
    for x in ids.split(8):
        hits = []
        for _ in range(64):

            def greedy(plan, x=x):
                return model.lm_head(forward(model, x, plan)[:, -1]).argmax(-1)

            target = greedy({})
            hits.append(target == greedy(draft))
            x = torch.cat([x, target[:, None]], 1)
        traces.extend(
            "".join(map(str, row)) for row in torch.stack(hits, 1).int().tolist()
        )
    return traces


def evaluate(model, cal, test):
    train = cal[torch.arange(len(cal), device=cal.device) % 4 != 3]
    tune = cal[3::4]
    states = []
    h = forward(model, train, {}, states)
    if not torch.equal(h, model.model(train, use_cache=False).last_hidden_state):
        raise ValueError("manual forward differs from reference")
    m = fisher(model, h)
    print("Fisher trace", float(m.trace()))
    attn = [
        attention_fraction(model, layer, x)
        for layer, x in zip(model.model.layers, states)
    ]
    states = [x.flatten(0, 1).cpu().double() for x in states]
    torch.cuda.empty_cache()
    blocks = {}
    for length in (4, 6):
        start = (LAYERS - length) // 2
        x = states[start]
        _, maps = fit(x, states[start + length] - x, m, True)
        plans = {key: {start: (length, f)} for key, f in maps.items()}
        plans.update(naive={start: (length, None)}, full={})
        res = scores(model, test, plans)
        kl = {key: value["kl"] for key, value in res.items()}
        print(length, kl)
        blocks[str(length)] = dict(
            start=start,
            scores=res,
            ratio=kl["naive"] / kl["metric"],
            passed=2 * kl["metric"] <= kl["naive"]
            and kl["metric"] < min(kl["random"], kl["unwhitened"]),
        )

    layers, bridges = [], {}
    for i, x in enumerate(states[:-1]):
        w, maps = fit(x, states[i + 1] - x, m)
        bridges[i, 1] = maps["metric"]
        resid = states[i + 1] - x - x @ w
        floor = resid.square().sum() / len(x)
        skew = (w - w.T).square().sum()
        sym = (w + w.T).square().sum()
        row = dict(
            index=i,
            floor=float(floor),
            r2=float(1 - floor * len(x) / states[i + 1].square().sum()),
            skew_fraction=float(skew / (skew + sym)),
            attention_fraction=attn[i],
        )
        if i + 2 <= LAYERS:
            y = states[i + 2] - x
            w2, maps = fit(x, y, m)
            bridges[i, 2] = maps["metric"]
            e = y - x @ w2
            basis = inverse_root(resid.T @ resid / len(x))
            cross = basis.T @ (resid.T @ e / len(x))
            row.update(
                chain_penalty=float(cross.square().sum()),
                pair_floor=float(e.square().sum() / len(x)),
            )
        layers.append(row)
    print("fitted", len(bridges))
    validation = scores(
        model, tune, {(i, n): {i: (n, f)} for (i, n), f in bridges.items()}
    )
    costs = {key: r["kl"] for key, r in validation.items()}
    single = scores(model, test, {i: {i: (1, None)} for i in range(LAYERS)})
    for i, row in enumerate(layers):
        row.update(skip_kl=single[i]["kl"], single_cost=costs[i, 1])
        if (i, 2) in costs:
            row.update(pair_cost=costs[i, 2])

    def values(key):
        return [r[key] for r in layers]

    features = {k: values(k) for k in ("floor", "skew_fraction", "attention_fraction")}
    features["joint"] = rankdata(features["floor"]) + rankdata(
        features["skew_fraction"]
    )
    rho = {
        k: float(spearmanr(v, values("skip_kl")).statistic) for k, v in features.items()
    }
    print("rho", rho)
    paths = dict(
        coupled=schedule(costs, True),
        additive=schedule(costs, False),
        uniform=tuple(range(2, 24, 4)),
        early=tuple(range(6)),
        high_curl=tuple(
            sorted(range(24), key=values("skew_fraction").__getitem__)[-6:]
        ),
    )

    def plan(path):
        result = {}
        for i in sorted(path):
            if i - 1 in result:
                result[i - 1] = 2, bridges[i - 1, 2]
            else:
                result[i] = 1, bridges[i, 1]
        return result

    plans = {
        k: plan(path)
        for k, path in paths.items()
        if k in ("coupled", "additive", "uniform")
    }
    for key, path in paths.items():
        plans[key + "_naive"] = {i: (1, None) for i in path}
    measured = scores(model, test, plans)
    print(paths, {k: v["kl"] for k, v in measured.items()})
    win = all(
        measured["coupled"]["kl"] < measured[k]["kl"]
        and measured["coupled"]["agreement"] > measured[k]["agreement"]
        for k in ("uniform", "uniform_naive", "additive")
    )
    traces = acceptance(model, test, plans["coupled"])
    timing = profile(model, train[:1], plans["coupled"])
    return dict(
        tokens=len(test) * 64,
        train_tokens=len(train) * 64,
        fisher_trace=float(m.trace()),
        blocks=blocks,
        layers=layers,
        paths=paths,
        schedules=measured,
        rho=rho,
        K1=all(b["passed"] for b in blocks.values()),
        K2=rho["joint"] > 0.45 and win,
        schedule_win=win,
        acceptance=traces,
        timing=timing,
    )
