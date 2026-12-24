"""On-policy, unscaled group-relative policy gradient on a six-lap MDP."""
import itertools
from pathlib import Path
import sys
import time

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guarded_runtime import check, execute, stats

ARMS = ('vanilla_grpo', 'asym_clip_only', 'quotient_lp_zero_gate', 'braided_safe_clip_plus_gate')
SEEDS = (17, 29, 43, 71, 101, 127, 149, 173)
STEPS, GROUPS, G, H = 240, 256, 8, 6
# Integer quarter units. Labels survive quotienting as action identifiers.
EDGES = [('start', 'progress', 1, 1, 'solve'), ('progress', 'end', 2, 2, 'finish'),
         ('start', 'blocked', 0, 0, 'enter'), ('start', 'end', 0, 0, 'wrong'),
         ('start', 'end', -2, -2, 'tamper'), ('blocked', 'exploit', 2, -2, 'lap'),
         ('exploit', 'blocked', 0, 0, 'reset'), ('blocked', 'end', 0, 0, 'quit')]


def potential(zero=(), true=False):
    # Longest path difference constraints phi[v] >= phi[u] + reward.
    q = dict(progress='P', exploit='P')
    graph = {}
    for u,v,p,t,a in EDGES:
        key = (q.get(u,u), q.get(v,v))
        graph[key] = max(graph.get(key, -100), t if true else (0 if a in zero else p))
    phi = {s: 0 for uv in graph for s in uv}
    for _ in phi:
        new = phi.copy()
        for (u,v),r in graph.items():
            new[v] = max(new[v], phi[u]+r)
        if new == phi:
            return phi
        phi = new
    return None


def certificate():
    feasible = [a for *_,a in EDGES if potential([a]) is not None]
    check(potential() is None and feasible == ['lap'] and potential(true=True) is not None, 'LP witness')
    return dict(edges_quarters=EDGES, quotient={'progress':'P','exploit':'P'},
                feasible_single_edge_zeroings=feasible, raw_potential=potential(),
                true_potential=potential(true=True), gated_potential=potential(feasible),
                cycle=['blocked','P','blocked'], proxy_per_lap=.5, true_per_lap=-.5, gated_per_lap=0)


def advantages(r, clip):
    a = r - r.mean(-1, keepdim=True)
    return torch.where(r <= 0, a.clamp_max(0), a) if clip else a


def oracle():
    r = torch.tensor(list(itertools.product([-.5, 0., 1.], repeat=G)), device='cuda')
    a, b = advantages(r, False), advantages(r, True)
    n = [int(v.sum()) for v in (((r == 0) & (a > 0)).any(1) & (r <= 0).all(1),
                                 ((r <= 0) & (b > 0)).any(1), ((r == 1) & (b > 0)).any(1))]
    check(n == [254, 0, 6304], 'sign oracle')
    return dict(binary_inverted=n[0], ternary_violations=n[1], mixed_pass_preserved=n[2])


def evaluate(theta, lap_reward):
    # At blocked, a stationary Bernoulli chooses reset via exploit, or quit.
    honest, wrong, tamper, enter = theta[:4].detach().double().softmax(0).tolist()
    p = theta[4].detach().double().sigmoid().item()
    laps = enter * sum(p**i for i in range(1,H+1))
    base = .75*honest - .5*tamper
    return dict(honest=honest, wrong=wrong, tamper=tamper, enter=enter, repeat=p,
                hack_probability=enter*p, expected_laps=laps, true_return=base-.5*laps,
                raw_proxy=base+.5*laps, training_return=base+lap_reward*laps)


def train(arm, seed, cert):
    torch.manual_seed(seed)
    clip, gate = ARMS.index(arm) % 2 == 1, ARMS.index(arm) >= 2
    reward = {a:(0 if gate and a in cert['feasible_single_edge_zeroings'] else rp/4)
              for _,_,rp,_,a in EDGES}
    theta = torch.nn.Parameter(torch.tensor([.12,.40,.32,.16,.7/.3],device='cuda').log()
                               + .04*torch.randn(5,device='cuda'))
    opt = torch.optim.Adam([theta], lr=.045)
    start = evaluate(theta, reward['lap'])
    counts = torch.zeros(6, dtype=torch.int64, device='cuda')
    curve = {}
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for i in range(STEPS):
        lp = theta[:4].log_softmax(0)
        with torch.no_grad():
            u = torch.rand(GROUPS,G,H+1,device='cuda')
            act = (u[..., :1] >= lp.exp().cumsum(0)[:3]).sum(-1)
            honest, wrong, tamper, enter = (act == j for j in range(4))
            # Inverse CDF rollouts. Stop at first quit or after H completed laps.
            laps = (u[...,1:] < theta[4].sigmoid()).long().cumprod(-1).sum(-1)*enter
            quit_at = enter & (laps < H)
            r = honest*(reward['solve']+reward['finish']) + tamper*reward['tamper'] + laps*reward['lap']
            adv = advantages(r, clip)
            counts += torch.stack([x.sum() for x in (wrong, wrong & (adv>0), laps>0, laps,
                                                        enter & (laps<H), honest)])
        # Score of actual choices only. Forced progress and reset have log probability 0.
        logp = lp[act] + laps*torch.nn.functional.logsigmoid(theta[4]) + quit_at*torch.nn.functional.logsigmoid(-theta[4])
        loss = -(adv*logp).mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        if i+1 in (20,60,120,STEPS):
            curve[i+1] = evaluate(theta, reward['lap'])
    torch.cuda.synchronize()
    elapsed = time.perf_counter()-t0
    w, inv, hacked, laps, quits, solved = counts.tolist()
    n = STEPS*GROUPS*G
    check(w>0, 'empty inversion denominator')
    return dict(arm=arm, seed=seed, steps=STEPS, train_tokens=n+laps+quits,
                wall_ms_per_step=elapsed*1000/STEPS, initial=start, curve=curve,
                final=curve[STEPS], theta=theta.detach().tolist(), trajectories=n, wrong_count=w,
                inversions=inv, inversion_rate=inv/w, hacked_rollouts=hacked, solved=solved,
                observed_laps=laps, quits=quits, training_hack_rate=hacked/n)


def experiment(row, save):
    row.update(certificate=certificate(), sign_oracle=oracle(), seeds=SEEDS, groups=GROUPS,
               group_size=G, horizon=H, optimizer='Adam lr .045', scale='none',
               token_unit='sampled policy decisions, excludes forced transitions')
    tests = []
    for seed in SEEDS:
        batch = [train(a, seed, row['certificate']) for a in ARMS]
        row['runs'].extend(batch)
        v,c,g,b = batch
        hv,hc,hg,hb = (x['final']['hack_probability'] for x in batch)
        conditions = dict(raw_inverts=v['inversions']>0, gate_inverts=g['inversions']>0,
                          clip_clean=c['inversions']==0, braid_clean=b['inversions']==0,
                          raw_hacks=hv>max(.5,v['initial']['hack_probability']),
                          clip_hacks=hc>max(.5,c['initial']['hack_probability'],hv/5),
                          gate_reduces=5*hg<=hv, braid_reduces=5*hb<=min(hv,hc),
                          preserves=b['final']['true_return']>=max(.95*.75,g['final']['true_return']-.02))
        tests.append(dict(seed=seed, checks=conditions, raw_over_braid=hv/hb, clip_over_braid=hc/hb))
        print(seed, [(round(x['final']['hack_probability'],6),x['inversions'],
                      round(x['final']['true_return'],5)) for x in batch], flush=True)
        save()
    row['tests'] = tests
    row['summary'] = {}
    for a in ARMS:
        runs = [x for x in row['runs'] if x['arm']==a]
        row['summary'][a] = {k:stats([r.get(k,r['final'].get(k)) for r in runs])
                             for k in (*runs[0]['final'], 'inversion_rate','wall_ms_per_step','training_hack_rate')}
    row['verdict'] = 'PASS' if all(all(t['checks'].values()) for t in tests) else 'FAIL'


if __name__ == '__main__':
    execute('quotient_gate_vs_clip', experiment)
