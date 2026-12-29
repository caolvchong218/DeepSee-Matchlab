"""Local Rev2 headless matches with durable per-game settlement. No network or account."""

from pathlib import Path
import os, json, time, argparse, secrets
from collections import Counter
from series_lock import OUT, own_lock, STOP, read

STATE = OUT / "series.json"
NEXT = OUT / "series_next.json"
PAGE = OUT / "竞技连战记录.html"
MODELS = {"B": "巴鲁斯 Rev2", "Y": "伊优 1.5"}
TEAMS = {
    "flex": "晨曦 · 玛洛地王",
    "main": "晨曦 · 地王皮神",
    "swift": "裁决 · 攻速霍光",
    "relay": "裁决 · 帝御接霍光",
}


def put(path, content):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf8")
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.04)


def save(path, data):
    put(path, json.dumps(data, ensure_ascii=False))


def tally(obj):
    c = Counter(r["result"] for r in obj["rows"])
    return f"{len(obj['rows'])}/{obj['count']} 局　{c['胜']} 胜　{c['平']} 平　{c['负']} 负"


def publish(obj, phase):
    from html import escape as h

    obj.update(phase=phase, time=time.strftime("%Y-%m-%d %H:%M:%S"))
    save(STATE, obj)
    body = []
    for i, r in reversed(list(enumerate(obj["rows"], 1))):
        count, mid, dead, drug = r["moves"]
        body.append(f"""<article><b>第 {i} 局　{h(r["result"])} · {r["rounds"]} 回合</b>　{h(MODELS[r["model"]])} 对 {h(MODELS[r["rival"]])}
        <p>{h(TEAMS[r["team"]])}　中切 {mid} · 死切 {dead} · 道具 {drug} · 决策 {count} 次</p>
        <details><summary>双方禁选与出场顺序</summary>我禁　{h(r["ban"])}<br>对手禁　{h(r["banned"])}<br>我方　{h(r["pick"])}<br>对方　{h(r["vs"])}<br>种子 {r["seed"]} · 我方位置 {r["seat"] + 1}</details></article>""")
    refresh = (
        '<meta http-equiv="refresh" content="4">'
        if phase.startswith(("加载", "对战"))
        else ""
    )
    put(
        PAGE,
        f"""<!doctype html><html lang="zh-CN"><meta charset=utf-8>{refresh}<title>竞技连战 · 本地</title>
    <style>body{{background:#eef3f7;font:16px/1.7 'Microsoft YaHei';max-width:830px;margin:40px auto;color:#123147}}article,header{{padding:22px;background:white;margin:14px;border-radius:16px}}header{{background:#133e55;color:white}}summary{{cursor:pointer;color:#08736e}}b{{color:#0b756e}}h1,p{{margin:5px 0}}</style>
    <header>本地竞技 6v6　·　不连接正式服，不改变段位<h1>{tally(obj)}</h1>{h(phase)}　{obj["time"]}</header>{"".join(body)}</html>""",
    )


def config(models, team):
    if not models or set(models) - set(MODELS) or team not in TEAMS:
        raise ValueError("模型或队伍无效")
    return {"models": models, "team": team}


def fresh(count, seed):
    if not (1 <= count <= 1000 and 0 <= seed < 2**32 - count):
        raise ValueError("局数或种子超出范围")
    return dict(count=count, seed=seed, rows=[])


def next_case(obj, cfg):
    i = len(obj["rows"])
    if i >= obj["count"]:
        raise ValueError("已经完成")
    opts = config(**cfg)
    m = opts["models"][i % len(opts["models"])]
    return i, obj["seed"] + i, opts["team"], m, "BY"[i % 2], (i // 2) % 2


def run(obj):
    publish(obj, "加载引擎和模型")
    from rush import (
        Arena,
        Protocol,
        pool,
        load_models,
        concepts,
        replace,
        games,
        ladder,
        names,
    )
    from rush_pressure import pressure

    opponents = ladder(25, obj["seed"])
    load_models("BY")
    d = concepts()
    choices = {
        "flex": replace(d["flex"], suit=447),
        "main": replace(d["main"], suit=447),
        "swift": pressure()["swift"],
        "relay": d["relay3512"],
    }
    with Arena(pool, 1, 2) as a:
        while len(obj["rows"]) < obj["count"]:
            if STOP.exists():
                return publish(obj, "已暂停")
            i, seed, key, m, rival, seat = next_case(obj, read(NEXT))
            strat = choices[key]
            foe = opponents[seed % len(opponents)]
            publish(obj, f"对战中 · 第 {i + 1} 局 · {MODELS[m]} 对 {MODELS[rival]}")
            row = (strat.team, foe, seat, seed, m, rival, strat.bp(), 0.0, False)
            (r,) = games([row], arena=a, experiment=Protocol([(key, strat)]))
            if (
                a.unknown
                or r["score"] is None
                or any(
                    len(set(r[k])) != 6 or not set(r[k]).isdisjoint(r[b])
                    for k, b in [("pick", "banned"), ("vs", "ban")]
                )
            ):
                raise RuntimeError("引擎未给出可信结算")
            summary = {
                k: "、".join(names[pid] for pid in r[k])
                for k in ("pick", "vs", "ban", "banned")
            }
            summary.update(
                team=key,
                seed=seed,
                seat=seat,
                model=m,
                rival=rival,
                moves=r["moves"],
                rounds=r["rounds"],
                result={1: "胜", 0: "负", 0.5: "平"}[r["score"]],
            )
            obj["rows"].append(summary)
            publish(obj, "对战结算")
            print(
                i + 1,
                key,
                m,
                rival,
                summary["result"],
                summary["rounds"],
                summary["moves"],
                flush=True,
            )
    publish(obj, "已完成")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=2)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--models", default="B")
    p.add_argument("--team", choices=TEAMS, default="flex")
    p.add_argument("--resume", action="store_true")
    o = p.parse_args()
    with own_lock() as free:
        if not free:
            raise SystemExit("已有本地任务")
        if o.resume:
            obj = read(STATE)
            if len(obj["rows"]) >= obj["count"]:
                return
        else:
            obj = fresh(o.count, secrets.randbits(30) if o.seed is None else o.seed)
            if STATE.exists():
                prev = read(STATE)
                save(
                    OUT
                    / (
                        "series_archive_"
                        + str(prev["seed"])
                        + "_"
                        + str(time.time_ns())
                        + ".json"
                    ),
                    prev,
                )
            save(NEXT, config(o.models, o.team))
        STOP.unlink(missing_ok=True)
        try:
            run(obj)
        except Exception as e:
            publish(obj, "中断 · " + str(e)[:150])
            raise
        finally:
            STOP.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
