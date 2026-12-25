"""Reduce per-seed benchmark measurements."""
import statistics

from collections import defaultdict

ENERGY = ("nvml_avg_power_w","energy_j_per_tok","energy_tok_per_j","energy_wh_run")

def stats(values):
    return dict(mean=statistics.mean(values),std=statistics.stdev(values))

def summarize(row):
    def metrics(v):
        t1,t2,t3 = [v[k] for k in ("T1","T2","T3")]
        a,b = (t1[k]["4"]["bpb"] for k in ("256","1024"))
        return dict(bpb_1x=a,bpb_4x=b,drift=b-a,
                    **{k:x["4"]["accuracy"] for k,x in t2.items()},
                    **{f"{k}_{depth}":x["accuracy"] for k,sub in t3.items() for depth,x in sub.items()})
    fp = row["eval"]["fp32"]
    base = metrics(fp)
    base["recall_minus_perm"] = base["recall_1"] - base["permutation"]
    base["recall_minus_decoy"] = base["recall_1"] - base["decoy_1"]
    row["metrics"] = dict(**base,lambda_L=statistics.mean(row["lambda_L"].values()),
        kick_recovery_pct=statistics.mean(row["kick_recovery_pct"].values()),
        **{k:row[k] for k in ("updates","tokens_per_s","peak_vram_mib",*ENERGY)})
    norms = row["gradient_norms"]
    row["gradient_summary"] = dict(maximum=max(norms), median=statistics.median(norms),
                                  clipped=sum(norm > 1. for norm in norms),
                                  clipped_fraction=sum(norm > 1. for norm in norms)/len(norms))
    row["degradation"] = {}
    sites = defaultdict(lambda:dict(values=0,saturation=0,nonfinite=0))
    for mode,v in row["eval"].items():
        for name,site in v["audit"].items():
            if not isinstance(site,dict) or "saturation" not in site:
                continue
            group = ("linear" if name.startswith("linear_") else "sphere" if name.startswith("sphere_") else name)
            for key in sites[group]:
                sites[group][key] += site[key]
        if mode=="fp32":
            continue
        scored = metrics(v)
        db = max(v["T1"][k]["4"]["bpb"]-x["4"]["bpb"] for k,x in fp["T1"].items())
        loss = max(x["accuracy"]-v[task][k][d]["accuracy"]
                   for task in ("T2","T3") for k,sub in fp[task].items() if k in v[task]
                   if k not in ("decoy_1","permutation") for d,x in sub.items() if d!="1")
        row["degradation"][mode] = dict(max_bpb_loss=db,max_accuracy_loss=loss,
            **{key:scored[key]-base[key] for key in scored})
    row["stability"] = {mode:{f"{task}_{k}_minus_4":m[f"{task}_{k}"]-m[f"{task}_4"]
                              for task in ("id","ood") for k in (8,12)}
                        for mode,v in row["eval"].items() for m in [metrics(v)]}
    row["stores"] = dict(sites)
    row["saturations"] = sum(x["saturation"] for x in sites.values())
    row["nonfinite"] = row["train_nonfinite"]+sum(x["nonfinite"] for x in sites.values())+sum(
        v["workspace_nonfinite"] for v in row["eval"].values())
