"""On-policy tuning of the combat action head, leaving both official assistants intact."""

from rush import *
import torch.nn.functional as F


def source_hash():
    return hashlib.sha256(next(B.glob("*.pt")).read_bytes()).hexdigest()


def as_device(x):
    return torch.as_tensor(x, device=DEVICE)


class CombatHead:
    """Access only the hidden action features. No opponent or unobserved state is used."""

    def __init__(self, delta, training=False, seed=0, tau=0.8):
        self.delta = as_device(delta).float()
        self.training = training
        self.temp = tau
        self.collect = []
        self.pending = None
        self.rng = np.random.default_rng(seed)
        self.capture = False
        self.changed = 0
        self.n = 0

    def __enter__(self):
        nets["F"] = nets["B"]

        def hook(m, inputs):
            if self.capture:
                self.h = inputs[0].detach()

        self.handle = nets["B"].score[-1].register_forward_pre_hook(hook)
        return self

    def __exit__(self, *args):
        self.handle.remove()
        nets.pop("F", None)

    @torch.inference_mode()
    def apply(self, w, obs, mask, noise, temp):
        self.capture = True
        with torch.autocast(device_type="cuda", dtype=torch.float16):
            lp, _ = nets["B"](as_device(obs), as_device(mask).bool(), bp=False)
        self.capture = False
        assert self.h.shape == (len(w), 18, 256) and self.pending is None
        x = self.h.half()
        diff = (
            x.float() @ self.delta
            if self.delta.ndim == 1
            else (x.float() * self.delta[as_device(w), None, :]).sum(-1)
        )
        logits = lp + diff
        if self.training:
            # Independent exploration per replica. BP and opponents retain common random numbers.
            noisy = logits + self.temp * as_device(
                self.rng.gumbel(size=lp.shape).astype(np.float32)
            )
        else:
            noisy = logits + as_device(noise * temp[:, None])
        act = noisy.argmax(1)
        assert torch.isfinite(logits).all()
        self.n += len(w)
        self.changed += int((logits.argmax(1) != lp.argmax(1)).sum())
        if self.training:
            self.pending = (w, x, lp, act)
        return act.cpu().numpy()

    def confirm(self, flags):
        if self.pending is None:
            return
        w, x, lp, act = self.pending
        ok = flags[w] == 0
        if ok.any():
            self.collect.append((as_device(w[ok]), x[ok], lp[ok], act[ok]))
        self.pending = None

    def data(self):
        return [torch.cat(v, dim=0) for v in zip(*self.collect)]


def update(tr, returns, delta, it):
    rid, h, lp, act = tr.data()
    tr.collect.clear()
    scores = as_device(returns).float()
    # Leave-one-out group baseline. Each group has four independent trajectories.
    value = scores.reshape(-1, 4)
    adv = ((value - value.mean(1, keepdim=True)) * 4 / 3).flatten()
    scaled = adv[rid] / adv.std().clamp_min(0.05)
    tau = tr.temp
    start = as_device(delta).float()

    def all_logp(x):
        logits = torch.cat([c.float() @ x for c in h.split(2048)])
        return F.log_softmax((lp + logits) / tau, dim=1)

    prior = F.log_softmax(lp / tau, dim=1)
    old = all_logp(start)
    index = torch.arange(len(h), device=DEVICE)
    target = old[index, act]
    # The simulation backend disables grad. Only the standalone 256-vector is trainable.
    with torch.enable_grad():
        param = torch.nn.Parameter(start.clone())
        opt = torch.optim.Adam([param], lr=0.00036 / (1 + 0.1 * it))
        for epoch in range(4):
            for ix in torch.randperm(len(h), device=DEVICE).split(1536):
                logits = lp[ix] + h[ix].float() @ param
                p = F.log_softmax(logits / tau, dim=1)
                new = p.gather(1, act[ix, None]).squeeze(1)
                ratio = (new - target[ix]).exp()
                pg = torch.minimum(
                    ratio * scaled[ix], ratio.clamp(0.85, 1.15) * scaled[ix]
                )
                anchor = (prior[ix].exp() * (prior[ix] - p)).sum(1).mean()
                loss = -pg.mean() + 0.075 * anchor + 0.0008 * param.square().sum()
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_([param], 0.6)
                opt.step()
            with torch.no_grad():
                after = all_logp(param)
                kl = float((old.exp() * (old - after)).sum(1).mean())
                if kl > 0.005:
                    break
    after = all_logp(param.detach())
    shift = float((after.argmax(1) != lp.argmax(1)).float().mean())
    total_kl = float((prior.exp() * (prior - after)).sum(1).mean())
    delta = param.detach().cpu().numpy()
    assert np.isfinite(delta).all() and np.linalg.norm(delta) > 0
    metrics = dict(
        round=it + 1,
        episodes=len(scores),
        decisions=len(h),
        groups_nonconstant=int((value.std(1) > 0).sum()),
        epochs=epoch + 1,
        kl=kl,
        kl_original=total_kl,
        change=shift,
        norm=float(np.linalg.norm(delta)),
    )
    print("PPO", metrics, flush=True)
    return delta, metrics


def save(key, data):
    (OUT / (key + ".json")).write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf8"
    )


def sample_teams():
    # Independent of earlier model selection reports.
    return [v.team for v in concepts().values()]


def train(count=4, size=42, stem="head"):
    load_models()
    delta = np.zeros(256, np.float32)
    fingerprint = source_hash()
    p = sample_teams()
    targets = ladder(count * size, 402800)
    assert len(set(map(frozenset, targets))) == len(targets)
    save(stem + "_trainset", targets)
    metrics = []
    for it in range(count):
        start = time.monotonic()
        rows = [
            (
                p[(i + it) % len(p)],
                t,
                s,
                910800 + it * 100 + i,
                "F",
                m,
                None,
                0.25 if i % 2 == 0 else 0.0,
                False,
            )
            for m in "BY"
            for i, t in enumerate(targets[it * size : (it + 1) * size])
            for s in (0, 1)
            for repeat in range(4)
        ]
        print("training", it + 1, len(rows), time.strftime("%H:%M:%S"), flush=True)
        with CombatHead(delta, True, 903773 + it, 0.85) as actor:
            played = games(rows, actor=actor)
        for r in played:
            assert (
                r["score"] in (0, 0.5, 1)
                and len(set(r["pick"])) == len(set(r["vs"])) == 6
            )
        for i in range(0, len(rows), 4):
            assert (
                len(
                    {
                        (
                            tuple(r["pick"]),
                            tuple(r["vs"]),
                            r["seed"],
                            r["seat"],
                            r["rival"],
                        )
                        for r in played[i : i + 4]
                    }
                )
                == 1
            )
        save(stem + "_roll" + str(it + 1), played)
        delta, data = update(actor, [2 * r["score"] - 1 for r in played], delta, it)
        data.update(wdl=report(played), seconds=round(time.monotonic() - start, 2))
        metrics.append(data)
        save(
            stem + "_step" + str(it + 1),
            dict(
                step=16137,
                sha256=fingerprint,
                delta=delta.tolist(),
                metrics=metrics,
                role="combat only",
            ),
        )
        print(
            "saved",
            it + 1,
            data["wdl"],
            data["seconds"],
            time.strftime("%H:%M:%S"),
            flush=True,
        )
        del actor
        torch.cuda.empty_cache()


if __name__ == "__main__":
    if "--smoke" in sys.argv:
        train(1, 2, "mini")
    else:
        train()
