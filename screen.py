from arena_eval import *


def report(results):
    return [sum(x["score"] == z for x in results) for z in [1, 0.5, 0, None]]


def rate(results):
    return np.mean([x["score"] for x in results if x["score"] is not None])


def ladder(n, seed):
    rng = np.random.default_rng(seed)
    wt = read(SRC / "builds.json")["ladder"]
    w = np.array([float(wt.get(str(k), 1)) for k in pool.ids])
    out = []
    while len(out) < n:
        team = []
        for i in (rng.exponential(size=len(w)) / np.maximum(1, w)).argsort():
            pid = int(pool.ids[i])
            if all(
                sum(x in g["name"] for x in team + [pid]) <= g["quantity"]
                for g in banned
            ):
                team.append(pid)
            if len(team) == 12:
                break
        if not any(set(team) == set(y) for y in opponents + out):
            out.append(team)
    return out
