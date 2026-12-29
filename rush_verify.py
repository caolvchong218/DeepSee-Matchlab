"""Check the shipped Rev2 runtime and compare the CUDA adapter with reference recommendations."""

from rush import *


def check():
    load_models("BY")
    cpu = module("preview_cpu", B / "see/model.py")
    ref = cpu.expanded(pool, cpu.load_checkpoint(next(B.glob("*.pt"))))
    old = module("old_cpu", Y / "see/model.py")
    y = torch.load(next(Y.glob("*.pt")), weights_only=True, map_location="cpu")
    # Rev2 records additional IDs. Match the upstream expand() rule independently.
    vy = pol.vocabulary(pool, y["vocab"])
    wy = {k: v.float().numpy() for k, v in y["model"].items()}
    for name, layer in [
        ("moves", "moves.weight"),
        ("sources", "public.sources.weight"),
        ("pets", "pets.weight"),
    ]:
        assert vy[name][: len(y["vocab"][name])] == y["vocab"][name]
        delta = vy[name][len(y["vocab"][name]) :]
        print("additional", name, delta)
        wy[layer] = np.pad(wy[layer], ((0, len(delta)), (0, 0)))
    refy = old.Policy(y["shape"], vy, wy)

    def compare(x, mask, bp):
        x = x[:4].copy()
        mask = mask[:4].astype(bool)
        for m, refnet in [("B", ref), ("Y", refy)]:
            expected = refnet(x, mask, bp)[0]
            logp = evaluate(m, x, mask, bp)
            pred = np.exp(logp)
            print(
                m,
                "BP" if bp else "fight",
                np.max(np.abs(pred - expected)),
                pred.argmax(1),
                expected.argmax(1),
            )
            assert np.isfinite(pred).all() and np.max(np.abs(pred - expected)) < 0.025

    n = 4
    team = [H, 3512, 4676, 4932, 4532, 3237]
    foes = [MAIN[:6], DASH[:6]]
    indices = [idx[k] for k in team]
    t = np.array(
        [[[idx[k] for k in CORE + [H, 3512]], [idx[k] for k in MAIN]]] * n, np.int32
    )
    dr = Draft(pool, t, np.tile(lim, (n, 1)))
    x, m = dr.view()
    compare(x[:, 0], m[:, 0], True)
    plans = np.array(
        [
            [
                common(indices, 11, 0, False),
                common([idx[k] for k in foes[i // 2]], 11, 1, False),
            ]
            for i in range(n)
        ]
    )
    plans[:, 0, 96] = [SUITS[462], SUITS[447]] * 2
    for i in range(9):
        dr.commit(dr.view()[1].argmax(-1))
    # Here the six test subjects are installed directly, independent of the sample draft.
    with Arena(pool, n, 2) as a:
        a.reset(plans, np.array([42, 42, 43, 43]))
        assert (a.info[:, 1] == 0).all()
        st = np.rint(a.x[:, 128:992].reshape(n, 6, 144)[:, :, 12:18] * 1000).astype(int)
        print("stats Huo", st[:, 0, :], "delta", st[0] - st[1])
        assert (st[::2] - st[1::2] == [60, 60, 0, 0, 20, -60]).all()
        print("suits", a.x[:, 4:6] * 500)
        assert (np.rint(a.x[:, 4] * 500) == [462, 447, 462, 447]).all()
        compare(a.x, a.mask, False)
        for i in range(4):
            a.step(a.mask.argmax(1))
            compare(a.x, a.mask, False)
        print("unknown", a.unknown)


if __name__ == "__main__":
    check()
