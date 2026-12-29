"""A local-only queue. Panel can be closed while the worker finishes the series."""

import os, subprocess, sys, tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
from local_series import (
    STATE,
    OUT,
    NEXT,
    PAGE,
    STOP,
    TEAMS,
    MODELS,
    config,
    read,
    save,
    tally,
    own_lock,
)

ROOT = Path(__file__).resolve().parent
PYTHON = Path(sys.executable).with_name('pythonw.exe')
OPTIONS = {**MODELS, "BY": "轮换 · 巴鲁斯 / 伊优"}


def launch(args):
    OUT.mkdir(exist_ok=True)
    with (OUT / "series.log").open("a", encoding="utf8") as log:
        return subprocess.Popen(
            [
                str(PYTHON),
                "-B",
                "-X",
                "utf8",
                "-u",
                str(ROOT / "local_series.py"),
                *args,
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP,
        )


def main():
    root = tk.Tk()
    root.title("竞技连战  ·  DeepSee Matchlab")
    root.resizable(False, False)
    root.configure(bg="#f1f5f9")
    top = tk.Frame(root, bg="#15384b", padx=24, pady=16)
    top.pack(fill="x")

    def title(t, size, color):
        x = tk.Label(
            top,
            text=t,
            font=("Microsoft YaHei UI", size, "bold"),
            bg="#15384b",
            fg=color,
            anchor="w",
        )
        x.pack(fill="x")
        return x

    title("本地 6v6   /   不连接正式服，不改变段位", 10, "#9ae6de")
    score = title("竞技连战", 18, "white")
    status = title("就绪", 10, "#f2f6ff")
    box = tk.Frame(root, padx=24, pady=16, bg="#f1f5f9")
    box.pack(fill="both")

    def field(i, t, w):
        tk.Label(
            box, text=t, bg="#f1f5f9", fg="#15384b", font=("Microsoft YaHei UI", 10)
        ).grid(row=i, column=0, pady=7, sticky="w")
        w.grid(row=i, column=1, columnspan=3, padx=(12, 0), sticky="ew")
        return w

    model = field(
        0,
        "己方模型",
        ttk.Combobox(box, state="readonly", values=list(OPTIONS.values())),
    )
    team = field(
        1, "阵容打法", ttk.Combobox(box, state="readonly", values=list(TEAMS.values()))
    )
    n = field(2, "计划局数", ttk.Spinbox(box, from_=1, to=1000))
    n.set(2)
    model.current(0)
    team.current(0)
    if NEXT.exists():
        cfg = read(NEXT)
        model.set(OPTIONS.get(cfg["models"], OPTIONS["B"]))
        team.set(TEAMS[cfg["team"]])
    hint = tk.StringVar(value="对手从模拟阵容中轮换。关闭本窗口不会停止后台连战。")
    tk.Label(
        box,
        textvariable=hint,
        bg="#f1f5f9",
        fg="#366279",
        font=("Microsoft YaHei UI", 9),
    ).grid(row=3, column=0, columnspan=4, pady=10, sticky="w")
    proc = None

    def settings():
        return config(list(OPTIONS)[model.current()], list(TEAMS)[team.current()])

    def start(resume=False):
        nonlocal proc
        if proc and proc.poll() is None:
            return
        with own_lock() as free:
            if not free:
                return
        if resume:
            save(NEXT, settings())
            args = ["--resume"]
        else:
            if not n.get().isdigit() or not 1 <= int(n.get()) <= 1000:
                return messagebox.showerror("局数", "请输入 1 至 1000。")
            if STATE.exists():
                old = read(STATE)
                if len(old["rows"]) < old["count"] and not messagebox.askyesno(
                    "另开一轮", "有未完成的连战。归档上次记录并开新一轮吗？"
                ):
                    return
            args = [
                "--count",
                n.get(),
                "--team",
                settings()["team"],
                "--models",
                settings()["models"],
            ]
        proc = launch(args)
        hint.set("后台加载需要约一分钟。每局完成后会保存进度。")

    def pause():
        STOP.write_text("stop", encoding="utf8")
        hint.set("本局结束后暂停，加载中则在第一局前暂停。")

    def apply():
        save(NEXT, settings())
        hint.set("已保存，下一局生效。进行中的对局保持原设置。")

    def btn(i, t, cmd):
        b = ttk.Button(box, text=t, command=cmd, width=13)
        b.grid(row=4 + i // 4, column=i % 4, padx=2, pady=5, sticky="ew")
        return b

    new = btn(0, "开始新一轮", start)
    resume = btn(1, "继续上次", lambda: start(True))
    change = btn(2, "下局改用", apply)
    stop = btn(3, "局后暂停", pause)
    details = btn(4, "查看战报", lambda: os.startfile(PAGE))
    tk.Label(
        box,
        text="对手按巴鲁斯、伊优交替，满 50 回合看存活数。",
        bg="#f1f5f9",
        fg="#366279",
    ).grid(row=5, column=1, columnspan=3)

    def refresh():
        try:
            with own_lock() as free:
                busy = not free or (proc is not None and proc.poll() is None)
            obj = read(STATE) if STATE.exists() else None
            more = obj and len(obj["rows"]) < obj["count"]
            if obj:
                score.config(text=tally(obj))
                status.config(
                    text=(obj["phase"] if busy or not more else "未完成，可继续上次")[
                        :35
                    ]
                )
            for b, ok in [
                (new, not busy),
                (resume, not busy and more),
                (stop, busy),
                (change, busy),
                (details, PAGE.exists()),
            ]:
                b.configure(state="normal" if ok else "disabled")
        finally:
            root.after(1000, refresh)

    refresh()
    if "--check" in sys.argv:
        root.withdraw()
        root.update_idletasks()
        root.destroy()
    else:
        root.mainloop()


if __name__ == "__main__":
    main()
