"""Desktop entry point for local video annotation and offline evaluation."""
from pathlib import Path
from queue import Queue, Empty
import re
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


MODES = {"标准模拟": "standard", "险境模拟": "danger", "终极模拟": "ultimate"}
NAMES = dict(other="其他画面", peer="队友决策", self="本人待选", selected="本人已选",
             confirm="确认提示", rack="装备栏可见")


def options(fields):
    if not fields["video"]:
        raise ValueError("请先选择本地录像")
    try:
        crop = tuple(map(int, re.split(r"[,，\s]+", fields["crop"]))) if fields["crop"] else None
        opts = dict(start=float(fields["start"] or 0), end=float(fields["end"]) if fields["end"] else None,
                    fps=float(fields["fps"]), crop=crop)
    except ValueError:
        raise ValueError("请检查起止秒数、采样率和裁切坐标") from None
    if crop and len(crop) != 4:
        raise ValueError("裁切需填写原图的左、上、宽、高四个整数")
    return dict(opts, creator=fields["creator"], match=fields["match"], mode=MODES[fields["mode"]])


def summary(result):
    missing = "、".join(NAMES[c] for c in result["missing"]) or "无"
    evaluation = (f"独立测试 {result['heldOutFrames']} 帧" if result["heldOutFrames"]
                  else "未选独立测试，泛化能力尚未验证")
    stats = result.get("evaluation")
    if stats:
        peer = stats["byClass"]["peer"]["samples"]
        error = f"{stats['peerAsActive']}/{peer}" if peer else "缺少队友样本"
        evaluation += f"（{stats['matches']} 局），无法判断 {stats['unknown']} 帧，队友误判为本人操作 {error}"
    return (f"已保存模型 {result['name']}   ·   训练 {sum(result['counts'].values())} 帧   ·   {evaluation}\n"
            f"训练未覆盖类别　{missing}")


def review(name):
    # The editor owns its own Tk main loop. Keep it off the launcher's Tcl interpreter.
    script = Path(__file__).with_name("ark_supply_video.py")
    child = subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8", str(script), "review", name],
                           capture_output=True, encoding="utf8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if child.returncode:
        raise ValueError("无法完成复核，请检查该批次的图片和标注是否完整")
    return f"已结束 {name} 的复核，修改会在标注时自动保存"


class Window:
    def __init__(self, root, api, *, smoke=False):
        self.root, self.api = root, api
        self.busy = False
        self.results = Queue()
        self.buttons = []
        self.values = {}
        self.dense = tk.BooleanVar(root)
        self.status = tk.StringVar(root, "选择录像后导入，或在复核与训练中打开已有批次。")
        root.title("Ark-Auto · 录像识别训练")
        root.protocol("WM_DELETE_WINDOW", self.close)
        pane = ttk.Frame(root, padding=16)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text="道具补给识别训练", font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        ttk.Label(pane, text="只使用已获训练授权的本地录像。模型仅用于离线识别，不能接管游戏或证明装备到账。").pack(
            anchor="w", pady=(4, 12))
        self.tabs = ttk.Notebook(pane)
        self.tabs.pack(fill="both", expand=True)
        self.ingest, self.fit = (ttk.Frame(self.tabs, padding=14) for _ in range(2))
        self.tabs.add(self.ingest, text="  导入录像  ")
        self.tabs.add(self.fit, text="  复核与训练  ")
        self.import_panel()
        self.training_panel()
        self.progress = ttk.Progressbar(pane, mode="indeterminate")
        self.progress.pack(fill="x", pady=(14, 6))
        ttk.Label(pane, textvariable=self.status, wraplength=640, justify="left").pack(anchor="w")
        if not smoke:
            self.refresh()

    def button(self, parent, title, action):
        btn = ttk.Button(parent, text=title, command=action)
        self.buttons.append(btn)
        return btn

    def field(self, parent, row, column, name, label, initial="", *, span=1):
        self.values[name] = var = tk.StringVar(self.root, initial)
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=(0,8))
        box = ttk.Entry(parent, textvariable=var, width=21)
        box.grid(row=row, column=column+1, columnspan=span, sticky="ew", pady=6, padx=(0,8))
        return box

    def choose(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择已获训练授权的本地录像",
                                          filetypes=[("本地录像","*.mp4 *.mov *.m4v *.avi *.mkv *.webm")])
        if path:
            self.values["video"].set(path)

    def import_panel(self):
        p = self.ingest
        p.columnconfigure((1,3), weight=1)
        self.field(p,0,0,"video","本地录像",span=3).configure(state="readonly")
        self.button(p,"选择录像",self.choose).grid(row=0,column=4)
        self.field(p,1,0,"name","新批次名")
        self.values["mode"] = mode = tk.StringVar(self.root, "标准模拟")
        ttk.Label(p,text="模拟模式").grid(row=1,column=2,sticky="w")
        ttk.Combobox(p,values=list(MODES),state="readonly",textvariable=mode,width=18).grid(
            row=1,column=3,sticky="ew",padx=(0,8))
        self.field(p,2,0,"creator","录制者代号")
        self.field(p,2,2,"match","匿名局号")
        ttk.Label(p,text="用字母、数字、短横线或下划线。同一录制者沿用代号，同局不同视角或片段共用局号。").grid(
            row=3,column=0,columnspan=5,sticky="w",pady=(0,10))
        self.field(p,4,0,"start","开始秒数","0")
        self.field(p,4,2,"end","结束秒数")
        ttk.Label(p,text="留空到结尾").grid(row=4,column=4)
        self.field(p,5,0,"fps","每秒采样数","2")
        ttk.Checkbutton(p,text="密采，保留区间内每次采样",variable=self.dense).grid(
            row=5,column=2,columnspan=3,sticky="w")
        self.field(p,6,0,"crop","原图裁切",span=3)
        ttk.Label(p,text="裁切可留空。按左、上、宽、高输入原图像素，例如 0 0 1920 1080。请保留完整的 16∶9 游戏画面。").grid(
            row=7,column=0,columnspan=5,sticky="w")
        self.button(p,"导入并提取画面",self.scan).grid(row=8,column=0,columnspan=5,sticky="e",pady=(14,0))

    def training_panel(self):
        p = self.fit
        p.columnconfigure((0,1), weight=1)
        p.rowconfigure(3,weight=1)
        bar = ttk.Frame(p)
        bar.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,12))
        self.chosen = ttk.Combobox(bar,width=30,state="readonly")
        self.chosen.pack(side="left",expand=True,fill="x")
        self.button(bar,"逐帧复核",self.edit).pack(side="left",padx=8)
        self.button(bar,"刷新",self.refresh).pack(side="left")
        ttk.Label(p,text="先标注其他画面，再标注队友决策或本人待选。各模式分开训练，点击批次可多选或取消。").grid(
            row=1,column=0,columnspan=2,sticky="w",pady=(0,8))
        self.groups = []
        for i,title in enumerate(("训练批次","独立测试批次（可空）")):
            ttk.Label(p,text=title).grid(row=2,column=i,sticky="w")
            group = tk.Listbox(p,exportselection=False,selectmode="multiple",height=7,width=35)
            group.grid(row=3,column=i,sticky="nsew",pady=6,padx=(0,8))
            self.groups.append(group)
        ttk.Label(p,text="测试需使用不同的录制者、对局及源录像。留空只拟合模型，不评估泛化能力。").grid(
            row=4,column=0,columnspan=2,sticky="w")
        bar = ttk.Frame(p)
        bar.grid(row=5,column=0,columnspan=2,sticky="ew",pady=(12,0))
        bar.columnconfigure(1,weight=1)
        self.field(bar,0,0,"model","新模型名")
        self.button(bar,"开始离线训练",self.train).grid(row=0,column=2)

    def refresh(self, preferred=""):
        try:
            base = self.api.folder_for("sets", "preview").parent
            names = []
            if base.exists():
                for p in base.iterdir():
                    if p.name.startswith("."):
                        continue
                    try:
                        if self.api.folder_for("sets",p.name).is_dir():
                            names.append(p.name)
                    except (ValueError, OSError):
                        continue
            self.populate(sorted(names), preferred or self.chosen.get())
        except (OSError, ValueError):
            self.status.set("无法读取批次目录，请检查本地录像数据。")

    def populate(self, names, preferred):
        self.chosen.configure(values=names)
        self.chosen.set(preferred if preferred in names else names[0] if names else "")
        for group in self.groups:
            selected = {group.get(i) for i in group.curselection()}
            group.delete(0,"end")
            for name in names:
                group.insert("end",name)
                if name in selected:
                    group.selection_set("end")

    def scan(self):
        fields = {k:v.get().strip() for k,v in self.values.items()}
        dense = self.dense.get()
        def run():
            params = options(fields)
            name = self.api.identifier(fields["name"])
            info = self.api.scan(name, fields["video"], dense=dense, **params)
            return (f"已导入 {name}，保留 {info['saved']} 帧。请逐帧复核，候选提示不算标注。", name)
        self.launch("正在读取录像和提取画面…",run)

    def edit(self):
        name = self.chosen.get()
        if name:
            self.launch("请在复核窗口标注，完成后关闭该窗口。",lambda: (review(name),None))
        else:
            self.status.set("请先导入录像并选择复核批次。")

    def train(self):
        train, test = [[g.get(i) for i in g.curselection()] for g in self.groups]
        name = self.values["model"].get().strip()
        if not train or set(train) & set(test) or not name:
            self.status.set("请填写新模型名并选择训练批次。训练与测试批次不能重复。")
            return
        self.launch("正在提取视觉特征并训练…",lambda: (summary(self.api.train(name,train,test)),None))

    def launch(self, text, work):
        if self.busy:
            return
        self.busy = True
        self.status.set(text)
        for button in self.buttons:
            button.state(["disabled"])
        self.progress.start(30)
        def worker():
            try:
                result = work()
            except ValueError as exc:
                result = (str(exc)[:160],None)
            except Exception:
                result = ("处理失败，请检查文件、批次完整性和可用空间。",None)
            self.results.put(result)
        Thread(target=worker).start()
        self.root.after(60,self.poll)

    def poll(self):
        try:
            text, imported = self.results.get_nowait()
        except Empty:
            self.root.after(60,self.poll)
            return
        self.busy = False
        self.progress.stop()
        for button in self.buttons:
            button.state(["!disabled"])
        self.status.set(text)
        if imported:
            self.refresh(imported)
            self.tabs.select(self.fit)

    def close(self):
        if self.busy:
            self.status.set("请在任务完成或关闭复核窗口后退出。")
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    smoke = "--smoke" in sys.argv
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import ark_supply_video as api
    except ImportError:
        if smoke:
            raise
        messagebox.showerror("无法启动","请检查项目的 vision-env 环境是否包含 OpenCV 与 NumPy。",parent=root)
        root.destroy()
        return 1
    api.cv2.setNumThreads(1)
    app = Window(root,api,smoke=smoke)
    if smoke:
        app.populate(["set1","set2"],"set2")
        assert app.chosen.get()=="set2" and not root.winfo_ismapped()
        app.launch("自检",lambda: ("完成",None))
        app.launch("重复",lambda: ("重复",None))
        def check():
            if app.busy:
                root.after(20,check)
            else:
                root.quit()
        root.after(20,check)
        root.mainloop()
        assert app.status.get()=="完成" and not root.winfo_ismapped()
        root.destroy()
        print("PASS hidden window")
    else:
        root.deiconify()
        root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
