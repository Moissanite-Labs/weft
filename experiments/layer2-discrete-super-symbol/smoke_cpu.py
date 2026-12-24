"""CPU smoke test of the Layer-2 super-symbol pipelines. No training, no guard required."""
from pathlib import Path
import sys

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_layer2_inversion as E

ok = 0
def done(msg):
    global ok
    ok += 1
    print('ok', ok, msg, flush=True)

if not E.flops(59,96) == E.flops(72,64) == 6681526272:
    raise RuntimeError('ledger')
done('ledger identity 6681526272')

train, test, meta = E.corpus('grammar')
raw = np.frombuffer(train, np.uint8).astype(np.int32)
counts = np.bincount(raw[:-1]*256+raw[1:], minlength=65536)
order = [i*256+i+64 for i in range(48)]
if not sum(counts[order])*2 == len(train):
    raise RuntimeError('digraph coverage')
pairs = {int(k).to_bytes(2,'big'): 128+i for i,k in enumerate(order)}
a, b = E.merge(train, pairs), E.merge(test, pairs)
l1_decode = {i: bytes([i]) for i in range(128)} | {v:k for k,v in pairs.items()}
if not b''.join(l1_decode[v] for v in b) == test:
    raise RuntimeError('L1 roundtrip')
ids = np.frombuffer(a, np.uint8).astype(np.int32)
test_ids = np.frombuffer(b, np.uint8).astype(np.int32)
gtest = test_ids
freq = np.bincount(ids[:-1]*E.V+ids[1:], minlength=E.V*E.V).reshape(E.V,E.V)
S = E.surprise_matrix(freq)
if not np.allclose(2.0**(-S[255]), (freq.sum(0)+1)/(freq.sum()+E.V)):
    raise RuntimeError('BOS backoff')
done('grammar L1 + surprise backoff')

for tag, parity in (('aligned', None), ('null', 1)):
    codes, pt = E.level2_codes(ids, parity)
    if not len(codes) == 31:
        raise RuntimeError('code count')
    ztr, _ = E.encode_l2(ids, codes, pt, l1_decode)
    zte, _ = E.encode_l2(test_ids, codes, pt, l1_decode)
    if not E.decode_l2(ztr, codes, pt, l1_decode) == train:
        raise RuntimeError('L2 train roundtrip')
    if not E.decode_l2(zte, codes, pt, l1_decode) == test:
        raise RuntimeError('L2 test roundtrip')
    re = np.frombuffer(E.merge(E.decode_l2(zte, codes, pt, l1_decode), pairs), np.uint8).astype(np.int32)
    zr, _ = E.encode_l2(re, codes, pt, l1_decode)
    if not np.array_equal(zr, zte):
        raise RuntimeError('idempotence')
    cuts = [k for k in list(range(1,97))+[128,255,256,511,1024,2048,4096] if k <= len(test_ids)]
    E.online_audit(test_ids, codes, pt, l1_decode, cuts)
    print(tag, 'compression', len(zte)/len(test_ids), 'codes', len(codes), 'passthrough', len(pt), flush=True)
done('grammar L2 aligned+null roundtrip, idempotence, online boundaries')

# Synthetic coverage: trigram match, bigram match, passthrough, byte single,
# and two-byte fallback for a non-passthrough merge code.
codes = {(200,201,202): 224, (200,201): 225}
pt = {200: 128, 201: 129}
ld = {i: bytes([i]) for i in range(128)} | {200: b'ab', 201: b'cd', 202: b'ef', 203: b'gh'}
stream = np.array([200,201,202,200,201,203,65,200,202,201,202], dtype=np.int32)
z, segs = E.encode_l2(stream, codes, pt, ld)
if not list(z) == [224,225,103,104,65,128,101,102,129,101,102]:
    raise RuntimeError('synthetic encode')
if not E.decode_l2(z, codes, pt, ld) == b'abcdefabcdghAabefcdef':
    raise RuntimeError('synthetic decode')
E.online_audit(stream, codes, pt, ld, list(range(1, len(stream)+1)))
done('synthetic trigram/passthrough/fallback + exhaustive online cuts')

train, test, meta = E.corpus('cpython')
raw = np.frombuffer(train, np.uint8).astype(np.int32)
counts = np.bincount(raw[:-1]*256+raw[1:], minlength=65536)
order = np.argsort(-counts, kind='stable')[:127]
pairs = {int(k).to_bytes(2,'big'): 128+i for i,k in enumerate(order)}
a, b = E.merge(train, pairs), E.merge(test, pairs)
l1_decode = {i: bytes([i]) for i in range(128)} | {v:k for k,v in pairs.items()}
ids = np.frombuffer(a, np.uint8).astype(np.int32)
tids = np.frombuffer(b, np.uint8).astype(np.int32)
for tag, parity in (('aligned', None), ('null', 1)):
    codes, pt = E.level2_codes(ids, parity)
    ztr, _ = E.encode_l2(ids, codes, pt, l1_decode)
    zte, _ = E.encode_l2(tids, codes, pt, l1_decode)
    if not E.decode_l2(ztr, codes, pt, l1_decode) == train:
        raise RuntimeError('cpython L2 train roundtrip')
    if not E.decode_l2(zte, codes, pt, l1_decode) == test:
        raise RuntimeError('cpython L2 test roundtrip')
    re = np.frombuffer(E.merge(E.decode_l2(zte, codes, pt, l1_decode), pairs), np.uint8).astype(np.int32)
    zr, _ = E.encode_l2(re, codes, pt, l1_decode)
    if not np.array_equal(zr, zte):
        raise RuntimeError('cpython idempotence')
    cuts = [k for k in list(range(1,97))+[128,255,256,511,1024,2048,4096] if k <= len(tids)]
    E.online_audit(tids, codes, pt, l1_decode, cuts)
    print('cpython', tag, 'Z/L1 test %.4f' % (len(zte)/len(tids)), 'bytes/Z %.3f' % (len(test)/len(zte)), flush=True)
done('cpython L2 aligned+null roundtrip, idempotence, online boundaries')

pmi = torch.tensor(np.where(freq>0, np.log2(np.maximum(1,freq)*freq.sum()/np.maximum(1,freq.sum(1)[:,None]*freq.sum(0)[None,:])), 0.))
sur = torch.tensor(S)
for arm in E.ARMS:
    m = E.Model(arm, pmi, sur)
    n = sum(p.numel() for p in m.parameters())
    if not n == 171136:
        raise RuntimeError('params ' + arm)
done('all six arms 171136 params on CPU')

torch.manual_seed(0)
for arm in (E.ARMS[2], E.ARMS[3], E.ARMS[4]):
    m = E.Model(arm, pmi, sur).eval()
    y = torch.randint(0, 255, (2, 96))
    x = E.context(y)
    base = x[:1].expand(96, -1).contiguous()
    suffix = torch.arange(96)[None,:] > torch.arange(96)[:,None]
    alt = torch.where(suffix, (base+37)%255, base)
    with torch.no_grad():
        err = (m(base)-m(alt)).abs().masked_fill(suffix[...,None],0).max().item()
    if not err == 0:
        raise RuntimeError('causality ' + arm)
done('CPU causality probe entropy/null/factored')

# Grammar routing degeneracy check: entropy rule should match reversed MI on
# the deterministic (x,y) triples away from the window start.
m = E.Model(E.ARMS[2], pmi, sur).eval()
y = torch.from_numpy(gtest[:96].astype(np.int64))[None,:]
x = E.context(y)
ai, bi = x[:,::3], x[:,1::3]
prev = torch.nn.functional.pad(x[:,2::3][:,:-1],(1,0),value=E.BOS)
sa = sur[prev,ai]
sa = torch.where(ai==E.BOS, torch.zeros_like(sa), sa)
sb = sur[ai,bi]
left = sb > sa
mi_left = pmi[ai,bi] >= 2
print('entropy left fraction', left.float().mean().item(), 'agreement with MI', (left==mi_left).float().mean().item(), flush=True)
done('grammar entropy routing computed')
print('SMOKE PASS', ok, 'groups', flush=True)
