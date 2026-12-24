"""Layer-2 discrete super-symbol targets and causal boundary inversion.

Six arms at exactly matched parameters and dense training FLOPs, five paired
seeds, two corpora (a synthetic grammar and CPython source). Factored arms change
the output alphabet to Level-2 super-symbols with a deterministic point-mass
local decoder. Preregistered kill gates; see PREREG.md and RESULTS.json.
"""
import hashlib
import math
from pathlib import Path
import sys
import time

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.flop_counter import FlopCounterMode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guarded_runtime import check, execute, stats

T, D, V, HEADS, BOS = 96, 64, 256, 4, 255
SEEDS = (17, 29, 43, 71, 101)
STEPS = 320
ARMS = ('L1_baseline', 'L2_mi_pool', 'L2_entropy_spike', 'L2_entropy_spike_null',
        'L2_factored_supersymbol', 'L2_supersymbol_misaligned_null')
COMPRESSED = ARMS[1:4]
FACTORED = ARMS[4:6]
CORPORA = ('grammar', 'cpython')
SOURCE = Path('/usr/lib/python3.14')
PRIOR_REPRO = {'L1_baseline': {'grammar': 0.98829751, 'cpython': 2.73252572},
           'L2_mi_pool': {'grammar': 0.99148656, 'cpython': 2.68666518}}


def flops(batch, upper):
    lengths = [T, upper, upper, T]
    # Bias-free QKV+output and 2x FF, full QK and AV, final logits. Both adjoints.
    return 6*batch*(sum(8*D*D*n + 2*n*n*D for n in lengths) + T*D*V)


def grammar(n, seed):
    """Stationary cyclic 16-state chain, deterministic Y, independent nuisance Z."""
    rng = np.random.default_rng(seed)
    inc = np.array([0,0,0,0,1,1,2,3])[rng.integers(8,size=n+1)]
    x = (rng.integers(16)+inc.cumsum()) % 16
    y = 16+(5*x[:-1]+7)%16
    z = 32+rng.integers(16,size=n)
    a = np.stack([y,z,x[1:]],1).reshape(-1)
    return np.stack([a,64+a],1).astype(np.uint8).tobytes()


def corpus(name):
    if name == 'grammar':
        return grammar(480000, 2026), grammar(32768, 2027), dict(
            entropy_rate_bpb='23/24', chain_bits='7/4', nuisance_bits=4, seeds=[2026,2027])
    # ASCII projection retains one byte per source byte. No test file used for fitting.
    def read(folder):
        files = sorted(folder.glob('*.py'))
        check(len(files)>10, 'missing CPython source')
        raw = b'\n'.join(p.read_bytes() for p in files)
        return raw.translate(bytes(min(127,x) for x in range(256))), [
            str(p.relative_to(SOURCE)) for p in files], sum(x>=128 for x in raw)
    train, a, n = read(SOURCE)
    test, b, m = read(SOURCE/'email')
    check(set(a).isdisjoint(b), 'file leakage')
    return train, test, dict(train_files=a, test_files=b, ascii_replacements=[n,m])


def merge(raw, pairs):
    # A single simultaneous BPE round. Greedy leftmost match, deterministic inverse.
    buf = bytearray()
    i = 0
    while i < len(raw):
        code = pairs.get(raw[i:i+2])
        if code is None:
            buf.append(raw[i])
            i += 1
        else:
            buf.append(code)
            i += 2
    return bytes(buf)


def surprise_matrix(freq):
    # Add-1 conditional surprise on the train L1 stream. Zero-count contexts
    # (BOS) back off to the add-1 unigram. Train-only, causal, deterministic.
    row, col, total = freq.sum(1), freq.sum(0), freq.sum()
    cond = (freq+1)/(row[:,None]+V)
    cond[row==0] = (col+1)/(total+V)
    return -np.log2(cond)


def level2_codes(ids, parity):
    # 31 super-symbol codes: Layer-1 bigrams and trigrams ranked by MDL gain
    # count*(length-1), ties by pattern tuple. parity None uses all offsets,
    # parity 1 uses odd offsets only (the misaligned null's evidence).
    cand = []
    for width in (2, 3):
        if width == 2:
            keys = ids[:-1]*256+ids[1:]
        else:
            keys = ids[:-2]*65536+ids[1:-1]*256+ids[2:]
        if parity is not None:
            keys = keys[np.arange(len(keys)) % 2 == parity]
        cnt = np.bincount(keys, minlength=256**width)
        for k in np.flatnonzero(cnt):
            k = int(k)
            pat = tuple((k//256**(width-1-j)) % 256 for j in range(width))
            cand.append((int(cnt[k])*(width-1), pat))
    cand.sort(key=lambda cp: (-cp[0], cp[1]))
    codes = {pat: 224+i for i, (_, pat) in enumerate(cand[:31])}
    # Passthrough plumbing (shared by both factored arms): top-96 merge codes.
    tokcount = np.bincount(ids, minlength=V)
    ranked = sorted((t for t in range(128, V) if tokcount[t] > 0),
                    key=lambda t: (-int(tokcount[t]), t))[:96]
    pt = {t: 128+j for j, t in enumerate(ranked)}
    return codes, pt


def encode_l2(ids, codes, pt, l1_decode):
    # Leftmost greedy longest match (trigram before bigram). Unmatched byte
    # singles and passthrough merge codes emit one symbol; any other unmatched
    # merge code falls back to its two constituent byte singles.
    out, segs = [], []
    i, n = 0, len(ids)
    while i < n:
        t = int(ids[i])
        c = codes.get((t, int(ids[i+1]), int(ids[i+2]))) if i+2 < n else None
        if c is not None:
            out.append(c)
            segs.append((i, i+3, (c,)))
            i += 3
            continue
        c = codes.get((t, int(ids[i+1]))) if i+1 < n else None
        if c is not None:
            out.append(c)
            segs.append((i, i+2, (c,)))
            i += 2
            continue
        if t < 128:
            out.append(t)
            segs.append((i, i+1, (t,)))
        elif t in pt:
            out.append(pt[t])
            segs.append((i, i+1, (pt[t],)))
        else:
            piece = tuple(l1_decode[t])
            out.extend(piece)
            segs.append((i, i+1, piece))
        i += 1
    return np.array(out, dtype=np.int32), segs


def decode_l2(z, codes, pt, l1_decode):
    inv_codes = {c: pat for pat, c in codes.items()}
    inv_pt = {v: t for t, v in pt.items()}
    buf = bytearray()
    for v in z:
        v = int(v)
        if v < 128:
            buf.append(v)
        elif v in inv_pt:
            buf.extend(l1_decode[inv_pt[v]])
        else:
            for t in inv_codes[v]:
                buf.extend(l1_decode[t])
    return bytes(buf)


def online_audit(ids, codes, pt, l1_decode, cuts):
    # A segment's emission is decided by tokens up to start+2 (trigram look-ahead).
    # Segments whose decision window closes strictly before the cut must never
    # change when the stream is extended. No future boundary leakage.
    full, fsegs = encode_l2(ids, codes, pt, l1_decode)
    fmap = {s: (e, c) for s, e, c in fsegs}
    for k in cuts:
        _, psegs = encode_l2(ids[:k], codes, pt, l1_decode)
        check(sum(e-s for s, e, _ in psegs) == k, 'prefix tiling')
        for s, e, c in psegs:
            if s+2 < k:
                check(fmap.get(s) == (e, c), 'boundary moved under suffix extension')
    return len(cuts)


def gpu(buf):
    return torch.tensor(np.frombuffer(buf, np.uint8).copy(), device='cuda', dtype=torch.long)


def gpu_ids(arr):
    return torch.tensor(arr.copy(), device='cuda', dtype=torch.long)


def data(name):
    train, test, meta = corpus(name)
    raw = np.frombuffer(train, np.uint8).astype(np.int32)
    counts = np.bincount(raw[:-1]*256+raw[1:], minlength=65536)
    if name == 'grammar':
        order = [i*256+i+64 for i in range(48)]
        check(sum(counts[order])*2 == len(train), 'digraph coverage')
    else:
        order = np.argsort(-counts, kind='stable')[:127]
    pairs = {int(k).to_bytes(2,'big'): 128+i for i,k in enumerate(order)}
    a, b = merge(train, pairs), merge(test, pairs)
    l1_decode = {i: bytes([i]) for i in range(128)} | {v: k for k,v in pairs.items()}
    for orig, packed in ((train,a),(test,b)):
        pos = 0
        for i in range(0, len(packed), 65536):
            chunk = b''.join(l1_decode[v] for v in packed[i:i+65536])
            check(orig[pos:pos+len(chunk)] == chunk, 'lossy tokenizer')
            pos += len(chunk)
        check(pos == len(orig), 'length')
    ids = np.frombuffer(a, np.uint8).astype(np.int32)
    test_ids = np.frombuffer(b, np.uint8).astype(np.int32)
    freq = np.bincount(ids[:-1]*V+ids[1:], minlength=V*V).reshape(V,V)
    li, ri = freq.sum(1)[:,None], freq.sum(0)[None,:]
    pmi = np.where(freq>0, np.log2(np.maximum(1,freq)*freq.sum()/np.maximum(1,li*ri)), 0.)
    meta.update(train_sha256=hashlib.sha256(train).hexdigest(), test_sha256=hashlib.sha256(test).hexdigest(),
                train_bytes=len(train), test_bytes=len(test), train_tokens=len(a), test_tokens=len(b),
                dictionary=[k.hex() for k in pairs], pmi_cutoff_bits=2.,
                surprise_smoothing='add-1 over 256, add-1 unigram backoff for zero-count contexts')
    bundle = {'meta': meta, 'pmi': torch.tensor(pmi, device='cuda'),
              'surprise': torch.tensor(surprise_matrix(freq), device='cuda'),
              'l1': (gpu(a), gpu(b))}
    dictionaries = {}
    for tag, parity in (('aligned', None), ('null', 1)):
        codes, pt = level2_codes(ids, parity)
        dictionaries[tag] = codes
        ztr, _ = encode_l2(ids, codes, pt, l1_decode)
        zte, _ = encode_l2(test_ids, codes, pt, l1_decode)
        check(decode_l2(ztr, codes, pt, l1_decode) == train, 'L2 roundtrip train')
        check(decode_l2(zte, codes, pt, l1_decode) == test, 'L2 roundtrip test')
        for z in (ztr, zte):
            re = np.frombuffer(merge(decode_l2(z, codes, pt, l1_decode), pairs), np.uint8).astype(np.int32)
            zr, _ = encode_l2(re, codes, pt, l1_decode)
            check(np.array_equal(zr, z), 'L2 idempotence')
        cuts = [k for k in list(range(1,97))+[128,255,256,511,1024,2048,4096] if k <= len(test_ids)]
        ncuts = online_audit(test_ids, codes, pt, l1_decode, cuts)
        lens = np.zeros(V, dtype=np.int64)
        lens[:128] = 1
        for t, v in pt.items():
            lens[v] = len(l1_decode[t])
        for pat, c in codes.items():
            lens[c] = sum(len(l1_decode[t]) for t in pat)
        meta['level2_'+tag] = dict(
            codes=[list(pat)+[c] for pat, c in sorted(codes.items(), key=lambda kv: kv[1])],
            passthrough=[[t, v] for t, v in sorted(pt.items(), key=lambda kv: kv[1])],
            train_z_tokens=len(ztr), test_z_tokens=len(zte),
            train_compression=len(ztr)/len(ids), test_compression=len(zte)/len(test_ids),
            train_bytes_per_z=len(train)/len(ztr), test_bytes_per_z=len(test)/len(zte),
            mean_merge_pmi_bits=float(np.mean([pmi[pat[0], pat[1]] for pat in codes])),
            mean_code_l1_length=float(np.mean([len(pat) for pat in codes])),
            audit=dict(roundtrip_train=True, roundtrip_test=True, idempotent_train=True,
                       idempotent_test=True, online_cuts=ncuts, online_ok=True))
        key = 'z' if tag == 'aligned' else 'zn'
        bundle[key] = (gpu_ids(ztr), gpu_ids(zte))
        bundle['len_'+key] = torch.tensor(lens, device='cuda')
    meta['level2_dictionary_overlap'] = len(set(dictionaries['aligned']) & set(dictionaries['null']))
    return bundle


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm = nn.LayerNorm(D)
        self.qkv = nn.Linear(D,3*D,bias=False)
        self.proj = nn.Linear(D,D,bias=False)
        self.ff = nn.Sequential(nn.LayerNorm(D), nn.Linear(D,2*D,bias=False),
                                nn.GELU(), nn.Linear(2*D,D,bias=False))

    def forward(self,x,mask):
        b,t,d = x.shape
        q,k,v = self.qkv(self.norm(x)).view(b,t,3,HEADS,d//HEADS).permute(2,0,3,1,4)
        score = (q @ k.transpose(-2,-1)) * (d//HEADS)**-.5
        weights = score.masked_fill(mask[:t,:t], -torch.inf).softmax(-1)
        x = x + self.proj((weights @ v).transpose(1,2).reshape(b,t,d))
        return x + self.ff(x)


class Model(nn.Module):
    def __init__(self, arm, pmi, surprise):
        super().__init__()
        self.arm, self.pmi, self.surprise = arm, pmi, surprise
        self.emb = nn.Embedding(V,D)
        self.pos = nn.Parameter(torch.randn(T,D)*.2)
        self.blocks = nn.ModuleList(Block() for _ in range(4))
        self.head = nn.Sequential(nn.LayerNorm(D),nn.Linear(D,V,bias=False))
        self.register_buffer('mask',torch.ones(T,T,dtype=torch.bool).triu(1))
        self.register_buffer('read',torch.arange(T)//3*2+torch.arange(T)%3)

    def forward(self,x,probe=None):
        h = self.blocks[0](self.emb(x)+self.pos,self.mask)
        compressed = self.arm in COMPRESSED
        if compressed:
            a,b,c = h.view(len(x),-1,3,D).unbind(2)
            ai, bi = x[:,::3], x[:,1::3]
            sa = sb = None
            if self.arm == ARMS[1]:
                left = self.pmi[ai,bi] >= 2
            else:
                # Cut after the more surprising of the triple's first two tokens.
                prev = F.pad(x[:,2::3][:,:-1],(1,0),value=BOS)
                sa = self.surprise[prev,ai]
                sa = torch.where(ai==BOS, torch.zeros_like(sa), sa)
                sb = self.surprise[ai,bi]
                left = sb > sa
                if self.arm == ARMS[3]:
                    left = ~left
            first = torch.where(left[...,None], (a+b)*.5, a)
            second = torch.where(left[...,None], c, (b+c)*.5)
            pooled = torch.stack([first,second],2).flatten(1,2)
            z = F.layer_norm(pooled,(D,))
            # Fixed scalar product VQ, nearest cells, identity straight-through Jacobian.
            with torch.no_grad():
                q = torch.where(z>=0,.8,-.8)
            u = q + (z-z.detach())
            if probe is not None:
                probe.update(left=left,z=z,q=q,pooled=pooled,sa=sa,sb=sb)
        else:
            u = h
        for block in self.blocks[1:3]:
            u = block(u,self.mask)
        if compressed:
            u = h + F.pad(u,(0,0,1,0)).index_select(1,self.read)
        return self.head(self.blocks[3](u,self.mask))


def context(y):
    return F.pad(y[:,:-1],(1,0),value=BOS)


def batches(data, batch, seed):
    blocks = data[:len(data)//T*T].view(-1,T)
    gen = torch.Generator(device='cuda').manual_seed(seed+500)
    ids = torch.randint(len(blocks),(STEPS,batch),generator=gen,device='cuda')
    return blocks[ids]


def verify(model, y, expected):
    x = context(y)
    # Observe dense aten operations through backward, separate from training.
    with FlopCounterMode(display=False) as counter:
        model(x).sum().backward()
    observed = counter.get_total_flops()
    check(observed==expected, f'FLOPs {observed} vs {expected}')
    model.zero_grad(set_to_none=True)
    with torch.no_grad():
        # Perturb every possible suffix independently, demand exact prefix equality.
        base = x[:1].expand(T,-1).contiguous()
        suffix = torch.arange(T,device='cuda')[None,:] > torch.arange(T,device='cuda')[:,None]
        alt = torch.where(suffix,(base+37)%255,base)
        err = (model(base)-model(alt)).abs().masked_fill(suffix[...,None],0).max().item()
        check(err==0, 'future leakage')
    return dict(profiler_flops_step=observed, max_causal_prefix_error=err)


@torch.no_grad()
def evaluate(model, test, size):
    # Include the final partial block and score every symbol exactly once.
    seq = F.pad(test,(0,-len(test)%T),value=-100).view(-1,T)
    losses = []
    norm_err, scored = 0.0, 0
    for y in seq.split(128):
        logits = model(context(y.clamp_min(0)))
        flat_y = y.flatten()
        losses.append(F.cross_entropy(logits.flatten(0,1), flat_y, reduction='none').double().sum())
        p = logits.double().softmax(-1)
        norm_err = max(norm_err, (p.sum(-1)-1).abs().max().item())
        scored += int((flat_y != -100).sum())
    nats = torch.stack(losses).sum().item()
    check(scored==len(test), 'scored count mismatch')
    return dict(bpb=nats/math.log(2)/size, test_nats=nats, scored_tokens=len(test),
                scored_bytes=size, softmax_sum_max_err=norm_err)


def diagnose(model, test):
    # Gradients of the first attention via the quantized branch only. Ten disjoint
    # held-out minibatches estimate ||mean g||^2 / mean ||g - mean g||^2.
    grads, codes, errors, joins, scores, sas, sbs, agree = [],[],[],[],[],[],[],[]
    for y in test[:10*32*T].view(10,32,T):
        x = context(y)
        probe = {}
        loss = F.cross_entropy(model(x,probe).flatten(0,1),y.flatten())
        z,q,left = probe['z'],probe['q'],probe['left']
        dz, = torch.autograd.grad(loss,z, retain_graph=True)
        grad, = torch.autograd.grad(z, model.blocks[0].qkv.weight, dz)
        grads.append(grad.flatten())
        codes.append(q.detach().cpu().numpy())
        errors.append((z.detach()-q).square().mean())
        joins.append(left.float().mean())
        scores.append(torch.where(left,model.pmi[x[:,::3],x[:,1::3]],
                                  model.pmi[x[:,1::3],x[:,2::3]]).mean())
        if probe['sa'] is not None:
            sas.append(probe['sa'].mean())
            sbs.append(probe['sb'].mean())
            agree.append((left==(model.pmi[x[:,::3],x[:,1::3]]>=2)).float().mean())
    g = torch.stack(grads).double()
    signal = g.mean(0).square().sum().item()
    noise = (g-g.mean(0)).square().sum(1).mean().item()
    codes = np.concatenate(codes).reshape(-1,D)
    digits = np.searchsorted(np.array([0]),codes)
    ids = digits.reshape(len(codes),-1,8) @ (2**np.arange(8))
    bins = np.stack([np.bincount(col,minlength=256) for col in ids.T])
    p = bins/len(codes)
    out = dict(mse=torch.stack(errors).mean().item(), product_8bit_usage=(bins>0).mean().item(),
               bits_per_8bit_slice=float(-(p*np.log2(np.maximum(p,1e-30))).sum(1).mean()),
               n_vectors=len(codes), left_fraction=torch.stack(joins).mean().item(),
               mean_join_pmi_bits=torch.stack(scores).mean().item(),
               grad_signal=signal, grad_noise=noise, grad_snr=signal/noise)
    if sas:
        out.update(mean_surprise_a_bits=torch.stack(sas).mean().item(),
                   mean_surprise_b_bits=torch.stack(sbs).mean().item(),
                   mi_rule_agreement=torch.stack(agree).mean().item())
    return out


def train(name, bundle, arm, seed, audit):
    meta = bundle['meta']
    lens = None
    if arm in FACTORED:
        key = 'z' if arm == ARMS[4] else 'zn'
        train_data, test = bundle[key]
        lens = bundle['len_'+key]
        batch, upper = 59, 96
    else:
        train_data, test = bundle['l1']
        batch, upper = (72, 64) if arm in COMPRESSED else (59, 96)
    torch.manual_seed(seed)
    model = Model(arm, bundle['pmi'], bundle['surprise']).cuda()
    ys = batches(train_data, batch, seed)
    per_step = flops(batch, upper)
    key = name + ':' + arm
    if key not in audit:
        audit[key] = verify(model, ys[0], per_step)
    opt = torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.01,fused=True)
    torch.cuda.synchronize()
    start = time.perf_counter()
    losses = []
    for i,y in enumerate(ys):
        factor = min(1,(i+1)/16)*(.55+.45*math.cos(math.pi*i/STEPS))
        opt.param_groups[0]['lr'] = .003*factor
        opt.zero_grad(set_to_none=True)
        loss = F.cross_entropy(model(context(y)).flatten(0,1), y.flatten())
        loss.backward()
        opt.step()
        losses.append(loss.detach())
    torch.cuda.synchronize()
    elapsed = time.perf_counter()-start
    result = evaluate(model, test, meta['test_bytes'])
    if arm in COMPRESSED:
        result['diagnostics'] = diagnose(model, test)
    if arm in FACTORED:
        check(result['softmax_sum_max_err'] < 1e-9, 'softmax normalization')
        # The local decoder is the deterministic dictionary: a point mass with
        # zero nats, so total nats equals upper nats with no double counting.
        result['local_nats'] = 0.0
        result['total_nats'] = result['test_nats']
        check(result['total_nats'] == result['test_nats'], 'factored identity')
    n = sum(p.numel() for p in model.parameters())
    check(n == 171136, 'param budget')
    train_curve = torch.stack(losses).reshape(8,-1).mean(1).tolist()
    check(math.isfinite(result['bpb']) and all(map(math.isfinite,train_curve)), 'nonfinite')
    if lens is not None:
        train_bytes = int(lens[ys].sum())
    else:
        train_bytes = int((ys>=128).sum())+ys.numel()
    print(name,seed,arm,round(result['bpb'],6),round(elapsed,2),flush=True)
    return dict(corpus=name, seed=seed, arm=arm, params=n, steps=STEPS, batch=batch, upper=upper,
                flops=per_step*STEPS, train_tokens=ys.numel(), train_bytes=train_bytes,
                wall_ms_per_step=1000*elapsed/STEPS, train_nats_curve=train_curve, **result)


def summarize(rows, name):
    groups = {a: sorted([r for r in rows if r['arm']==a], key=lambda r: r['seed']) for a in ARMS}
    for rs in groups.values():
        check(tuple(r['seed'] for r in rs)==SEEDS, 'seed mismatch')
    check(len({(r['params'],r['flops'],r['scored_bytes']) for r in rows})==1, 'budget mismatch')
    bpb = {a: stats([r['bpb'] for r in rs]) for a,rs in groups.items()}
    def paired(x, y):
        return stats([r['bpb']-s['bpb'] for r,s in zip(groups[x],groups[y])])
    g1_mi, g1_null = paired(ARMS[1],ARMS[2]), paired(ARMS[3],ARMS[2])
    g2_l1, g2_null = paired(ARMS[0],ARMS[4]), paired(ARMS[5],ARMS[4])
    gate1 = g1_mi['mean']>=.01 and g1_null['mean']>=.01
    gate2 = g2_l1['mean']>=.02 and g2_null['mean']>=.01
    diag = {a: {k: stats([r['diagnostics'][k] for r in groups[a]])
                for k in groups[a][0]['diagnostics']} for a in COMPRESSED}
    repro = {a: bpb[a]['mean']-PRIOR_REPRO[a][name] for a in PRIOR_REPRO}
    return dict(bpb=bpb, paired=dict(g1_mi_minus_entropy=g1_mi, g1_entropy_null_minus_entropy=g1_null,
                                     g2_l1_minus_factored=g2_l1, g2_factored_null_minus_factored=g2_null),
                gate1=gate1, gate2=gate2, diagnostics=diag, reproduction_delta_bpb=repro)


def experiment(row, save):
    check(flops(59,96)==flops(72,64), 'ledger')
    check(flops(59,96)==6681526272, 'ledger value')
    torch.backends.cuda.matmul.allow_tf32 = True
    row.update(seeds=SEEDS, arms=ARMS, corpora={}, checks={}, primary={},
               optimizer='fused AdamW .003 wd .01, 16-step warmup times cosine to 10%',
               precision='FP32 tensors, TF32 allowed', token_unit='input positions',
               ledger='6B [sum_blocks(8 D^2 L + 2 D L^2) + T D V], dense train GEMMs, exclusions per registration')
    for name in CORPORA:
        bundle = data(name)
        row['corpora'][name] = bundle['meta']
        save()
        for seed in SEEDS:
            for arm in ARMS:
                row['runs'].append(train(name, bundle, arm, seed, row['checks']))
                save()
        row['primary'][name] = summarize([r for r in row['runs'] if r['corpus']==name], name)
        save()
    g1 = any(v['gate1'] for v in row['primary'].values())
    g2 = any(v['gate2'] for v in row['primary'].values())
    row['gates'] = dict(gate1_entropy_spike=g1, gate2_factored_supersymbol=g2)
    row['verdict'] = 'PASS' if (g1 or g2) else 'FALSIFIED'


if __name__ == '__main__':
    execute('layer2_super_symbol', experiment)
