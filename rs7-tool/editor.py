"""Local macro editor. Recording uses only events delivered to the focused canvas."""
from dataclasses import replace
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from keyboard_rs7 import KEYS, MODES, encode, pack_actions, unpack_actions

BG, ROW, CHIP, BLACK = "#fafbfc", "#f0f1f3", "#e3e5e8", "#101114"
NAMES = {k: ch.upper() for ch, (k, shift) in KEYS.items() if not shift}
NAMES.update({40:"Enter", 41:"Esc", 42:"Backspace", 43:"Tab", 44:"Space", 57:"Caps Lock",
              73:"Insert", 74:"Home", 75:"Page Up", 76:"Delete", 77:"End", 78:"Page Down",
              79:"Right", 80:"Left", 81:"Down", 82:"Up", 224:"Left Ctrl", 225:"Left Shift",
              226:"Left Alt", 227:"Left Win", 228:"Right Ctrl", 229:"Right Shift",
              230:"Right Alt", 231:"Right Win"})
NAMES.update({58+i: f"F{i+1}" for i in range(12)})
# Windows virtual keys identify the physical key regardless of Shift.
VK = {ord(ch.upper()): code for ch, (code, shifted) in KEYS.items()
      if not shifted and ch.isalnum()}
VK.update(dict(zip([189,187,219,221,220,186,222,192,188,190,191],
                   [45,46,47,48,49,51,52,53,54,55,56])))
VK.update({13:40, 27:41, 8:42, 9:43, 32:44, 20:57, 45:73, 36:74, 33:75,
           46:76, 35:77, 34:78, 39:79, 37:80, 40:81, 38:82, 16:225, 17:224, 18:226})
VK.update({112+i:58+i for i in range(12)})
MOD_KEYS = {"Shift_L":225, "Shift_R":229, "Control_L":224, "Control_R":228,
            "Alt_L":226, "Alt_R":230}


def button(parent, text, command, color=CHIP, fg=BLACK):
    b = tk.Button(parent, text=text, command=command, bg=color, fg=fg, relief="flat",
                  bd=0, padx=10, pady=5, activebackground="#d2daf4", cursor="hand2")
    b.pack(side="left", padx=3)
    return b


class Editor(tk.Frame):
    def __init__(self, app, actions):
        super().__init__(app.workspace)
        self.app, self.index = app, app.index
        self.original = list(actions)
        self.before = app.state
        self.limit = self.before.action_limit(self.index)
        self.scale = app.scale
        self.pitch = round(59*self.scale)
        self.recording = False
        self.drag = None
        self.configure(bg=BG, padx=app.px(16), pady=app.px(17))
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", pady=(0, 12))
        button(bar, "×", self.close, BG)
        tk.Label(bar, text=f"M{self.index+1}", font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG).pack(side="left")
        tools = tk.Frame(bar, bg=BG)
        tools.pack(side="right")
        self.rec = button(tools, "▷ 开始录制", self.record)
        self.controls = [
            button(tools, "文字生成", self.generate, "#e6e8ff", "#4244a6"),
            button(tools, "复制", self.copy),
            button(tools, "清空", lambda: self.load([])),
            button(tools, "重置", self.reset),
            button(tools, "保存", self.save, BLACK, "white")]
        for b, hint in zip(self.controls, [
                "把英文、数字和符号转换为按键动作，替换当前草稿。",
                "将这份草稿和启动方式复制到另一个位置，保存前会再次确认。",
                "清空当前草稿。点击保存才会改动键盘。",
                "放弃本次编辑，恢复打开时的动作和启动方式。",
                "将动作和启动方式写入键盘，随后读回核对。"]):
            app.tips.attach(b, hint)
        modebar = tk.Frame(self, bg=ROW, padx=12, pady=9)
        modebar.pack(fill="x")
        tk.Label(modebar, text="启动方式     执行", bg=ROW).pack(side="left")
        self.count = tk.StringVar()
        self.repeat = ttk.Spinbox(modebar, from_=1, to=255, width=5, justify="center",
                                  textvariable=self.count)
        self.repeat.pack(side="left", padx=8)
        tk.Label(modebar, text="次，", bg=ROW).pack(side="left")
        self.mode = ttk.Combobox(modebar, values=MODES, state="readonly", width=20)
        self.mode.pack(side="left", padx=8)
        self.add = button(modebar, "＋ 添加按键", self.append)
        self.controls.append(self.add)
        defaults = tk.Frame(self, bg=BG)
        defaults.pack(fill="x", pady=(10, 0))
        tk.Label(defaults, text="文字生成间隔", bg=BG, fg="#656b76").pack(side="left")
        interval = ttk.Spinbox(defaults, from_=1, to=254, width=5, justify="center",
                               textvariable=app.delay)
        interval.pack(side="left", padx=6)
        tk.Label(defaults, text="ms", bg=BG, fg="#656b76").pack(side="left")
        app.tips.attach(interval, "仅用于下次文字生成。各行已有的等待时间不会改变。")
        self.controls.append(interval)
        ttk.Separator(defaults, orient="vertical").pack(side="left", fill="y", padx=14)
        self.all_rows = tk.BooleanVar(self)
        self.select_all = tk.Checkbutton(defaults, text="全选", variable=self.all_rows,
                                         bg=BG, activebackground=BG, command=self.toggle_all)
        self.select_all.pack(side="left")
        self.batch_delay = tk.StringVar(self, app.delay.get())
        self.batch_input = ttk.Spinbox(defaults, from_=0, to=65278, width=7, justify="center",
                                       textvariable=self.batch_delay)
        self.batch_input.pack(side="left", padx=6)
        tk.Label(defaults, text="ms", bg=BG, fg="#656b76").pack(side="left", padx=(0, 5))
        self.apply_button = button(defaults, "应用间隔", self.apply_delay, BLACK, "white")
        self.selection_info = tk.Label(defaults, bg=BG, fg="#656b76")
        self.selection_info.pack(side="left", padx=5)
        app.tips.attach(self.select_all, "选中当前指令的全部动作，包含最后一行。也可以单独勾选每行。")
        app.tips.attach(self.apply_button, "只修改已选行的等待时间。点击右上角「保存」后才会写入键盘。")
        foot = tk.Frame(self, bg=BG)
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        self.info = tk.Label(foot, bg=BG, fg="#485d78")
        self.info.pack(side="left")
        self.hint = tk.Label(foot, bg=BG, fg="#485d78", text="拖动左侧手柄排序   ·   点击键名换键")
        self.hint.pack(side="right")
        box = tk.Frame(self, bg=BG)
        box.pack(fill="both", expand=True, pady=(10, 0))
        self.canvas = c = tk.Canvas(box, bg=BG, highlightthickness=0, takefocus=True,
                                    width=round(680*self.scale), height=round(445*self.scale))
        scroll = ttk.Scrollbar(box, orient="vertical", command=c.yview)
        scroll.pack(side="right", fill="y")
        c.configure(yscrollcommand=scroll.set)
        c.pack(side="left", fill="both", expand=True)
        c.bind("<Configure>", lambda _: self.draw())
        c.bind("<ButtonPress-1>", self.click)
        c.bind("<B1-Motion>", self.move)
        c.bind("<ButtonRelease-1>", self.drop)
        c.bind("<KeyPress>", lambda e: self.key(e, True))
        c.bind("<KeyRelease>", lambda e: self.key(e, False))
        c.bind("<FocusOut>", self.stop)
        c.bind("<MouseWheel>", self.wheel)
        self.reset()

    def reset(self):
        mode, times = self.before.modes[self.index]
        self.mode.set(MODES[mode-1] if 1 <= mode <= len(MODES) else f"原模式 {mode}")
        self.count.set(str(times))
        self.load(self.original)

    def load(self, actions):
        self.items = list(actions)
        self.selected = [tk.BooleanVar(self) for _ in self.items]
        self.delays = [tk.StringVar(self, str(delay)) for _, delay in actions]
        self.canvas.yview_moveto(0)
        self.draw()

    def toggle_all(self):
        for choice in self.selected:
            choice.set(self.all_rows.get())
        self.sync_selection()

    def sync_selection(self):
        count = sum(v.get() for v in self.selected)
        self.all_rows.set(bool(count) and count == len(self.selected))
        enabled = bool(self.selected) and not self.recording
        self.select_all.config(state="normal" if enabled else "disabled")
        self.batch_input.config(state="normal" if enabled else "disabled")
        self.apply_button.config(state="normal" if count and enabled else "disabled")
        self.selection_info.config(text=f"已选 {count} 行" if count else "")

    def apply_delay(self):
        try:
            delay = int(self.batch_delay.get())
        except ValueError:
            return self.warn("请填写整数毫秒数。")
        if not 0 <= delay <= 65278 or delay % 256 == 255:
            return self.warn("请填写 0～65278 之间的整数。键盘无法保存 255、511 等数值，请换一个邻近值。")
        count = 0
        for choice, value in zip(self.selected, self.delays):
            if choice.get():
                value.set(str(delay))
                count += 1
        self.selection_info.config(text=f"已修改 {count} 行")

    def wheel(self, event):
        if not isinstance(event.widget, ttk.Combobox):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def draw(self):
        self.sync_selection()
        c = self.canvas
        c.delete("all")
        for child in c.winfo_children():
            child.destroy()
        s, w, p = self.scale, c.winfo_width(), self.pitch
        self.info.config(text=f"{len(self.items)} / {self.limit} 个动作    ·    {len(self.items)*7} 字节")
        c.configure(scrollregion=(0, 0, w, len(self.items)*p), yscrollincrement=max(1,p//2))
        if not self.items:
            c.create_text(w/2, max(60,c.winfo_height()/2), fill="#627087",
                          text="请按下要录制的键" if self.recording else "点击「开始录制」「文字生成」或「添加按键」开始编辑")
        for i in range(len(self.items)):
            self.draw_row(i)

    def draw_row(self, i):
        c, s = self.canvas, self.scale
        y, w = (i+.5)*self.pitch, c.winfo_width()
        key, _ = self.items[i]

        def pill(x1, x2, height, color, text="", fg=BLACK):
            r = 5*s
            a, b = x1*s, x2*s
            t, u = y-height*s/2, y+height*s/2
            c.create_polygon(a+r,t,b-r,t,b,t,b,t+r,b,u-r,b,u,b-r,u,a+r,u,a,u,a,u-r,a,t+r,a,t,
                             smooth=True, fill=color)
            if text:
                c.create_text((a+b)/2, y, text=text, fill=fg)

        pill(1, w/s-3, 46, ROW)
        for x in (18, 23):
            for off in (-6, 0, 6):
                c.create_oval(x*s-1,y+off*s-1,x*s+1,y+off*s+1,fill="#969ba5",outline="")
        pill(38, 159, 30, CHIP, NAMES.get(abs(key), f"HID {abs(key)}"))
        for x, down, name in [(172, True, "↓  按下"), (246, False, "↑  抬起")]:
            selected = (key > 0) == down
            pill(x, x+73, 30, BLACK if selected else CHIP, name, "white" if selected else "#60646d")
        spin = ttk.Spinbox(c, from_=0, to=65278, textvariable=self.delays[i],
                           width=7, justify="center", state="disabled" if self.recording else "normal")
        spin.bind("<MouseWheel>", self.wheel)
        c.create_window(390*s, y, window=spin, width=108*s, height=30*s)
        c.create_text(466*s, y, text="ms", fill="#586070")
        check = tk.Checkbutton(c, variable=self.selected[i], command=self.sync_selection,
                               bg=ROW, activebackground=ROW, highlightthickness=0,
                               state="disabled" if self.recording else "normal")
        check.bind("<MouseWheel>", self.wheel)
        c.create_window(510*s, y, window=check)
        c.create_text(w-35*s, y, text="删除", fill="#5a626c")

    def row_at(self, event):
        return int(self.canvas.canvasy(event.y)//self.pitch)

    def click(self, event):
        if self.recording:
            return
        i = self.row_at(event)
        if not 0 <= i < len(self.items):
            return
        x = event.x/self.scale
        k, d = self.items[i]
        if x < 38:
            self.drag = i
            self.canvas.config(cursor="fleur")
        elif x < 160:
            self.pick(i)
        elif 172 <= x < 320:
            self.items[i] = (abs(k) if x < 246 else -abs(k), d)
            self.draw()
        elif x > self.canvas.winfo_width()/self.scale-65:
            self.items.pop(i)
            self.delays.pop(i)
            self.selected.pop(i)
            self.draw()

    def move(self, event):
        if self.drag is None:
            return
        c = self.canvas
        if event.y < 10 or event.y > c.winfo_height()-10:
            c.yview_scroll(-1 if event.y < 10 else 1, "units")
        c.delete("mark")
        i = max(0, min(self.row_at(event), len(self.items)-1))
        y = (i + int(i > self.drag))*self.pitch
        c.create_line(0,y,c.winfo_width(),y,fill="#5264de",width=3,tags="mark")

    def drop(self, event):
        if self.drag is not None:
            i = max(0, min(self.row_at(event), len(self.items)-1))
            for seq in (self.items, self.delays, self.selected):
                seq.insert(i, seq.pop(self.drag))
            self.drag = None
            self.canvas.config(cursor="")
            self.draw()

    def pick(self, i):
        menu = tk.Menu(self, tearoff=False)
        def choose(code):
            key, delay = self.items[i]
            self.items[i] = (code if key > 0 else -code, delay)
            self.draw()
        for title, lo, hi in [("字母",4,29),("数字",30,39),("常用键与符号",40,57),
                              ("F1 – F12",58,69),("导航键",73,82),("修饰键",224,231)]:
            group = tk.Menu(menu, tearoff=False)
            for code in range(lo, hi+1):
                if code in NAMES:
                    group.add_command(label=NAMES[code], command=lambda k=code: choose(k))
            menu.add_cascade(label=title, menu=group)
        try:
            menu.tk_popup(*self.winfo_pointerxy())
        finally:
            menu.grab_release()
            menu.destroy()

    def append(self):
        if len(self.items) >= self.limit:
            return self.warn("当前位置已满。请先删除一些动作。")
        held = {}
        for key, _ in self.items:
            if key > 0:
                held[key] = True
            else:
                held.pop(-key, None)
        self.items.append((-next(reversed(held)) if held else 4, 32))
        self.delays.append(tk.StringVar(self, "32"))
        self.selected.append(tk.BooleanVar(self))
        self.draw()
        self.canvas.yview_moveto(1)

    def warn(self, text):
        messagebox.showwarning("请检查快捷指令", text, parent=self)

    def generate(self):
        text = simpledialog.askstring("文字生成", "输入英文、数字或半角符号，确认后替换当前草稿。\n请勿输入密码。", parent=self)
        if text is None:
            return
        try:
            try:
                delay = int(self.app.delay.get())
            except ValueError:
                raise ValueError("请先在主窗口设置有效的动作间隔。") from None
            actions = unpack_actions(encode(text, delay))
            if len(actions) > self.limit:
                raise ValueError("剩余空间不足，请缩短文字。")
            self.load(actions)
        except ValueError as exc:
            self.warn(str(exc))

    def record(self):
        if self.recording:
            return self.stop()
        if self.items and not messagebox.askyesno("开始录制", "录制会替换草稿，保存后才改动键盘。继续吗？", parent=self):
            return
        self.recording = True
        self.held = set()
        self.last = None
        self.rec.config(text="■ 停止录制", bg="#c33737", fg="white")
        self.hint.config(text="仅录制本窗口内的按键，切换窗口自动停止", fg="#b1342e")
        for b in self.controls + [self.repeat, self.mode]:
            b.config(state="disabled")
        self.load([])
        self.canvas.focus_set()

    def push(self, key):
        now = time.monotonic()
        if self.last is not None:
            delay = min(65278, max(1, round((now-self.last)*1000)))
            self.delays[-1].set(str(delay - int(delay % 256 == 255)))
        self.last = now
        self.items.append((key, 0))
        self.delays.append(tk.StringVar(self, "0"))
        self.selected.append(tk.BooleanVar(self))
        if len(self.items) == 1:
            self.canvas.delete("all")
        self.draw_row(len(self.items)-1)
        self.canvas.config(scrollregion=(0,0,self.canvas.winfo_width(),len(self.items)*self.pitch))
        self.canvas.yview_moveto(1)
        self.info.config(text=f"录制中    {len(self.items)} / {self.limit} 个动作")

    def key(self, event, down):
        if not self.recording:
            return
        code = MOD_KEYS.get(event.keysym, VK.get(event.keycode))
        if code is None:
            self.hint.config(text="这个键暂不支持，已跳过。")
        elif down and code not in self.held:
            if len(self.items) + len(self.held) + 2 > self.limit:
                self.stop()
                self.warn("已达到容量上限，录制已停止。")
            else:
                self.held.add(code)
                self.push(code)
        elif not down and code in self.held:
            self.held.remove(code)
            self.push(-code)
        return "break"

    def stop(self, event=None):
        if not self.recording:
            return
        self.recording = False
        for code in sorted(self.held):
            self.push(-code)
        self.rec.config(text="▷ 开始录制", bg=CHIP, fg=BLACK)
        self.hint.config(text="拖动左侧手柄排序   ·   点击键名换键", fg="#485d78")
        for b in self.controls + [self.repeat]:
            b.config(state="normal")
        self.mode.config(state="readonly")
        self.draw()

    def result(self, target):
        try:
            delays = [int(v.get()) for v in self.delays]
            times = int(self.count.get())
        except ValueError:
            raise ValueError("请用整数填写执行次数和间隔。") from None
        if not 1 <= times <= 255 or self.mode.current() < 0:
            raise ValueError("请选择启动方式，并将执行次数设为 1～255。")
        data = pack_actions([(k, delay) for (k, _), delay in zip(self.items, delays)])
        modes = list(self.before.modes)
        modes[target] = bytes([self.mode.current()+1, times])
        return replace(self.before.edit(target, data), modes=tuple(modes))

    def copy(self):
        if not self.items:
            return self.warn("当前没有可以复制的动作。")
        count = self.before.count
        if count == 1:
            return self.warn("键盘只有一个位置，无法复制到其他位置。")
        target = simpledialog.askinteger("复制到其他位置", f"输入目标编号 1～{count}。只会写入目标位置，原位置不变。",
                                         parent=self, minvalue=1, maxvalue=count)
        if target is not None:
            if target-1 == self.index:
                return self.warn("请选择其他位置。")
            self.save(target-1)

    def save(self, target=None):
        if target is None:
            target = self.index
        try:
            new = self.result(target)
        except ValueError as exc:
            return self.warn(str(exc))
        if new == self.before:
            return messagebox.showinfo("保存", "键盘已经是这个设置。", parent=self)
        msg = (f"将覆盖 M{target+1}，共 {len(self.items)} 个动作。\n"
               f"执行 {self.count.get()} 次，{self.mode.get()}。") if self.items else f"将清空 M{target+1}。"
        if target != self.index:
            msg += f"\nM{self.index+1} 不会更改，复制后关闭当前草稿。"
        if not messagebox.askyesno("保存到键盘", msg+"\n确认写入吗？", default="no", parent=self):
            return
        self.app.drop_editor()
        self.app.run(lambda: self.app.device.apply(self.before, new), f"M{target+1} 已保存，已读回核对两次。", True)

    def close(self):
        self.stop()
        try:
            dirty = ([k for k, _ in self.items] != [k for k, _ in self.original] or self.result(self.index).modes != self.before.modes
                     or any(int(v.get()) != d for v, (_, d) in zip(self.delays, self.original)))
        except ValueError:
            dirty = True
        if dirty and not messagebox.askyesno("关闭编辑器", "放弃未保存的修改吗？", parent=self):
            return False
        self.app.drop_editor()
        return True
