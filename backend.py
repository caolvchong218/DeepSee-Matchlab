"""Local paired PvP evaluation. No network access or interaction with the game."""

import os, sys, time, copy, json, hashlib, importlib.util
from pathlib import Path

os.environ.update(
    OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", THREADS="5"
)
import numpy as np
import torch

torch.set_num_threads(1)
torch.set_grad_enabled(False)
torch.manual_seed(1229)
LAB = Path(__file__).resolve().parent
OUT = LAB / "outputs"
OUT.mkdir(exist_ok=True)
PUB = Path(os.environ.get("DEEPSEER_HOME", LAB / "runtime")).resolve()
SRC = (
    Path(os.environ.get("DEEPSEER_SOURCE", LAB.parent / "DeepSee-R")).resolve()
    / "training"
    / "see"
)


def getroot(key):
    r = PUB / (key + "-v1.5.0") / "Windows-x64"
    return r / (r / "active").read_text(encoding="utf-8-sig").strip()


Y = getroot("yiyou")
REV2 = True
root = PUB / "balusi-v1.5.0-thinking-preview-rev2"
B = root / (root / "active").read_text(encoding="utf-8-sig").strip()
ENGINE = B
os.environ["SEER_ENGINE"] = str(ENGINE / "engine")
os.chdir(ENGINE / "engine")
dlls = [
    os.add_dll_directory(str(f)) for f in (ENGINE / "build", ENGINE.parent / "runtime")
]
sys.path[:0] = [str(ENGINE / "see"), str(SRC)]
import env as win
from draft import Draft


def module(k, filepath):
    spec = importlib.util.spec_from_file_location(k, str(filepath))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


native = module("native", SRC / "env.py")
pol = module("pl", SRC / "model.py")
from schema21 import D, BOARD


class Arena(win.Arena):
    step = native.Arena.step
    reset = native.Arena.reset
    _run = native.Arena._run
    report = native.Arena.report


DEVICE = "cuda"
assert torch.cuda.is_available()
base = [5000, 3311, 4950, 3739, 4354, 3577, 4946, 4661, 3788, 3673, 3586, 4732]


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


gear = {}
opponents = []
pool = win.Pool()
idx = {int(k): i for i, k in enumerate(pool.ids)}
names = {r["id"]: r["name"] for r in pool.cfg["pets"]}
lim = pool.rules.membership[pool.rules.labels]


def legal(roster):
    return (
        len(roster) == len(set(roster)) == 12
        and all(k in idx for k in roster)
        and all(sum(k in g["name"] for k in roster) <= g["quantity"] for g in banned)
    )


banned = read(ENGINE / "engine/scripts/data/raw/unity_json/pvpBan.json")["data"]
assert all(legal(k) for k in opponents + [base])


def net(file):
    ck = torch.load(file, map_location="cpu", weights_only=True)
    print(
        "Load",
        file.name,
        ck["shape"],
        ck.get("games"),
        ck["engine_sha256"][:10],
        flush=True,
    )
    n = pol.Policy(ck["shape"], pol.vocabulary(pool, ck["vocab"]))
    if REV2 and "extra_field.weight" in ck["model"]:
        # This release has 147 additional input columns with a zero projection.
        # Refuse to silently drop them on a future checkpoint.
        extra = ck["model"].pop("extra_field.weight")
        assert extra.shape[1] == 147 and not extra.count_nonzero()
    n.expand(ck["model"])
    if hasattr(n, "critic"):
        del n.critic
    return n.eval().to(DEVICE)


nets = {}


def load_models(keys="YB"):
    print("GPU", torch.cuda.get_device_name(0), "pool", len(pool.ids), flush=True)
    for k, file in [("Y", next(Y.glob("*.pt"))), ("B", next(B.glob("*.pt")))]:
        if k in keys:
            nets[k] = net(file)
    print("loaded", list(nets), flush=True)


if __name__ == "__main__":
    load_models()
    with Arena(pool, 2, 2) as a:
        print("Arena", a._strided, a.x.shape, flush=True)
