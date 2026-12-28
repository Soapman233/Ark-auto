"""Local, manual annotation of supplied frames. No capture or game input."""
from pathlib import Path
from typing import Callable


_TAGS = (
    ("other", "其他画面"), ("peer", "队友决策"), ("self", "本人待选"),
    ("selected", "本人已选"), ("confirm", "确认提示"), ("rack", "装备栏可见"),
    ("unknown", "无法判断"),
)
_NAMES = dict(_TAGS)


def _time(ms):
    seconds, ms = divmod(int(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{ms:03}"


def review(folder: Path, entries: list[dict], labels: dict[str, str],
           save: Callable[[dict[str, str]], None], *, smoke=False):
    """Review in manifest order. Only an explicit choice changes a label."""
    if not entries:
        raise ValueError("没有可复核的画面")

    import tkinter as tk
    from tkinter import ttk
    import cv2
    import numpy as np

    win = tk.Tk()
    win.withdraw()
    try:
        win.title("Ark-Auto · 补给画面复核")
        width = min(1280, max(480, win.winfo_screenwidth() - 100),
                    max(480, (win.winfo_screenheight() - 300) * 16 // 9))
        height = width * 9 // 16
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        title, detail, status = (tk.StringVar(win) for _ in range(3))
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, textvariable=title).pack(side="left")
        ttk.Label(bar, textvariable=detail).pack(side="right")
        screen = tk.Canvas(frame, width=width, height=height, bg="#161b21", highlightthickness=0)
        screen.pack(fill="x")
        ttk.Label(frame, text="本人指录制者。确认提示仅表示出现提示，看到装备栏不能证明道具已到账。").pack(
            anchor="w", pady=8)
        choices = ttk.Frame(frame)
        choices.pack(fill="x")
        nav = ttk.Frame(frame)
        nav.pack(fill="x", pady=(8, 0))
        current = tk.StringVar(win)
        state = dict(labels)
        pos = next((i for i, e in enumerate(entries) if e["file"] not in state), 0)
        readable = False

        def update(message=""):
            row = entries[pos]
            key = state.get(row["file"], "")
            current.set(key)
            remaining = sum(e["file"] not in state for e in entries)
            source = ("历史散图，无连续时间" if row.get("archive") else
                      f"{_time(row['ms'])}    原帧 {row['index']}")
            hint = {"panel": "候选画面", "context": "前后画面", "sample": "采样画面"}[row["hint"]]
            title.set(f"{pos+1} / {len(entries)}    {source}    {hint}")
            detail.set(f"未标 {remaining}    当前  {_NAMES.get(key, '未标')}")
            status.set(message)

        def show(index):
            nonlocal pos, readable
            pos = max(0, min(index, len(entries)-1))
            readable = False
            screen.delete("all")
            try:
                raw = (folder / entries[pos]["file"]).read_bytes()
                src = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
                if src is None:
                    raise ValueError("decode")
                h, w = src.shape[:2]
                scale = min(width/w, height/h, 1)
                if scale < 1:
                    src = cv2.resize(src, (max(1, int(w*scale)), max(1, int(h*scale))),
                                     interpolation=cv2.INTER_AREA)
                ok, png = cv2.imencode(".png", src)
                if not ok:
                    raise ValueError("encode")
                screen.photo = tk.PhotoImage(master=win, data=png.tobytes(), format="png")
                screen.create_image(width//2, height//2, image=screen.photo)
                readable = True
                update()
            except (OSError, ValueError, cv2.error, tk.TclError):
                screen.create_text(width//2, height//2, text="无法读取画面，请检查文件", fill="white")
                update("未读取，禁止标注")
                if smoke:
                    raise

        def mark(key):
            if not readable or smoke:
                update("未保存")
                return
            candidate = state.copy()
            name = entries[pos]["file"]
            if key:
                candidate[name] = key
            else:
                candidate.pop(name, None)
            try:
                save(candidate.copy())
            except Exception:
                update("保存失败，原标注已保留")
                return
            state.clear()
            state.update(candidate)
            labels.clear()
            labels.update(candidate)
            update("已保存" if key else "已清除")

        def next_missing():
            for step in range(1, len(entries)+1):
                target = (pos+step) % len(entries)
                if entries[target]["file"] not in state:
                    show(target)
                    return
            update("已全部标注")

        def next_panel():
            for step in range(1, len(entries)+1):
                target = (pos+step) % len(entries)
                if entries[target]["hint"]=="panel" and entries[target]["file"] not in state:
                    show(target)
                    return
            update("没有待标候选")

        for index, (key, name) in enumerate(_TAGS, 1):
            ttk.Radiobutton(choices, text=f"{index} {name}", value=key, variable=current,
                            command=lambda k=key: mark(k)).grid(row=(index-1)//4, column=(index-1)%4,
                                                                sticky="w", pady=3)
            choices.columnconfigure((index-1)%4, weight=1)
            win.bind(str(index), lambda event, k=key: mark(k))
        ttk.Button(choices, text="0 清除", command=lambda: mark("")).grid(row=1, column=3, sticky="w")
        win.bind("0", lambda event: mark(""))
        for name, shortcut, command in (
                ("← 上一帧", "<Left>", lambda: show(pos-1)),
                ("下一帧 →", "<Right>", lambda: show(pos+1)),
                ("下一未标 N", "n", next_missing),
                ("下一候选 P", "p", next_panel)):
            ttk.Button(nav, text=name, command=command).pack(side="left", padx=(0, 6))
            win.bind(shortcut, lambda event, action=command: action())
        ttk.Label(nav, textvariable=status).pack(side="left")
        ttk.Button(nav, text="完成", command=win.quit).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", win.quit)
        show(pos)
        if smoke:
            start = pos
            show(start+1)
            assert pos == min(start+1, len(entries)-1)
            show(start)
            next_missing()
            assert entries[pos]["file"] not in state or all(e["file"] in state for e in entries)
            mark("self")
            assert labels == state and not win.winfo_ismapped()
            return
        win.deiconify()
        win.mainloop()
    finally:
        win.destroy()
