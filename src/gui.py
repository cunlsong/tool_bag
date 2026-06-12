import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

import gui_theme as theme
from extractor import find_runtime_main_script, find_runtime_src_dir, find_runtime_vosk_model

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# 直接调用时需要在 import 前 reload 的模块（保证应用最新配置 / 环境变量）
_RELOADABLE_MODULES = (
    'output', 'gui_theme', 'extractor',
    'config',
    'bag_parser', 'merge_bag', 'reporter', 'vosk_cn', 'main',
)


class Args:
    """与命令行等价的运行参数"""
    input: str = ''
    output: str | None = None
    verbose: bool = False
    process_mode: str = 'both'
    merge_bags: bool = False
    decode_types: str | None = None
    decode_topics: str | None = None


class CustomCheckbutton(ttk.Frame):
    """自定义 Checkbutton，使用 ☑ 和 ☐ 字符"""
    def __init__(self, master, text: str, variable: tk.BooleanVar, **kw):
        super().__init__(master, **kw)
        self.var = variable
        self.text = text
        
        self.label = ttk.Label(self, cursor='hand2')
        self.label.pack(side=tk.LEFT)
        self.label.bind('<Button-1>', self.toggle)
        
        self.var.trace_add('write', lambda *_: self.update_display())
        self.update_display()
        
    def toggle(self, event=None):
        self.var.set(not self.var.get())
        
    def update_display(self):
        selected = self.var.get()
        mark = '☑' if selected else '☐'
        style = "DropdownItemPicked.TLabel" if selected else "DropdownItem.TLabel"
        self.label.configure(text=f"{mark} {self.text}", style=style)


class LogToolGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("日志解析工具")
        self.root.geometry("880x780")
        self.root.minsize(720, 600)
        theme.apply_theme(root)

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.process_mode_var = tk.StringVar(value='both')
        self.log_type_var = tk.StringVar(value='compact')
        self.merge_bags_var = tk.BooleanVar(value=False)
        self.decode_topics_var = tk.StringVar(value='')
        self.running = False
        self._icon_ref = None
        self.topic_dropdown: 'MultiSelectDropdown | None' = None

        self.set_window_icon()
        self.build_ui()

        self.load_interested_topics()

    def set_window_icon(self):
        """窗口图标（PhotoImage 需保持引用）"""
        try:
            img = tk.PhotoImage(width=32, height=32)
            for x in range(32):
                for y in range(32):
                    c = theme.PRIMARY if 4 <= x <= 27 and 4 <= y <= 27 else theme.HEADER_BG
                    img.put(c, (x, y))
            self.root.iconphoto(True, img)
            self._icon_ref = img
        except Exception:
            pass

    def make_card(self, parent, title: str, pack=True) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=f" {title} ", padding=12)
        if pack:
            frame.pack(fill=tk.X, pady=(0, 10))
        return frame

    def build_ui(self):
        theme.build_header(self.root)

        body = ttk.Frame(self.root, padding=(20, 16, 20, 16))
        body.pack(fill=tk.BOTH, expand=True)

        top_frame = ttk.Frame(body)
        top_frame.pack(fill=tk.X)

        bottom_frame = ttk.Frame(body)
        bottom_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        path_frame = self.make_card(top_frame, "路径配置")
        path_frame.columnconfigure(1, weight=1)

        ttk.Label(path_frame, text="日志输入路径", style="Card.TLabel").grid(
            row=0, column=0, sticky=tk.W, pady=4,
        )
        ttk.Entry(path_frame, textvariable=self.input_var).grid(
            row=0, column=1, sticky=tk.EW, padx=(12, 10), pady=4,
        )
        ttk.Button(
            path_frame, text="浏览", style="Secondary.TButton",
            command=self.browse_input, width=10,
        ).grid(row=0, column=2, pady=4)

        ttk.Label(path_frame, text="报告输出目录", style="Card.TLabel").grid(
            row=1, column=0, sticky=tk.W, pady=4,
        )
        ttk.Entry(path_frame, textvariable=self.output_var).grid(
            row=1, column=1, sticky=tk.EW, padx=(12, 10), pady=4,
        )
        ttk.Button(
            path_frame, text="浏览", style="Secondary.TButton",
            command=self.browse_output, width=10,
        ).grid(row=1, column=2, pady=4)

        ttk.Label(
            path_frame,
            text="* 输入路径必填；支持 zip、tar 归档及已解压目录",
            style="CardMuted.TLabel",
        ).grid(row=2, column=0, columnspan=3, sticky=tk.W, pady=(6, 0))

        opt_frame = self.make_card(top_frame, "运行配置")

        ttk.Label(opt_frame, text="解析范围", style="Card.TLabel").grid(
            row=0, column=0, sticky=tk.NW, padx=(0, 16), pady=(0, 6),
        )
        mode_frame = ttk.Frame(opt_frame, style="Card.TFrame")
        mode_frame.grid(row=0, column=1, sticky=tk.W, pady=(0, 6))
        for col, (val, label) in enumerate([
            ('bag', '仅 Bag 解析'),
            ('pcm', '仅 PCM 识别'),
            ('both', 'Bag 与 PCM'),
        ]):
            ttk.Radiobutton(
                mode_frame, text=label, value=val, variable=self.process_mode_var,
                style="Card.TRadiobutton",
            ).grid(row=0, column=col, sticky=tk.W, padx=(0, 16))

        ttk.Label(opt_frame, text="运行日志", style="Card.TLabel").grid(
            row=1, column=0, sticky=tk.W, padx=(0, 16), pady=(2, 0)
        )
        log_opt = ttk.Frame(opt_frame, style="Card.TFrame")
        log_opt.grid(row=1, column=1, sticky=tk.W, pady=(2, 0))
        ttk.Radiobutton(
            log_opt, text="概要", value='compact', variable=self.log_type_var,
            style="Card.TRadiobutton",
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            log_opt, text="完整", value='verbose', variable=self.log_type_var,
            style="Card.TRadiobutton",
        ).pack(side=tk.LEFT)

        ttk.Label(opt_frame, text="Bag 处理", style="Card.TLabel").grid(
            row=2, column=0, sticky=tk.W, padx=(0, 16), pady=(6, 0),
        )
        bag_opt = ttk.Frame(opt_frame, style="Card.TFrame")
        bag_opt.grid(row=2, column=1, sticky=tk.W, pady=(6, 0))
        CustomCheckbutton(
            bag_opt,
            text="合并 Bag 文件（按时间戳拼接为 merged.bag）",
            variable=self.merge_bags_var,
        ).pack(side=tk.LEFT)

        decode_frame = self.make_card(top_frame, "消息解码")
        decode_frame.columnconfigure(2, weight=1)

        ttk.Label(decode_frame, text="选择 Topic", style="Card.TLabel").grid(
            row=0, column=0, sticky=tk.W, padx=(0, 12), pady=(0, 0)
        )
        self.topic_dropdown = MultiSelectDropdown(
            decode_frame,
            textvariable=self.decode_topics_var,
            placeholder="勾选要解析的 topic（默认全部）",
        )
        self.topic_dropdown.grid(row=0, column=1, columnspan=2, sticky=tk.EW, pady=(0, 0))

        ttk.Label(
            top_frame,
            text="说明：每批生成时间戳目录，内含 session_log.txt、bag/、asr/、report.html（可选 merged.bag）",
            style="Muted.TLabel",
        ).pack(anchor=tk.W, pady=(0, 12))

        btn_frame = ttk.Frame(top_frame)
        btn_frame.pack(fill=tk.X, pady=(0, 8))

        self.run_btn = ttk.Button(
            btn_frame, text="开始解析", style="Accent.TButton", command=self.on_run,
        )
        self.run_btn.pack(side=tk.LEFT, padx=(0, 12))

        ttk.Button(
            btn_frame, text="清空日志", style="Secondary.TButton", command=self.clear_log,
        ).pack(side=tk.LEFT)

        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(btn_frame, textvariable=self.status_var, style="Muted.TLabel").pack(
            side=tk.RIGHT, padx=(8, 0),
        )

        log_outer = ttk.LabelFrame(bottom_frame, text=" 运行输出 ", padding=8)
        log_outer.pack(fill=tk.BOTH, expand=True)

        self.log_text = scrolledtext.ScrolledText(
            log_outer,
            wrap=tk.WORD,
            font=theme.FONT_LOG,
            state=tk.DISABLED,
            bg=theme.LOG_BG,
            fg=theme.LOG_FG,
            insertbackground=theme.LOG_CURSOR,
            selectbackground="#cce8ff",
            selectforeground="#000000",
            relief=tk.FLAT,
            borderwidth=0,
            padx=12,
            pady=12,
        )
        self.log_text.tag_configure("left", justify=tk.LEFT)
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def browse_input(self):
        path = filedialog.askdirectory(title="选择日志目录")
        if path:
            self.input_var.set(path)

    def browse_output(self):
        path = filedialog.askdirectory(title="选择报告输出目录")
        if path:
            self.output_var.set(path)

    def clear_log(self):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)
        self.status_var.set("就绪")

    def append_log(self, text: str):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, text, "left")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def build_args(self) -> Args:
        args = Args()
        args.input = self.input_var.get().strip()
        args.output = self.output_var.get().strip() or None
        args.process_mode = self.process_mode_var.get()
        args.merge_bags = self.merge_bags_var.get()
        args.verbose = self.log_type_var.get() == 'verbose'
        # 下拉勾选 = 解的 topic 子集；空 = 解 config.INTERESTED_TOPICS 全部
        args.decode_topics = self.decode_topics_var.get().strip() or None
        return args


    def load_interested_topics(self) -> None:
        """从 config.INTERESTED_TOPICS 读取关心 topic 清单灌入下拉"""
        if not self.topic_dropdown:
            return
        try:
            from config import INTERESTED_TOPICS
            items: list[tuple[str, str]] = [(t, t) for t in INTERESTED_TOPICS]
        except Exception:
            items = []
        self.topic_dropdown.set_items(items)

    def on_run(self):
        if self.running:
            messagebox.showwarning("提示", "任务正在运行，请稍候。")
            return

        inp = self.input_var.get().strip()
        if not inp:
            messagebox.showerror("错误", "请填写日志输入路径。")
            return
        if not os.path.exists(inp):
            messagebox.showerror("错误", f"路径不存在：\n{inp}")
            return

        self.running = True
        self.run_btn.config(state=tk.DISABLED)
        self.status_var.set("运行中…")
        self.clear_log()

        threading.Thread(target=self.run_task, args=(self.build_args(),), daemon=True).start()

    def on_task_done(self):
        self.running = False
        self.run_btn.config(state=tk.NORMAL)
        self.status_var.set("已完成")

    def run_task(self, args: Args):
        try:
            if getattr(sys, 'frozen', False):
                self.run_subprocess(args)
            else:
                self.run_direct(args)
        except SystemExit:
            pass
        except Exception as e:
            self.root.after(0, self.append_log, f"\n【错误】运行异常：{e}\n")
        finally:
            self.root.after(0, self.on_task_done)

    def run_subprocess(self, args: Args):
        # 优先用打包同级的 python\python.exe；否则退回系统 PATH 上的 python
        embedded = os.path.join(os.path.dirname(sys.executable), 'python', 'python.exe')
        python = embedded if os.path.isfile(embedded) else (shutil.which('python') or shutil.which('python3'))
        if not python:
            self.root.after(0, self.append_log,
                            "[错误]未找到 Python 解释器。\n"
                            "请将 python\\ 目录放在程序同级，或安装系统 Python。\n")
            return

        src_dir = find_runtime_src_dir()
        main_script = find_runtime_main_script(src_dir)
        if not src_dir or not main_script:
            self.root.after(0, self.append_log,
                            "[错误]未找到程序入口，请将 src\\ 目录放在程序同级。\n")
            return

        cmd = [python, '-u', main_script, '-i', args.input, '--mode', args.process_mode]
        if args.output:
            cmd.extend(['-o', args.output])
        if args.verbose:
            cmd.append('-v')
        if getattr(args, 'decode_topics', None):
            cmd.extend(['--decode-topics', args.decode_topics])
        if getattr(args, 'merge_bags', False):
            cmd.append('--merge-bags')

        env = os.environ.copy()
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUNBUFFERED'] = '1'
        env['NO_COLOR'] = '1'
        if (model_dir := find_runtime_vosk_model(src_dir)):
            env['VOSK_MODEL_PATH'] = model_dir
        if args.verbose:
            env.pop('LOG_TOOL_COMPACT', None)
        else:
            env['LOG_TOOL_COMPACT'] = '1'

        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, encoding='utf-8', errors='replace', env=env,
        )
        for line in proc.stdout:
            self.root.after(0, self.append_log, line)
        proc.wait()

    def run_direct(self, args: Args):
        # 切换 stdout/stderr 到 GUI，热加载相关模块再调 main.run
        if args.verbose:
            os.environ.pop('LOG_TOOL_COMPACT', None)
        else:
            os.environ['LOG_TOOL_COMPACT'] = '1'

        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = GuiWriter(self)
        try:
            import importlib
            for name in _RELOADABLE_MODULES:
                if name in sys.modules:
                    importlib.reload(sys.modules[name])
            from main import run
            run(args)
        finally:
            sys.stdout, sys.stderr = old_out, old_err


class GuiWriter:
    """将 stdout/stderr 转发到 GUI 日志框。需提供 file-like 完整接口，避免下游 isatty 等调用报错。"""

    def __init__(self, gui: 'LogToolGUI') -> None:
        self._gui = gui

    def write(self, s: str) -> None:
        if s:
            self._gui.root.after(0, self._gui.append_log, s)

    def isatty(self) -> bool:
        return False

    def flush(self) -> None:
        pass


class MultiSelectDropdown(ttk.Frame):
    """多选下拉组件"""
    PANEL_HEIGHT = 110       # 列表区像素高度（避免遮挡日志区）
    MARK_SELECTED = '☑'      # 方框带勾 = 已选
    MARK_UNSELECTED = '☐'    # 空方框   = 未选

    def __init__(
        self,
        master: tk.Misc,
        *,
        textvariable: tk.StringVar,
        placeholder: str = "（暂无数据）",
        **kw,
    ) -> None:
        super().__init__(master, **kw)
        self._var = textvariable
        self._placeholder = placeholder
        self._items: list[tuple[str, str]] = []
        self._type_of: dict[str, str] = {}
        # (BooleanVar, topic)：保存每个 topic 的选中状态
        self._check_vars: list[tuple[tk.BooleanVar, str]] = []
        self._filter_var = tk.StringVar(value='')
        self._filter_trace_id: str | None = None
        self._loading = False
        self._expanded = False

        self._display_var = tk.StringVar(value=placeholder)

        # 内部 grid 布局：col 0 = entry + 折叠面板（同列对齐宽度），col 1 = ▼ 按钮
        self.columnconfigure(0, weight=1)
        self._entry = ttk.Entry(
            self, textvariable=self._display_var, state='readonly', cursor='hand2',
        )
        self._entry.grid(row=0, column=0, sticky=tk.EW, ipady=2)
        self._entry.bind('<Button-1>', lambda _e: self.toggle())
        self._btn = ttk.Button(
            self, text='▼', width=3, style='Secondary.TButton', command=self.toggle,
        )
        self._btn.grid(row=0, column=1, padx=(4, 0))

        self._popup: tk.Toplevel | None = None
        self._enabled = True

        self.update_display()

    # ── 对外 API ──

    def set_enabled(self, enabled: bool) -> None:
        """整组控件可用 / 禁用切换；禁用时自动收起弹窗。"""
        self._enabled = enabled
        if not enabled and self._expanded:
            self.collapse()
        self._entry.configure(state='readonly' if enabled else 'disabled')
        self._btn.configure(state='normal' if enabled else 'disabled')

    def set_items(self, items: list[tuple[str, str]]) -> None:
        """后台扫描完成后调用：更新候选；自动剔除已不存在的已选项"""
        self._loading = False
        self._items = items
        self._type_of = {t: mt for t, mt in items}
        chosen = {t.strip() for t in self._var.get().split(',') if t.strip()}
        if chosen:
            available = {t for t, _ in items}
            kept = [t for t in chosen if t in available]
            self._var.set(','.join(kept) if len(kept) < len(items) else '')
        if self._expanded:
            self.collapse()
        self.update_display()

    def update_display(self) -> None:
        if self._loading:
            return
        total = len(self._items)
        if total == 0:
            self._display_var.set(self._placeholder)
            return
        chosen = [t.strip() for t in self._var.get().split(',') if t.strip()]
        if not chosen:
            self._display_var.set(f"全部类型（{total}）")
            return
        preview = ", ".join(chosen[:2])
        if len(chosen) > 2:
            preview += f" 等 {len(chosen)} 个"
        self._display_var.set(preview)


    def toggle(self) -> None:
        self.collapse() if self._expanded else self.expand()

    def expand(self) -> None:
        if self._expanded or not self._items or not self._enabled:
            return
        self._expanded = True
        self._btn.configure(text='▲')
        
        self._popup = tk.Toplevel(self)
        self._popup.wm_overrideredirect(True)
        self._popup.attributes('-topmost', True)
        
        # 宽度严格对齐整个组件
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 2
        w = self.winfo_width()
        
        self._popup.geometry(f"{w}x{self.PANEL_HEIGHT + 42}+{x}+{y}")
        
        self._build_panel(self._popup)
        
        def check_focus():
            if not self._expanded:
                return
            fw = self.focus_get()
            if fw and (fw == self._popup or str(fw).startswith(str(self._popup))):
                return
            if fw and (fw == self._entry or fw == self._btn):
                return
            self.collapse()
            
        self._popup.bind("<FocusOut>", lambda e: self.after(10, check_focus))
        self._filter_entry.focus_set()

    def collapse(self) -> None:
        if not self._expanded:
            return
        self._expanded = False
        self._btn.configure(text='▼')
        if self._filter_trace_id is not None:
            try:
                self._filter_var.trace_remove('write', self._filter_trace_id)
            except Exception:
                pass
            self._filter_trace_id = None
        
        if self._popup:
            self._popup.destroy()
            self._popup = None
            
        self._check_vars = []
        self.update_display()


    def _build_panel(self, parent: tk.Toplevel) -> None:
        frame = ttk.Frame(parent, style="Card.TFrame", borderwidth=1, relief="solid")
        frame.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(frame, style="Card.TFrame", padding=(8, 8, 8, 4))
        toolbar.pack(fill=tk.X)
        ttk.Button(
            toolbar, text="全选", style="Small.TButton", width=5,
            command=lambda: self.set_all(True),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            toolbar, text="全不选", style="Small.TButton", width=6,
            command=lambda: self.set_all(False),
        ).pack(side=tk.LEFT, padx=(0, 8))
        
        ttk.Label(toolbar, text="搜索:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 2))
        self._filter_entry = ttk.Entry(toolbar, textvariable=self._filter_var)
        self._filter_entry.pack(
            side=tk.LEFT, fill=tk.X, expand=True,
        )
        
        ttk.Button(
            toolbar, text="完成", style="AccentSmall.TButton", width=5,
            command=self.collapse,
        ).pack(side=tk.LEFT, padx=(8, 0))

        list_frame = ttk.Frame(frame, height=self.PANEL_HEIGHT)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        list_frame.pack_propagate(False)

        self._tree = ttk.Treeview(list_frame, show='tree', selectmode='none')

        v_scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=v_scrollbar.set)
        v_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._tree.tag_configure('picked', foreground=theme.PRIMARY, font=theme.FONT_UI_BOLD)
        self._tree.tag_configure('normal', foreground=theme.TEXT_MUTED, font=theme.FONT_UI)

        self._tree.bind('<ButtonRelease-1>', self._on_tree_click)

        preset = {t.strip() for t in self._var.get().split(',') if t.strip()}
        select_all_initially = not preset
        
        self._check_vars = []
        for topic, _msg_type in self._items:
            var = tk.BooleanVar(value=select_all_initially or topic in preset)
            self._check_vars.append((var, topic))
            
        self._refresh_tree()

        self._filter_trace_id = self._filter_var.trace_add(
            'write', lambda *_: self._refresh_tree(),
        )

    def _refresh_tree(self) -> None:
        """根据 _check_vars 和 filter 重新填充 Treeview"""
        self._tree.delete(*self._tree.get_children())
        kw = self._filter_var.get().strip().lower()
        
        for var, topic in self._check_vars:
            mtype = self._type_of.get(topic, "")
            if kw and kw not in topic.lower() and kw not in mtype.lower():
                continue

            selected = var.get()
            tag = 'picked' if selected else 'normal'
            self._tree.insert('', 'end', iid=topic, text=self._row_text(topic, selected), tags=(tag,))

    def _row_text(self, topic: str, selected: bool) -> str:
        """列表行文本：☑/☐ + topic"""
        mark = self.MARK_SELECTED if selected else self.MARK_UNSELECTED
        return f"  {mark}  {topic}"

    def _on_tree_click(self, event) -> None:
        item_id = self._tree.identify_row(event.y)
        if not item_id:
            return
            
        for var, topic in self._check_vars:
            if topic == item_id:
                var.set(not var.get())
                selected = var.get()
                tag = 'picked' if selected else 'normal'
                self._tree.item(item_id, text=self._row_text(topic, selected), tags=(tag,))
                break
                
        self.on_check_change()


    def set_all(self, value: bool) -> None:
        visible_items = set(self._tree.get_children())
        for var, topic in self._check_vars:
            if topic not in visible_items:
                continue
            var.set(value)
            tag = 'picked' if value else 'normal'
            self._tree.item(topic, text=self._row_text(topic, value), tags=(tag,))
        self.on_check_change()

    def on_check_change(self) -> None:
        chosen = [t for var, t in self._check_vars if var.get()]
        # 全选 → 空字符串
        self._var.set('' if len(chosen) == len(self._check_vars) else ','.join(chosen))
        self.update_display()


def launch_gui():
    root = tk.Tk()
    LogToolGUI(root)
    root.mainloop()


if __name__ == '__main__':
    launch_gui()
