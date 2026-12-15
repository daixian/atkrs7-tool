"""Chinese desktop interface for RS7 Tool."""
import queue
import threading
import tkinter as tk
from dataclasses import replace
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from keyboard_rs7 import Keyboard, MODELS, backup, restore, unpack_actions
from editor import Editor

BG, WHITE, INK, MUTED, BLUE = "#e8eaee", "#fafbfc", "#17191d", "#686f7b", "#3c4864"
GREEN, RED = "#087457", "#b1342e"

TIPS = {
    "备份到电脑": "把上次读取的全部指令和休眠时间保存为 .rs7 文件。\n不含按键绑定和灯光。文件未加密，请妥善保管。",
    "从备份恢复": "选择自己的 .rs7 文件。确认后将覆盖全部指令和休眠时间。\n不会更改按键绑定和灯光。建议先备份当前设置。",
    "重新连接": "重新读取键盘里的指令和休眠时间。在 ATK HUB 修改后，先点这里刷新再备份。",
    "保存休眠时间": "只保存休眠时间，不会改动快捷指令。可填 1～255 分钟，填 0 表示永不休眠。",
}


class Tooltip:
    def __init__(self, root):
        self.root = root
        self.timer = self.popup = None
        for event in ("<Unmap>", "<FocusOut>", "<KeyPress>", "<ButtonPress>"):
            root.bind(event, self.hide, add="+")

    def attach(self, widget, text):
        widget.bind("<Enter>", lambda _: self.schedule(widget, text), add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def schedule(self, widget, text):
        self.hide()
        self.timer = self.root.after(450, self.show, widget, text)

    def hide(self, event=None):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.popup is not None:
            popup, self.popup = self.popup, None
            popup.destroy()

    def show(self, widget, text):
        self.timer = None
        if not widget.winfo_exists() or not widget.winfo_viewable():
            return
        parent = widget.winfo_toplevel()
        tip = self.popup = tk.Toplevel(parent)
        tip.withdraw()
        tip.overrideredirect(True)
        tip.transient(parent)
        tk.Label(tip, text=text, bg=INK, fg=WHITE, padx=12, pady=8,
                 justify="left", wraplength=int(self.root.winfo_width() * .58)).pack()
        tip.update_idletasks()
        left, top = parent.winfo_rootx(), parent.winfo_rooty()
        right = left + parent.winfo_width()
        x = max(left, min(widget.winfo_rootx(), right - tip.winfo_reqwidth()))
        y = widget.winfo_rooty() - tip.winfo_reqheight() - 6
        if y < top:
            y = widget.winfo_rooty() + widget.winfo_height() + 6
        tip.geometry(f"+{x}+{y}")
        tip.deiconify()


def duration(value):
    return f"{value} 分钟" if value else "永不休眠"



def rounded(c, x, y, w, h, r, color):
    a, b = x+w, y+h
    c.create_polygon(x+r,y,a-r,y,a,y,a,y+r,a,b-r,a,b,a-r,b,x+r,b,x,b,x,b-r,x,y+r,x,y,
                     smooth=True, fill=color, outline="")


class Choice(tk.Canvas):
    """A keyboard-accessible choice in the sidebar, slot list or timer strip."""
    def __init__(self, parent, app, text, command, kind="tab"):
        self.app, self.text, self.command, self.kind = app, text, command, kind
        self.active = self.hover = self.disabled = False
        self.note = ""
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, takefocus=1,
                         width=app.px({"tab":144, "slot":182, "preset":84}[kind]),
                         height=app.px(39 if kind != "preset" else 33), cursor="hand2")
        self.bind("<Configure>", self.paint)
        self.bind("<Enter>", lambda _: self.highlight(True))
        self.bind("<Leave>", lambda _: self.highlight(False))
        self.bind("<FocusIn>", self.paint)
        self.bind("<FocusOut>", self.paint)
        for event in ("<Button-1>", "<Return>", "<space>"):
            self.bind(event, lambda _: self.invoke())

    def highlight(self, on):
        self.hover = on
        self.paint()

    def invoke(self):
        if not self.disabled and not self.app.busy:
            self.app.tips.hide()
            self.command()

    def paint(self, event=None):
        self.delete("all")
        w, h, p = self.winfo_width(), self.winfo_height(), self.app.px
        if w <= 1:
            return
        y = h/2
        bg = self["bg"]
        fg = "#9296a0" if self.disabled else INK
        if self.active:
            bg = {"tab":"#d8dade", "slot":"#e9ebee", "preset":INK}[self.kind]
            if self.kind == "preset":
                fg = WHITE
        elif self.hover and not self.disabled:
            bg = "#dfe2e7" if self.kind == "tab" else "#eff1f4"
        rounded(self, 0, 0, w, h, p(7), bg)
        if self.tk.call("focus") == str(self):
            self.create_rectangle(2,2,w-2,h-2,outline="#69748a",dash=(3,2))
        font = ("Microsoft YaHei UI", 10, "bold" if self.active else "normal")
        if self.kind == "preset":
            self.create_text(w/2, y, text=self.text, fill=fg, font=font)
            return
        if self.kind == "tab":
            x = p(20)
            if self.text == "快捷指令":
                rounded(self,x-p(9),y-p(7),p(18),p(14),p(3),fg)
                rounded(self,x-p(8),y-p(6),p(16),p(12),p(2),bg)
                self.create_line(x-p(5),y-p(3),x-p(2),y,x-p(5),y+p(3),fill=fg,width=p(1.3))
                self.create_line(x,y+p(3),x+p(5),y+p(3),fill=fg,width=p(1.3))
            else:
                for dx,dy,r,color in [(0,0,8,fg),(0,0,6.5,bg),(4,-4,7,bg)]:
                    self.create_oval(x+p(dx-r),y+p(dy-r),x+p(dx+r),y+p(dy+r),fill=color,outline="")
                self.create_text(x+p(5),y-p(4),text="✦",fill=fg)
        else:
            if self.active:
                rounded(self, 0, y-p(8), p(3), p(16), 2, INK)
            self.create_text(w-p(14), y, anchor="e", text=self.note, fill=MUTED,
                             font=("Microsoft YaHei UI",9))
        self.create_text(p(39 if self.kind=="tab" else 14), y, anchor="w",
                         text=self.text, fill=fg, font=font)


class App:
    def __init__(self, root):
        self.root = root
        self.state = self.device = self.editor = self.index = None
        self.busy = False
        self.scale = root.winfo_fpixels("1i")/96
        p = self.px
        root.title("RS7 助手")
        root.configure(bg=BG)
        root.option_add("*Font", "{Microsoft YaHei UI} 10")
        root.geometry(f"{p(1140)}x{p(692)}")
        root.minsize(p(1020), p(570))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tips = Tooltip(root)
        self.minutes = tk.StringVar()
        self.delay = tk.StringVar(value="32")
        self.actions = []
        top = tk.Frame(root, bg=BG, padx=p(17), pady=p(11))
        top.pack(fill="x")
        logo = tk.Canvas(top, bg=BG, width=p(32), height=p(32), highlightthickness=0)
        logo.pack(side="left")
        rounded(logo,0,0,p(32),p(32),p(8),INK)
        logo.create_line(p(8),p(10),p(15),p(16),p(8),p(22),fill=WHITE,width=p(2))
        logo.create_line(p(17),p(22),p(25),p(22),fill="#ff8451",width=p(2))
        self.label(top,"RS7 助手",13, bold=True).pack(side="left",padx=p(9))
        self.model = self.label(top,"",10,MUTED)
        self.model.pack(side="left")
        self.connect_btn = self.button(top,"重新连接",self.connect)
        self.connect_btn.pack(side="right")
        self.button(top,"使用帮助",self.help).pack(side="right",padx=p(7))
        self.actions.pop()
        self.link = self.label(top,"正在连接",9,MUTED)
        self.link.pack(side="right",padx=p(14))
        foot = tk.Frame(root,bg=BG,padx=p(15),pady=p(7))
        foot.pack(side="bottom",fill="x")
        self.status = self.label(foot,"",9,MUTED)
        self.status.config(wraplength=p(705))
        self.status.pack(side="left")
        self.button(foot,"从备份恢复",self.load).pack(side="right")
        self.button(foot,"备份到电脑",self.export).pack(side="right",padx=p(6))
        body = tk.Frame(root,bg=BG)
        body.pack(fill="both",expand=True,padx=p(7))
        side = tk.Frame(body,bg=BG,padx=p(4))
        side.pack(side="left",fill="y",padx=(0,p(5)))
        self.label(side,"键盘配置",9,MUTED).pack(anchor="w",padx=p(12),pady=p(17))
        self.tabs = []
        for i,name in enumerate(("快捷指令","休眠时间")):
            tab = Choice(side,self,name,lambda i=i:self.show(i))
            tab.pack(fill="x",pady=p(2))
            self.tabs.append(tab)
        self.pages = [tk.Frame(body,bg=BG),tk.Frame(body,bg=WHITE)]
        listing = tk.Frame(self.pages[0],bg=WHITE,padx=p(11),pady=p(13))
        listing.pack(side="left",fill="y",padx=(0,p(3)))
        self.label(listing,"快捷指令列表",12,bold=True).pack(anchor="w",padx=p(10),pady=(p(5),p(15)))
        self.slots = []
        self.free = self.label(listing,"",9,MUTED)
        self.free.pack(side="bottom",anchor="w",padx=p(10))
        self.meter = tk.Canvas(listing,height=p(4),width=p(156),bg=BG,highlightthickness=0)
        self.meter.pack(side="bottom",pady=p(8))
        self.slot_view = tk.Canvas(listing, width=p(182), height=1, bg=WHITE, highlightthickness=0)
        self.slot_bar = ttk.Scrollbar(listing, command=self.slot_view.yview)
        self.slot_view.config(yscrollcommand=self.update_scrollbar, yscrollincrement=p(39)+2*p(2))
        self.slot_view.pack(side="left", fill="y", expand=True)
        self.slot_rows = tk.Frame(self.slot_view, bg=WHITE)
        self.slot_view.create_window(0, 0, anchor="nw", window=self.slot_rows)
        self.slot_rows.bind("<Configure>", lambda _: self.slot_view.config(scrollregion=self.slot_view.bbox("all")))
        self.workspace = tk.Frame(self.pages[0],bg=WHITE)
        self.workspace.pack(fill="both",expand=True)
        self.empty = tk.Canvas(self.workspace,bg=WHITE,highlightthickness=0)
        self.empty.pack(fill="both",expand=True)
        self.empty.bind("<Configure>", self.draw_empty)
        self.build_sleep()
        self.show(0)
        self.refresh()
        root.after(80,self.connect)

    def px(self, value):
        return round(self.scale*value)

    def label(self,parent,text,size=10,fg=INK,bold=False):
        return tk.Label(parent,text=text,bg=parent["bg"],fg=fg,justify="left",
                        font=("Microsoft YaHei UI",size,"bold" if bold else "normal"))

    def button(self,parent,text,fn,primary=False):
        btn = tk.Button(parent,text=text,command=fn,relief="flat",bd=0,
                        bg=INK if primary else "#f9fafb",fg=WHITE if primary else INK,
                        activebackground="#d6d8dd",padx=self.px(13),pady=self.px(5),cursor="hand2")
        self.actions.append(btn)
        if text in TIPS:
            self.tips.attach(btn,TIPS[text])
        return btn

    def draw_empty(self, event=None):
        c,p = self.empty,self.px
        c.delete("all")
        x,y = c.winfo_width()/2,c.winfo_height()/2-p(26)
        for i in range(-5,6):
            a,b = p(26*i),p(26*(5.4-abs(i)*.45))
            c.create_line(x+a,y-b,x+a,y+b,fill="#eff1f4")
            c.create_line(x-b,y+a,x+b,y+a,fill="#eff1f4")
        rounded(c,x-p(125),y+p(37),p(250),p(68),p(9),WHITE)
        for offset,shade in [(7,"#e6e8ed"),(4,"#cdd1d9"),(3,"#f0f1f4"),(0,"#d1d4db")]:
            rounded(c,x-p(31),y-p(28)+p(offset),p(62),p(56),p(11),shade)
        rounded(c,x-p(30),y-p(27),p(60),p(54),p(10),"#ffffff")
        c.create_text(x,y,text="↵",font=("Segoe UI Symbol",22),fill="#818895")
        c.create_text(x,y+p(58),text="请选择快捷指令进行编辑",font=("Microsoft YaHei UI",12,"bold"),fill=INK)
        c.create_text(x,y+p(86),text="支持按键录制和文字生成",font=("Microsoft YaHei UI",10),fill=MUTED)

    def build_sleep(self):
        p = self.px
        page = self.pages[1]
        self.label(page,"休眠时间",14,bold=True).pack(anchor="w",padx=p(30),pady=(p(26),p(6)))
        self.label(page,"设置键盘在没有按键操作时，等待多久再休眠。",10,MUTED).pack(anchor="w",padx=p(30))
        panel = tk.Frame(page,bg="#f0f1f3",padx=p(26),pady=p(24))
        panel.pack(fill="x",padx=p(30),pady=p(25))
        self.label(panel,"键盘当前设置",10,MUTED).pack(anchor="w")
        self.sleep_title = self.label(panel,"—",23,bold=True)
        self.sleep_title.pack(anchor="w",pady=(p(4),p(22)))
        self.label(panel,"快速选择",10,bold=True).pack(anchor="w")
        strip = tk.Frame(panel,bg=panel["bg"])
        strip.pack(anchor="w",pady=(p(9),p(21)))
        self.presets = {}
        for v in (1, 5, 10, 30, 60, 120, 240, 0):
            btn = Choice(strip,self,duration(v),lambda v=v:self.minutes.set(str(v)),"preset")
            btn.pack(side="left",padx=p(2))
            self.tips.attach(btn,"先选择时间，再点「保存休眠时间」写入键盘。")
            self.presets[v] = btn
        line = tk.Frame(panel,bg=panel["bg"])
        line.pack(fill="x")
        self.label(line,"自定义",10,bold=True).pack(side="left")
        self.timer = ttk.Spinbox(line,textvariable=self.minutes,from_=0,to=255,width=6,justify="center")
        self.timer.pack(side="left",padx=p(12),ipady=p(4))
        self.label(line,"分钟    ·    0 表示永不休眠",10,MUTED).pack(side="left")
        self.sleep_save = self.button(line,"保存休眠时间",self.set_sleep,True)
        self.sleep_save.pack(side="right")
        self.pending = self.label(panel,"",9,MUTED)
        self.pending.pack(anchor="w",pady=(p(15),0))
        self.minutes.trace_add("write", self.preview)

    def preview(self,*_):
        try:
            value = int(self.minutes.get())
        except ValueError:
            value = -1
        valid = 0 <= value <= 255
        for v,btn in self.presets.items():
            btn.active = v == value
            btn.disabled = self.busy or not self.state
            btn.paint()
        changed = self.state and value != self.state.sleep
        self.sleep_save.config(state="normal" if valid and changed and not self.busy else "disabled")
        msg = "请填写 0 到 255 之间的整数。"
        if valid:
            msg = f"待保存：{duration(value)}" if changed else "已与键盘同步"
        self.pending.config(text=msg if self.state else "请先连接键盘", fg=MUTED if valid else RED)

    def show(self, index):
        if self.busy:
            return
        if self.editor:
            self.editor.stop()
        self.root.focus_set()
        self.tips.hide()
        for i,tab in enumerate(self.tabs):
            tab.active = i == index
            tab.paint()
            self.pages[i].pack_forget()
        self.pages[index].pack(fill="both",expand=True)
        self.page = index

    def drop_editor(self):
        self.tips.hide()
        if self.editor:
            self.editor.destroy()
        self.index = self.editor = None
        self.empty.pack(fill="both",expand=True)
        self.refresh()

    def edit(self, index):
        if self.busy or not self.state or index == self.index:
            return
        try:
            actions = unpack_actions(self.state.slots[index])
        except ValueError as exc:
            return messagebox.showwarning("无法打开指令", str(exc))
        if self.editor and not self.editor.close():
            return
        self.empty.pack_forget()
        self.index = index
        self.editor = Editor(self,actions)
        self.editor.pack(fill="both",expand=True)
        self.refresh()

    def update_scrollbar(self, first, last):
        self.slot_bar.set(first, last)
        if float(first) > 0 or float(last) < 1:
            self.slot_bar.pack(side="right", fill="y")
        else:
            self.slot_bar.pack_forget()

    def build_slots(self, count):
        for slot in self.slots:
            slot.destroy()
        self.slots.clear()
        self.slot_view.yview_moveto(0)
        self.slot_view.config(scrollregion=(0, 0, 0, 0))
        for i in range(count):
            slot = Choice(self.slot_rows, self, f"M{i+1}", lambda i=i: self.edit(i), "slot")
            slot.pack(fill="x", pady=self.px(2))
            slot.bind("<MouseWheel>", lambda e: self.slot_view.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            self.tips.attach(slot, f"打开 M{i+1} 后会显示实际按键，分享屏幕时请注意隐私。")
            self.slots.append(slot)

    def refresh(self):
        for btn in self.actions:
            enabled = not self.busy and (self.state or btn == self.connect_btn)
            btn.config(state="normal" if enabled else "disabled")
        self.model.config(text=f" /    ATK {MODELS[self.state.product_id]}" if self.state else "")
        self.link.config(text="●  USB 已连接" if self.state else ("连接中…" if self.busy else "未连接"),
                         fg=GREEN if self.state else MUTED)
        slots = self.state.slots if self.state else []
        if len(self.slots) != len(slots):
            self.build_slots(len(slots))
        for i,btn in enumerate(self.slots):
            n = len(slots[i])
            btn.note = "空闲" if not n else (f"{n//7} 个动作" if not n%7 else "已使用")
            btn.active = self.index == i
            btn.disabled = self.busy or not self.state
            btn.paint()
        self.free.config(text=f"剩余 {self.state.free} / {self.state.size} 字节" if self.state else "等待连接")
        self.meter.delete("all")
        if self.state:
            self.meter.create_rectangle(0,0,self.px(156)*(1-self.state.free/self.state.size),
                                        self.px(4),fill=INK,outline="")
        self.sleep_title.config(text=duration(self.state.sleep) if self.state else "—")
        self.timer.config(state="normal" if self.state and not self.busy else "disabled")
        self.preview()

    def close(self):
        if self.busy:
            messagebox.showinfo("正在与键盘通信", "完成后再关闭窗口。")
        elif not self.editor or self.editor.close():
            self.root.destroy()

    def help(self):
        messagebox.showinfo("使用帮助", (
            "快捷指令\n点指令编号打开动作列表。选择「文字生成」或「开始录制」，检查后点击保存。请勿保存密码。\n\n"
            "首次绑定\n在 ATK HUB 的「改键设置」选择实体键，进入「扩展按键」→「快捷指令」，选择对应编号。请在记事本用美式英文布局测试。\n\n"
            "休眠时间\n选择常用时间或填入 0～255 分钟，点击「保存休眠时间」。0 表示永不休眠。\n\n"
            "备份\n备份文件含有未加密的快捷指令，请保存在私人目录。"
        ))

    def run(self, work, success, clear=False):
        if self.busy:
            return
        prior = self.state
        self.busy = True
        self.refresh()
        self.status.config(text="正在读取键盘…" if not self.state else "正在保存并核对，请勿拔线…", fg=BLUE)
        results = queue.Queue()

        def worker():
            try:
                results.put((work(), None))
            except ValueError as exc:
                results.put((None, str(exc)))
            except Exception:
                results.put((None, "通信失败。请关闭 ATK HUB，检查 USB 连接后重试。"))

        def finish():
            if results.empty():
                self.root.after(60, finish)
                return
            self.busy = False
            self.state, error = results.get()
            if error:
                if self.editor:
                    self.drop_editor()
                self.status.config(text=error, fg=RED)
                if success != "已连接":
                    messagebox.showerror("操作未完成", error)
            else:
                if not prior or clear or prior.sleep != self.state.sleep:
                    self.minutes.set(str(self.state.sleep))
                if self.editor:
                    self.editor.before = self.state
                self.status.config(text=success, fg=GREEN)
            self.refresh()

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(60, finish)

    def connect(self):
        if self.busy:
            return
        if self.editor and not self.editor.close():
            return
        self.state = None

        def read():
            self.device = Keyboard()
            return self.device.read()

        self.run(read, "已连接")

    def commit(self, new, title, message, clear=False):
        before = self.state
        if new == before:
            messagebox.showinfo(title, "键盘已经是这个设置了。")
            return
        if messagebox.askyesno(title, message + "\n\n确认保存到键盘吗？", default="no"):
            if clear and self.editor and not self.editor.close():
                return
            self.run(lambda: self.device.apply(before, new), title + "成功，已读回核对两次。", clear)

    def set_sleep(self):
        try:
            value = int(self.minutes.get())
            if not 0 <= value <= 255:
                raise ValueError
        except ValueError:
            messagebox.showerror("检查时间", "请填 0 到 255 之间的整数。")
            return
        self.commit(replace(self.state, sleep=value), "修改休眠时间", "新设置为 " + duration(value))

    def export(self):
        if not messagebox.askokcancel("备份到电脑", "备份未加密，包含所有宏的内容。请选择私人文件夹，不要上传或分享。"):
            return
        name = f"{MODELS[self.state.product_id]}-{self.state.product_id:04X}-backup.rs7"
        path = filedialog.asksaveasfilename(initialfile=name, defaultextension=".rs7",
                                            filetypes=[("RS7 备份", "*.rs7")])
        if path:
            try:
                Path(path).write_bytes(backup(self.state))
                self.status.config(text="已备份上次读取的快捷指令和休眠时间。", fg=GREEN)
            except OSError:
                messagebox.showerror("无法备份", "请换一个有写入权限的位置。")

    def load(self):
        path = filedialog.askopenfilename(filetypes=[("RS7 备份", "*.rs7")])
        if path:
            try:
                with open(path, "rb") as f:
                    new = restore(f.read(len(backup(self.state)) + 1), self.state)
            except (ValueError, OSError) as exc:
                messagebox.showerror("无法恢复", str(exc) if isinstance(exc, ValueError) else "无法打开文件。")
                return
            self.commit(new, "恢复备份", "将覆盖全部快捷指令和休眠时间。请只使用你自己的备份。", True)


if __name__ == "__main__":
    import ctypes
    import sys
    ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    if "--check" in sys.argv:
        window.withdraw()
    window.tk.call("tk", "scaling", min(window.winfo_fpixels("1i") / 72,
                                       window.winfo_screenheight() / 575,
                                       window.winfo_screenwidth() / 880))
    app = App(window)
    if "--check" in sys.argv:
        def check():
            if app.busy:
                window.after(100, check)
            else:
                window.quit()
        window.after(250, check)
    window.mainloop()
    if "--check" in sys.argv:
        sys.exit(0 if app.state else 1)
