"""Same 64 paired rivals as the final round. Freeze variants before evaluation."""

from rush import *


def pressure():
    d = concepts()
    return dict(
        strike=replace(d["direct"], pressure=1),
        swift=replace(d["speed"], pressure=1),
        triple=replace(d["direct"], pressure=3),
        guard=replace(d["relay3512"], pressure=2),
        lock=replace(d["relay4676"], pressure=2),
    )


def main():
    v = pressure()
    both = {**v, **{k + "_cx": replace(s, suit=447) for k, s in v.items()}}
    (OUT / "rush_pressure_plan.json").write_text(
        json.dumps({k: asdict(s) for k, s in both.items()})
    )
    foes = ladder(96, 1298351)[20:84]
    load_models("BY")
    with Arena(pool, 1280, 6) as a:
        for j, choices in enumerate(
            [v, {k: s for k, s in both.items() if k.endswith("_cx")}]
        ):
            z = run("pressure" + str(j), choices, foes, 1602100, a)
            for r in z:
                if (
                    r["key"].split("_")[0] in ("strike", "swift", "triple")
                    and r["pick"][0] == H
                ):
                    assert r["first"] in (36655, 36656), r


if __name__ == "__main__":
    main()
