"""Paired competitive experiments in the shipped preview arena, with no online actions."""

import os


from screen import *
from dataclasses import dataclass, replace, asdict

SUITS = {v["id"]: i for i, v in enumerate(pool.cfg["suits"])}
TITLES = {v["id"]: i for i, v in enumerate(pool.cfg["titles"])}
BOOM = {3512: 31505, 4676: 37510, 4532: 28384, 4932: 38490}
H = 4515
CORE = [5000, 3516, 3739, 3577, 4766, 4946, 3673, 3788, 3711, 3586]
MAIN = [5000, 3516, 4950, 3739, 4354, 3577, 4946, 4661, 3788, 3673, 3586, 4732]
DASH = [3311, 3516, 3577, 4766, 3056, 3711, 3788, 3623, 4541, 4946, 3673, 3586]
WALL = [5000, 3516, 3739, 4354, 3577, 4946, 3673, 3788, 4732, 3586]


@dataclass
class Strategy:
    team: list
    lead: int = 0
    target: int = 0
    speed: bool = False
    suit: int = 462
    title: int = 595
    pressure: int = 0

    def bp(self):
        # Opposing bans and all unfilled slots remain policy decisions.
        if not self.lead:
            return None
        return dict(
            lead={self.lead: 500}, pick={self.target: 500} if self.target else {}
        )


def concepts():
    d = {
        "main": Strategy(MAIN),
        "butterfly": Strategy(DASH),
        "butterH": Strategy(DASH[:8] + [H] + DASH[9:], 3623, H),
        "direct": Strategy(CORE + [H, 3237], H),
        "speed": Strategy(CORE + [H, 3237], H, speed=True),
        "intercept": Strategy(CORE + [H, 3237], 3237, H),
        "flex": Strategy(CORE + [H, 3237]),
        "wing": Strategy(WALL + [H, 3237], 3739, H),
    }
    for pid in BOOM:
        d["relay" + str(pid)] = Strategy(CORE + [H, pid], pid, H)
    d.update(
        wind=Strategy(
            [5000, 3516, 3577, 4766, 3739, 4676, 4510, 4169, 3613, 3788, 4946, H],
            4676,
            4510,
        ),
        fastrelay=Strategy(CORE + [H, 4676], 4676, H, True),
        sword=Strategy(WALL + [H, 4676], 4676, H),
        double=Strategy(
            [5000, 3516, 3577, 4766, 3739, 4676, 3512, 3788, 3711, 4946, 3673, H],
            3512,
            H,
        ),
    )
    assert len(d) == 16
    for key, v in d.items():
        assert legal(v.team), (key, v)
    return d


def entry(pid, speed=False):
    if speed and pid == H:
        return next(
            i
            for i, w in pool.choices[idx[pid]]
            if "atk_spd" in pool.entries[i]["template"]
        )
    return int(standard[idx[pid]])


def suites(seed):
    # Same suit/title/level on each matched opponent, shuffled blocks of 11.
    seq = np.repeat(
        [s["id"] for s in pool.cfg["suits"]], [s["weight"] for s in pool.cfg["suits"]]
    )
    return int(
        np.random.default_rng(seed // len(seq)).permutation(seq)[seed % len(seq)]
    )


class Protocol:
    def __init__(self, cases):
        self.cases = cases
        self.log = [
            dict(
                key=k,
                suit=v.suit,
                title=v.title,
                order=0,
                relay=0,
                huo=0,
                hits=0,
                first=0,
            )
            for k, v in cases
        ]

    def configure(self, rows, plans, dr, decisions):
        for i, (_, v) in enumerate(self.cases):
            seat = rows[i][2]
            seed = rows[i][3]
            self.log[i]["enemy_suit"] = suites(seed)
            for side in [seat, 1 - seat]:
                sid, title = (v.suit, v.title) if side == seat else (suites(seed), 471)
                plans[i, side, 96:98] = [SUITS[sid], 0 if sid == 387 else 1301040]
                for slot, pi in enumerate(dr.order[i, side]):
                    pid = int(pool.ids[pi])
                    j = (
                        entry(pid, side == seat and v.speed)
                        + TITLES[title] * len(pool.tiers)
                        + pool.tiers.index("280" if seed % 2 else "260")
                    )
                    assert (
                        pool.entries[j]["petId"] == pid
                        and pool.entries[j]["cultivate"]["titleId"] == title
                    )
                    plans[i, side, slot * 16] = j
            lead = int(decisions[i, seat, 3])
            assert v.lead == 0 or v.lead == lead or v.lead in decisions[i, 1 - seat, :3]
            if v.target:
                assert (
                    v.target in decisions[i, seat, 3:]
                    or v.target in decisions[i, 1 - seat, :3]
                )
        self.sides = np.array([r[2] for r in rows])

    def verify(self, e, plans):
        assert np.all(e.info[:, 0] == 0)
        for i, s in enumerate(e.info[:, 1]):
            for j in [0, 1]:
                sid = pool.cfg["suits"][plans[i, s ^ j, 96]]["id"]
                assert round(e.x[i, 4 + j] * 500) == sid, (i, sid, e.x[i, 4 + j])

    def prioritize(self, e, lp, ours, our_mask):
        for j, i in zip(np.flatnonzero(our_mask), ours):
            v = self.cases[i][1]
            if not v.pressure or self.log[i]["huo"] >= v.pressure or e.info[i, 5]:
                continue
            start = 128 + 144 * e.info[i, 8]
            if round(float(e.x[i, start]) * 5000) != H:
                continue
            ids = np.rint(e.x[i, start + 48 : start + 138 : 18] * 40000).astype(int)
            k = np.flatnonzero(
                np.isin(ids, [36655, 36656]) & e.mask[i, :5].astype(bool)
            )
            if len(k):
                lp[j, k] += 500

    def act(self, e, act, ours):
        for i in ours:
            l = self.log[i]
            v = self.cases[i][1]
            slot = e.info[i, 8]
            x = e.x[i]
            start = 128 + 144 * slot
            pid = round(float(x[start]) * 5000)
            if e.info[i, 5]:
                if pid == v.lead and v.target and not l["relay"]:
                    for j in range(6):
                        if (
                            e.mask[i, 5 + j]
                            and round(float(x[128 + 144 * j]) * 5000) == v.target
                        ):
                            act[i] = 5 + j
                            l["relay"] = v.target
                            break
                continue
            skills = x[start + 48 : start + 138 : 18]
            if not l["first"] and pid == v.lead and pid in BOOM:
                z = np.where(np.rint(skills * 40000) == BOOM[pid])[0]
                assert len(z) == 1, (pid, skills * 40000)
                if e.mask[i, z[0]]:
                    act[i] = z[0]
                    l["order"] = BOOM[pid]
            if pid == H:
                l["huo"] += 1
                if act[i] < 5 and round(float(skills[act[i]]) * 40000) in (
                    36655,
                    36656,
                ):
                    l["hits"] += 1
                    if l["huo"] == 1:
                        l["first_hit"] = round(float(skills[act[i]]) * 40000)
            if not l["first"]:
                l["first"] = (
                    round(float(skills[act[i]]) * 40000) if act[i] < 5 else -int(act[i])
                )


def run(label, strategies, foes, offset, arena):
    cases = []
    rows = []
    for key, v in strategies.items():
        for i, foe in enumerate(foes):
            for other in "BY":
                for s in [0, 1]:
                    cases.append((key, v))
                    rows.append(
                        (v.team, foe, s, offset + i, "B", other, v.bp(), 0.0, False)
                    )
    p = Protocol(cases)
    print(label, "start", len(rows), time.strftime("%H:%M:%S"), flush=True)
    z = games(rows, arena=arena, experiment=p)
    assert not arena.unknown, arena.unknown
    for r, meta in zip(z, p.log):
        r.update(meta)
        assert (
            r["score"] is not None
            and len(set(r["pick"])) == 6
            and len(set(r["vs"])) == 6
        )
        assert set(r["pick"]).isdisjoint(r["banned"]) and set(r["vs"]).isdisjoint(
            r["ban"]
        )
    (OUT / ("rush_" + label + ".json")).write_text(
        json.dumps(z, separators=(",", ":")), encoding="utf8"
    )
    print(label, "end", time.strftime("%H:%M:%S"))
    for k in strategies:
        d = [r for r in z if r["key"] == k]
        print(
            k,
            report(d),
            *[report([r for r in d if r["rival"] == m]) for m in "BY"],
            "mean",
            round(np.mean([r["rounds"] for r in d]), 2),
            "boom/relay/huo",
            *[sum(bool(r[f]) for r in d) for f in ("order", "relay", "huo")],
        )
    return z


def choose(z, d):
    def score(k):
        a = [r for r in z if r["key"] == k]
        return (
            sum(r["score"] == 1 for r in a),
            sum(r["score"] for r in a),
            -sum(r["rounds"] for r in a),
        )

    order = sorted(d, key=score, reverse=True)
    best = next(k for k in order if d[k].lead in BOOM)
    primary = next(
        k for k in order if H in d[k].team and d[k].lead not in BOOM and d[k].lead
    )
    short = list(dict.fromkeys(["main", best, primary] + order))[:5]
    return {
        **{k: d[k] for k in short},
        **{k + "_cx": replace(d[k], suit=447) for k in short},
    }


def main():
    d = concepts()
    foes = ladder(96, 1298351)
    assert len(set(frozenset(f) for f in foes)) == len(foes) and all(
        legal(f) for f in foes
    )
    print("Arena", B.name, Y.name, "start", time.strftime("%H:%M:%S"))
    load_models("BY")
    n = 1280
    with Arena(pool, n, 6) as a:
        print("ready", time.strftime("%H:%M:%S"))
        z = run("screen", d, foes[:20], 1601050, a)
        short = choose(z, d)
        (OUT / "rush_plan.json").write_text(
            json.dumps({k: asdict(v) for k, v in {**d, **short}.items()})
        )
        for j in range(2):
            run(
                "final" + str(j),
                short,
                foes[20 + 32 * j : 52 + 32 * j],
                1602100 + 32 * j,
                a,
            )


if __name__ == "__main__":
    main()
