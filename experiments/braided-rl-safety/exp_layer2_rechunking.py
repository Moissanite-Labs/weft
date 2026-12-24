"""Causal, fixed-budget dense Transformer benchmark with train-fitted PMI routing."""
import collections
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
ARMS = ('flat_byte', 'layer1_chunk', 'layer2_rechunk_ours', 'layer2_misaligned_null')
CORPORA = ('grammar','cpython')
SOURCE = Path('/usr/lib/python3.14')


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


def data(name):
    train, test, meta = corpus(name)
    raw = np.frombuffer(train,np.uint8).astype(np.int32)
    counts = np.bincount(raw[:-1]*256+raw[1:],minlength=65536)
    if name=='grammar':
        # Deterministic byte digraphs have maximal PMI and disjoint alphabets.
        order = [i*256+i+64 for i in range(48)]
        check(sum(counts[order])*2 == len(train), 'digraph coverage')
    else:
        order = np.argsort(-counts, kind='stable')[:127]
    pairs = {int(k).to_bytes(2,'big'): 128+i for i,k in enumerate(order)}
    a,b = merge(train,pairs), merge(test,pairs)
    decode = {i:bytes([i]) for i in range(128)} | {v:k for k,v in pairs.items()}
    for orig, packed in ((train,a),(test,b)):
        for i in range(0,len(packed),65536):
            if i==0:
                pos = 0
            chunk = b''.join(decode[v] for v in packed[i:i+65536])
            check(orig[pos:pos+len(chunk)] == chunk, 'lossy tokenizer')
            pos += len(chunk)
        check(pos==len(orig), 'length')
    ids = np.frombuffer(a,np.uint8).astype(np.int32)
    freq = np.bincount(ids[:-1]*V+ids[1:],minlength=V*V).reshape(V,V)
    # Unseen pairs fall back to zero information. No lookahead into the next triple.
    li,ri = freq.sum(1)[:,None],freq.sum(0)[None,:]
    pmi = np.where(freq>0,np.log2(np.maximum(1,freq)*freq.sum()/np.maximum(1,li*ri)),0.)
    meta.update(train_sha256=hashlib.sha256(train).hexdigest(), test_sha256=hashlib.sha256(test).hexdigest(),
                train_bytes=len(train), test_bytes=len(test), train_tokens=len(a),test_tokens=len(b),
                dictionary=[k.hex() for k in pairs], pmi_cutoff_bits=2.)
    def gpu(buf):
        return torch.tensor(np.frombuffer(buf,np.uint8).copy(),device='cuda',dtype=torch.long)
    return [(gpu(train),gpu(test)),(gpu(a),gpu(b))], torch.tensor(pmi,device='cuda'),meta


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
    def __init__(self, arm, pmi, levels):
        super().__init__()
        self.arm, self.pmi, self.levels = arm,pmi,levels
        self.emb = nn.Embedding(V,D)
        self.pos = nn.Parameter(torch.randn(T,D)*.2)
        self.blocks = nn.ModuleList(Block() for _ in range(4))
        self.head = nn.Sequential(nn.LayerNorm(D),nn.Linear(D,V,bias=False))
        self.register_buffer('mask',torch.ones(T,T,dtype=torch.bool).triu(1))
        self.register_buffer('read',torch.arange(T)//3*2+torch.arange(T)%3)

    def forward(self,x,probe=None):
        h = self.blocks[0](self.emb(x)+self.pos,self.mask)
        compressed = self.arm in ARMS[2:]
        if compressed:
            # Route hidden states using the PMI of their input symbol identities.
            # At t=3j+1 the two available states determine both spans. At 3j+2
            # the second span closes. Neither span can be read before it closes.
            a,b,c = h.view(len(x),-1,3,D).unbind(2)
            left = self.pmi[x[:,::3],x[:,1::3]] >= 2
            if self.arm==ARMS[3]:
                left = ~left
            first = torch.where(left[...,None], (a+b)*.5, a)
            second = torch.where(left[...,None], c, (b+c)*.5)
            pooled = torch.stack([first,second],2).flatten(1,2)
            z = F.layer_norm(pooled,(D,))
            # Fixed scalar product VQ, nearest cells, identity straight-through Jacobian.
            with torch.no_grad():
                q = torch.where(z>=0,.8,-.8) if self.levels==2 else (z-.5).round().clamp(-2,1)+.5
            u = q + (z-z.detach())
            if probe is not None:
                probe.update(left=left,z=z,q=q,pooled=pooled)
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
    for y in seq.split(128):
        logits = model(context(y.clamp_min(0)))
        losses.append(F.cross_entropy(logits.flatten(0,1), y.flatten(), reduction='none').double().sum())
    nats = torch.stack(losses).sum().item()
    return dict(bpb=nats/math.log(2)/size, test_nats=nats, scored_tokens=len(test), scored_bytes=size)


def diagnose(model, test):
    # Gradients of the first attention via the quantized branch only. Ten disjoint
    # held-out minibatches estimate ||mean g||^2 / mean ||g - mean g||^2.
    grads, codes, errors, joins, scores = [],[],[],[],[]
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
    g = torch.stack(grads).double()
    signal = g.mean(0).square().sum().item()
    noise = (g-g.mean(0)).square().sum(1).mean().item()
    # Both codecs expose 8-bit product subcodes, 8 or 4 channels per subcode.
    codes = np.concatenate(codes).reshape(-1,D)
    radix = model.levels
    width = 8 if radix==2 else 4
    digits = np.searchsorted(np.array([0] if radix==2 else [-1,0,1]),codes)
    ids = digits.reshape(len(codes),-1,width) @ (radix**np.arange(width))
    bins = np.stack([np.bincount(col,minlength=256) for col in ids.T])
    p = bins/len(codes)
    return dict(mse=torch.stack(errors).mean().item(), product_8bit_usage=(bins>0).mean().item(),
                bits_per_8bit_slice=float(-(p*np.log2(np.maximum(p,1e-30))).sum(1).mean()),
                n_vectors=len(codes), left_fraction=torch.stack(joins).mean().item(),
                mean_join_pmi_bits=torch.stack(scores).mean().item(),
                grad_signal=signal, grad_noise=noise, grad_snr=signal/noise)


def train(name, data_pair, pmi, meta, arm, seed, levels, audit):
    train_data,test = data_pair
    torch.manual_seed(seed)
    model = Model(arm,pmi,levels).cuda()
    compressed = arm in ARMS[2:]
    batch, upper = (72,64) if compressed else (59,96)
    ys = batches(train_data,batch,seed)
    per_step = flops(batch,upper)
    if arm not in audit:
        audit[arm] = verify(model,ys[0],per_step)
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
    result = evaluate(model,test,meta['test_bytes'])
    if compressed:
        result['diagnostics'] = diagnose(model,test)
    n = sum(p.numel() for p in model.parameters())
    train_curve = torch.stack(losses).reshape(8,-1).mean(1).tolist()
    check(math.isfinite(result['bpb']) and all(map(math.isfinite,train_curve)), 'nonfinite')
    print(name,seed,arm,levels,round(result['bpb'],6),round(elapsed,2),flush=True)
    return dict(corpus=name, seed=seed, arm=arm, levels=levels if compressed else None,
                params=n, steps=STEPS, batch=batch, upper=upper, flops=per_step*STEPS,
                train_tokens=ys.numel(), train_bytes=ys.numel() if arm==ARMS[0] else int((ys>=128).sum())+ys.numel(),
                wall_ms_per_step=1000*elapsed/STEPS, train_nats_curve=train_curve, **result)


def summarize(rows):
    groups = {a:sorted([r for r in rows if r['arm']==a],key=lambda r:r['seed']) for a in ARMS}
    for rs in groups.values():
        check(tuple(r['seed'] for r in rs)==SEEDS, 'seed mismatch')
    check(len({(r['params'],r['flops'],r['scored_bytes']) for r in rows})==1, 'budget mismatch')
    bpb = {k:stats([r['bpb'] for r in rs]) for k,rs in groups.items()}
    gains = {k:stats([r['bpb']-s['bpb'] for r,s in zip(rs,groups[ARMS[2]])])
             for k,rs in groups.items() if k!=ARMS[2]}
    gates = {k:v['mean']>=(.01 if k==ARMS[3] else .02) for k,v in gains.items()}
    diag = {a:{k:stats([r['diagnostics'][k] for r in groups[a]])
               for k in groups[a][0]['diagnostics']} for a in ARMS[2:]}
    return dict(bpb=bpb, paired_savings_bpb=gains, gates=gates, diagnostics=diag,
                verdict='PASS' if all(gates.values()) else 'FAIL')


def experiment(row, save):
    check(flops(59,96)==flops(72,64), 'ledger')
    torch.backends.cuda.matmul.allow_tf32 = True
    row.update(seeds=SEEDS, corpora={}, checks={}, primary={}, repair={},
               optimizer='fused AdamW .003 wd .01, 16-step warmup times cosine to 10%',
               precision='FP32 tensors, TF32 allowed', token_unit='input positions',
               ledger='6B [sum_blocks(8 D^2 L + 2 D L^2) + T D V], dense train GEMMs, exclusions per registration')
    for name in CORPORA:
        pairs,pmi,meta = data(name)
        row['corpora'][name] = meta
        for seed in SEEDS:
            for arm in ARMS:
                row['runs'].append(train(name,pairs[int(arm!=ARMS[0])],pmi,meta,arm,seed,2,row['checks']))
                save()
        primary = [r for r in row['runs'] if r['corpus']==name]
        summary = row['primary'][name] = summarize(primary)
        save()
        if summary['verdict']=='FAIL':
            print('repair',name,summary['gates'],{k:round(v['mean'],6)
                for k,v in summary['diagnostics'][ARMS[2]].items()},flush=True)
            # Preregistered rate intervention, including the same intervention on the null.
            rescued = [r for r in primary if r['levels'] is None]
            for seed in SEEDS:
                for arm in ARMS[2:]:
                    r = train(name,pairs[1],pmi,meta,arm,seed,4,row['checks'])
                    row['runs'].append(r)
                    rescued.append(r)
                    save()
            row['repair'][name] = summarize(rescued)
        save()
    row['verdict'] = 'PASS' if all(v['verdict']=='PASS' for v in row['primary'].values()) else 'FAIL'


if __name__ == '__main__':
    execute('layer2_rechunking',experiment)
