from backend import *
from collections import Counter


# Use the original app's entry indices. Add one user variant for each equipped pet.
def prepare():
    standard = []
    customized = {}
    approximations = []
    for j, k in enumerate(pool.ids):
        base_idx = max(pool.choices[j], key=lambda t: t[1])[0]
        standard.append(base_idx)
        if k not in gear:
            continue
        g = gear[k]
        skills = g["skills"]
        match = max(
            pool.choices[j],
            key=lambda v: (len(set(skills) & set(pool.entries[v[0]]["skills"])), v[1]),
        )[0]
        customized[k] = len(pool.entries)
        for offset in range(len(pool.tiers)):
            entry = copy.deepcopy(pool.entries[match + offset])
            if set(entry["skills"]) == set(skills):
                entry["skills"] = skills
            elif offset == 0:
                approximations.append(int(k))
            entry["cultivate"]["ev"] = [g["ev"][i] for i in [1, 3, 2, 4, 5, 0]]
            entry["cultivate"]["natureId"] = g["nature"]
            pool.entries.append(entry)
    pool.pet_ids = np.array([v["petId"] for v in pool.entries])
    return np.array(standard), customized, approximations


standard, customized, approx = prepare()


def common(team, seed, seat, actual=True):
    tier = pool.tiers.index("260" if (seed % 3) else "280")
    result = np.zeros(105 + len(pool.ids), np.int32)
    result[105:] = lim
    for j, pi in enumerate(team):
        pid = int(pool.ids[pi])
        entry = standard[pi]
        damage = [35] * 3
        if actual:
            entry = customized[pid]
            damage = gear[pid]["damage"] or [35] * 3
        result[j * 16 : (j + 1) * 16] = [
            entry + tier,
            *damage,
            6,
            36,
            0,
            30,
            8,
            5,
            1,
            5,
            2,
            5,
            5,
            5,
        ]
    result[96:105] = [
        0,
        1301040,
        5,
        *[pool.cfg["medicines"][str(i)] for i in pool.items],
    ]
    return result


@torch.inference_mode()
def evaluate(key, x, mask, bp):
    with torch.autocast("cuda", dtype=torch.float16):
        lp, v = nets[key](
            torch.from_numpy(x).to(DEVICE),
            torch.from_numpy(mask).bool().to(DEVICE),
            bp=bp,
        )
        return lp.cpu().numpy()


def games(rows, arena=None, actor=None, experiment=None):
    # rows: roster, enemy, seat, seed, own model, opposing model, BP offsets, temperature, real gear
    n = len(rows)
    a = np.arange(n)
    us = np.array([r[2] for r in rows], np.int32)
    seeds = np.array([r[3] for r in rows], np.uint32)
    temp = np.array([r[7] for r in rows], np.float32)
    assert all(legal(r[0]) and legal(r[1]) for r in rows)
    teams = np.array(
        [[[idx[x] for x in r[s ^ r[2]]] for s in range(2)] for r in rows], np.int32
    )
    model = np.array([[r[4 + (s ^ r[2])] for s in range(2)] for r in rows])
    dr = Draft(pool, teams, np.tile(lim, (n, 1)))
    decisions = np.empty((n, 2, 9), int)
    rngs = {int(s): np.random.default_rng(int(s)) for s in set(seeds)}
    # Common random numbers for candidate comparisons and for mirrored seats
    noise = {
        s: rng.gumbel(size=(180, 2, 18)).astype(np.float32) for s, rng in rngs.items()
    }
    throws = np.array([noise[int(s)] for s in seeds])
    for i in range(9):
        x, mask = dr.view()
        logp = np.empty((n, 2, 18), np.float32)
        for key in np.unique(model):
            ix = model == key
            logp[ix] = evaluate(key, x[ix], mask[ix], True)
        if not np.isfinite(logp).all():
            raise RuntimeError("BP nonfinite")
        for j, r in enumerate(rows):
            if i < 3 and len(r) > 9 and r[9]:
                # Stress test: force the opponent's three bans, preserving legality.
                forced = r[0].index(r[9][i])
                assert mask[j, 1 - r[2], forced]
                logp[j, 1 - r[2], forced] = 1e6
            if r[6] is None:
                continue
            tar = r[1] if i < 3 else r[0]
            opts = r[6].get("ban" if i < 3 else "lead" if i == 3 else "pick", {})
            bonus = np.array([opts.get(k, 0.0) for k in tar])
            if r[6].get("fixed", False):
                logp[j, r[2], :12] = np.where(mask[j, r[2], :12], bonus, -1.0e9)
            else:
                logp[j, r[2], :12] += bonus
        logp[a, us] += throws[:, i, 0] * temp[:, None]
        logp[a, 1 - us] += throws[:, i, 1] * temp[:, None]
        act = logp.argmax(-1)
        decisions[:, :, i] = pool.ids[
            teams[a[:, None], [1, 0] if i < 3 else [0, 1], act]
        ]
        dr.commit(act)
    plans = np.array(
        [
            [
                common(dr.order[j, s], r[3], s, actual=(s == r[2] and r[8]))
                for s in range(2)
            ]
            for j, r in enumerate(rows)
        ]
    )
    for j, r in enumerate(rows):
        if len(r) > 10 and r[10]:
            for slot, pi in enumerate(dr.order[j, r[2]]):
                if int(pool.ids[pi]) in r[10]:
                    plans[j, r[2], 16 * slot + 1 : 16 * slot + 4] = r[10][
                        int(pool.ids[pi])
                    ]
        if len(r) > 11 and r[11]:
            # Harder equipment profile. Stable field gear for each paired opponent.
            side = 1 - r[2]
            suit, title, tier = r[11]
            plans[j, side, 96] = suit
            if pool.cfg["suits"][suit]["id"] == 387:
                plans[j, side, 97] = 0
            for slot, pi in enumerate(dr.order[j, side]):
                plans[j, side, 16 * slot] = (
                    standard[pi] + title * len(pool.tiers) + pool.tiers.index(tier)
                )
            for slot, pi in enumerate(dr.order[j, r[2]]):
                plans[j, r[2], 16 * slot] = customized[
                    int(pool.ids[pi])
                ] + pool.tiers.index("260")
    if experiment is not None:
        experiment.configure(rows, plans, dr, decisions)
    plan = dr.attach(plans)
    owned = arena is None
    e = Arena(pool, n, 5) if owned else arena
    e.reset(plan, seeds)
    if experiment is not None:
        experiment.verify(e, plans)
    count = np.zeros((n, 4), int)
    opening = np.full(n, -1, int)
    for t in range(166):
        active = np.flatnonzero(e.info[:, 0] == 0)
        if not len(active):
            break
        s = e.info[active, 1]
        who = model[active, s]
        act = np.zeros(n, np.int32)
        for key in np.unique(who):
            w = active[who == key]
            if actor is not None and key == "F":
                assert (s[who == key] == us[w]).all()
                act[w] = actor.apply(w, e.x[w], e.mask[w], throws[w, t + 9, 0], temp[w])
                continue
            lp = evaluate(key, e.x[w], e.mask[w], False)
            if not np.isfinite(lp).all():
                raise RuntimeError("fight nonfinite")
            lp += throws[w, t + 9, (e.info[w, 1] != us[w]).astype(int)] * temp[w, None]
            if experiment is not None and hasattr(experiment, "prioritize"):
                experiment.prioritize(
                    e, lp, w[us[w] == s[who == key]], us[w] == s[who == key]
                )
            act[w] = lp.argmax(1)
        if experiment is not None:
            experiment.act(e, act, active[s == us[active]])
        assert e.mask[active, act[active]].all()
        our = active[s == us[active]]
        swap = (act[our] >= 5) & (act[our] < 11) & (act[our] != e.info[our, 8] + 5)
        death = e.info[our, 5] > 0
        summary = np.column_stack(
            [
                np.ones(len(our), int),
                swap & ~death,
                swap & death,
                (act[our] >= 11) & (act[our] < 17),
            ]
        )
        e.step(act)
        ok = e.info[our, 12] == 0
        if actor is not None:
            actor.confirm(e.info[:, 12])
        first = our[ok & (opening[our] < 0)]
        opening[first] = act[first]
        count[our[ok]] += summary[ok]
    info = e.info.copy()
    if e.unknown:
        print("unknown", e.unknown)
    if owned:
        e.close()
    if np.any(info[:, 0] == 0):
        raise ValueError("unfinished")
    if not np.all(info[:, 0] == 1):
        print("discard", Counter(info[info[:, 0] != 1, 4]))
    return [
        dict(
            team=r[0],
            enemy=r[1],
            seat=r[2],
            seed=r[3],
            model=r[4],
            rival=r[5],
            temp=r[7],
            actual=r[8],
            ban=decisions[j, r[2], :3].tolist(),
            banned=decisions[j, 1 - r[2], :3].tolist(),
            pick=decisions[j, r[2], 3:].tolist(),
            vs=decisions[j, 1 - r[2], 3:].tolist(),
            score=None if z[0] != 1 else (0.5 if z[2] < 0 else float(z[2] == r[2])),
            rounds=int(z[3]),
            cap=int(z[11]),
            opening=int(opening[j]),
            moves=count[j].tolist(),
        )
        for j, (r, z) in enumerate(zip(rows, info))
    ]
