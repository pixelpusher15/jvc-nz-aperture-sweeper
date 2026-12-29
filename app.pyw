"""JVC NZ Aperture Sweeper: the app. Double-click to open (or: pythonw app.pyw).

The window runs sweeper.py for each step and shows its progress. Settings go to config.json; the
projector's password goes to the system password store (Windows Credential Manager), never to a file.
"""
import ctypes, datetime as dt, importlib, json, math, os, queue, subprocess, sys, threading
import tkinter as tk
from tkinter import ttk, filedialog

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sweeper  # noqa: E402

CONFIG = os.environ.get('SWEEP_CONFIG', os.path.join(HERE, 'config.json'))
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PY = sys.executable.replace('pythonw.exe', 'python.exe')
APS = sweeper.APERTURES
TEMPS = {'6500K': '6500k', 'Custom1': 'custom1'}

# the report's palette
BG, CARD, FIELD, LINE, BTN, BTN_H = '#0e1116', '#161b22', '#0b0e13', '#262d37', '#222933', '#2c3440'
INK, SUB, DIM = '#f4f6f9', '#a3acb9', '#6b7685'
ACCENT, ACCENT_H, ACCENT_D = '#3987e5', '#4d97ef', '#1d3d66'
GREEN, AMBER, RED = '#2fbf4a', '#f0a03c', '#eb6263'
F = 'Segoe UI'


def read_config():
    try:
        with open(CONFIG, encoding='utf8') as f: return json.load(f)
    except (OSError, ValueError): return {}


def dark_title(win):
    """Windows 11: dark title bar in the window's own color"""
    try:
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)
        for attr, val in ((20, 1), (35, 0x16110e), (36, 0xf9f6f4)):
            v = ctypes.c_int(val); ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), 4)
    except Exception: pass


def styles(root):
    s = ttk.Style(root); s.theme_use('clam')
    root.option_add('*Font', (F, 10))
    for k, v in (('background', FIELD), ('foreground', INK), ('selectBackground', ACCENT), ('selectForeground', 'white')):
        root.option_add('*TCombobox*Listbox.' + k, v)
    s.configure('.', background=BG, foreground=INK, fieldbackground=FIELD, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                troughcolor=FIELD, focuscolor=BG, selectbackground=ACCENT, selectforeground='white', insertcolor=INK, font=(F, 10))
    s.configure('TFrame', background=BG); s.configure('Card.TFrame', background=CARD)
    for name, bg in (('', BG), ('Card.', CARD)):
        s.configure(name + 'TLabel', background=bg, foreground=INK)
        s.configure(name + 'Hint.TLabel', background=bg, foreground=SUB, font=(F, 9))
        s.configure(name + 'Dim.TLabel', background=bg, foreground=DIM, font=(F, 9))
        s.configure(name + 'Title.TLabel', background=bg, foreground=INK, font=(F, 11, 'bold'))
        s.configure(name + 'Section.TLabel', background=bg, foreground=DIM, font=(F, 9, 'bold'))
    s.configure('TButton', background=BTN, foreground=INK, bordercolor=LINE, lightcolor=BTN, darkcolor=BTN, padding=(12, 5), relief='flat')
    s.map('TButton', background=[('disabled', '#1b212a'), ('pressed', LINE), ('active', BTN_H)], foreground=[('disabled', DIM)],
          bordercolor=[('disabled', LINE)], lightcolor=[('active', BTN_H)], darkcolor=[('active', BTN_H)])
    s.configure('Accent.TButton', background=ACCENT, foreground='white', bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT, font=(F, 10, 'bold'))
    s.map('Accent.TButton', background=[('disabled', '#1b212a'), ('pressed', ACCENT_D), ('active', ACCENT_H)], foreground=[('disabled', DIM)],
          bordercolor=[('disabled', LINE), ('active', ACCENT_H)], lightcolor=[('active', ACCENT_H)], darkcolor=[('active', ACCENT_H)])
    s.configure('Stop.TButton', background=BTN, foreground=RED, bordercolor=LINE, lightcolor=BTN, darkcolor=BTN)
    s.map('Stop.TButton', background=[('disabled', BG), ('active', '#3a2226')], foreground=[('disabled', DIM)], bordercolor=[('disabled', BG)])
    s.configure('TEntry', fieldbackground=FIELD, foreground=INK, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=5)
    s.map('TEntry', bordercolor=[('focus', ACCENT)], lightcolor=[('focus', ACCENT)])
    s.configure('TCombobox', fieldbackground=FIELD, background=BTN, foreground=INK, arrowcolor=SUB, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=4)
    s.map('TCombobox', fieldbackground=[('readonly', FIELD)], foreground=[('readonly', INK)], selectbackground=[('readonly', FIELD)],
          selectforeground=[('readonly', INK)], background=[('active', BTN_H)])
    s.configure('Treeview', background=CARD, fieldbackground=CARD, foreground=INK, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, rowheight=25, font=(F, 10))
    s.map('Treeview', background=[('selected', ACCENT_D)], foreground=[('selected', INK)])
    s.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    s.configure('Treeview.Heading', background=CARD, foreground=DIM, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, relief='flat', font=(F, 9, 'bold'), padding=(4, 6))
    s.map('Treeview.Heading', background=[('active', CARD)])
    s.configure('TNotebook', background=CARD, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, tabmargins=(12, 8, 12, 0))
    s.configure('TNotebook.Tab', background=CARD, foreground=DIM, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, padding=(14, 6), font=(F, 10, 'bold'))
    s.map('TNotebook.Tab', background=[('selected', CARD)], foreground=[('selected', INK), ('active', SUB)],
          bordercolor=[('selected', ACCENT)], lightcolor=[('selected', ACCENT)], expand=[('selected', (0, 0, 0, 0))])
    s.configure('Vertical.TScrollbar', background=BTN, troughcolor=CARD, bordercolor=CARD, arrowcolor=SUB, lightcolor=BTN, darkcolor=BTN, gripcount=0)
    s.map('Vertical.TScrollbar', background=[('active', BTN_H)])
    s.configure('Horizontal.TProgressbar', background=ACCENT, troughcolor=FIELD, bordercolor=FIELD, lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)


def icon(root):
    """a lens aperture: six blades around an opening, in the accent blue"""
    n = 64; img = tk.PhotoImage(width=n, height=n); rows = []
    for y in range(n):
        row = []
        for x in range(n):
            dx, dy = x - n / 2 + .5, y - n / 2 + .5; r = math.hypot(dx, dy); a = math.atan2(dy, dx)
            blade = (math.degrees(a) + 360) % 60 < 30
            if r > 30: row.append('{}')
            elif r > 27: row.append(ACCENT)
            elif r > 11: row.append('#2a5c9c' if blade else '#1d3d66')
            else: row.append(BG)
        rows.append('{' + ' '.join('#000000' if c == '{}' else c for c in row) + '}')
    img.put(' '.join(rows))
    for y in range(n):
        for x in range(n):
            if math.hypot(x - n / 2 + .5, y - n / 2 + .5) > 30: img.transparency_set(x, y, True)
    root.iconphoto(True, img); root._icon = img


def card(parent, **pack):
    outer = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
    outer.pack(**pack)
    inner = ttk.Frame(outer, style='Card.TFrame', padding=14); inner.pack(fill='both', expand=True)
    return inner


class Step:
    """a numbered step: a status circle, a title, a hint, and a row for its controls"""
    def __init__(self, parent, n, title, hint):
        self.n = n
        top = ttk.Frame(parent, style='Card.TFrame'); top.pack(fill='x', pady=(10 if n > 1 else 0, 0))
        self.c = tk.Canvas(top, width=26, height=26, bg=CARD, highlightthickness=0); self.c.pack(side='left', anchor='n')
        txt = ttk.Frame(top, style='Card.TFrame'); txt.pack(side='left', fill='x', expand=True, padx=(10, 0))
        self.title = ttk.Label(txt, text=title, style='Card.Title.TLabel'); self.title.pack(anchor='w')
        if hint: ttk.Label(txt, text=hint, style='Card.Hint.TLabel', wraplength=340, justify='left').pack(anchor='w')
        self.row = ttk.Frame(txt, style='Card.TFrame'); self.row.pack(fill='x', pady=(5, 0))
        self.set('locked')

    def set(self, state):
        c = self.c; c.delete('all')
        if state == 'done':
            c.create_oval(2, 2, 24, 24, fill=GREEN, outline=GREEN); c.create_line(8, 13, 12, 17, 19, 9, fill=BG, width=2.4, capstyle='round', joinstyle='round')
        elif state == 'run':
            c.create_oval(2, 2, 24, 24, fill=AMBER, outline=AMBER); c.create_text(13, 13, text=str(self.n), fill=BG, font=(F, 10, 'bold'))
        elif state == 'ready':
            c.create_oval(2, 2, 24, 24, outline=ACCENT, width=2); c.create_text(13, 13, text=str(self.n), fill=INK, font=(F, 10, 'bold'))
        else:
            c.create_oval(2, 2, 24, 24, outline=LINE, width=2); c.create_text(13, 13, text=str(self.n), fill=DIM, font=(F, 10, 'bold'))
        self.title.configure(foreground=DIM if state == 'locked' else INK)
        self.state = state


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('JVC NZ Aperture Sweeper'); self.configure(bg=BG)
        self.geometry('1260x880'); self.minsize(1100, 820)
        self.proc = None; self.q = queue.Queue(); self.busy = False; self.after_run = None; self.stopped = False; self.running = None
        styles(self); icon(self)
        try: self.iconbitmap(default=os.path.join(HERE, 'icon.ico'))    # sharper in the taskbar than the drawn one
        except tk.TclError: pass
        self.build(); dark_title(self); self.after(60, lambda: dark_title(self))
        self.load_settings(); self.refresh()
        self.after(100, self.pump); self.after(1000, self.tick)
        if not read_config().get('projector') and not sweeper.SIM: self.after(400, self.open_settings)
        else: self.after(500, lambda: self.check(quiet=True))
        self.protocol('WM_DELETE_WINDOW', self.on_close)

    # ------------------------------------------------------------ layout
    def build(self):
        root = ttk.Frame(self, padding=(20, 16, 20, 20)); root.pack(fill='both', expand=True)

        head = ttk.Frame(root); head.pack(fill='x', pady=(0, 14))
        t = ttk.Frame(head); t.pack(side='left')
        ttk.Label(t, text='JVC NZ Aperture Sweeper', font=(F, 20, 'bold')).pack(anchor='w')
        self.l_sub = ttk.Label(t, style='Hint.TLabel', font=(F, 10)); self.l_sub.pack(anchor='w')
        self.pill = tk.Label(head, font=(F, 10, 'bold'), padx=14, pady=5, bd=0, cursor='hand2'); self.pill.pack(side='right', anchor='center')
        self.pill.bind('<Button-1>', lambda e: self.check())
        self.b_restore = ttk.Button(head, text='Put settings back', command=self.do_restore); self.b_restore.pack(side='right', padx=(0, 12))
        self.b_stop = ttk.Button(head, text='■  Stop', style='Stop.TButton', command=self.stop); self.b_stop.pack(side='right', padx=(0, 8))
        ttk.Button(head, text='⚙  Settings', command=self.open_settings).pack(side='right', padx=(0, 8))
        self.b_open = ttk.Button(head, text='Open report', command=self.open_report); self.b_open.pack(side='right', padx=(0, 8))

        body = ttk.Frame(root); body.pack(fill='both', expand=True)
        left = ttk.Frame(body, width=440); left.pack(side='left', fill='y'); left.pack_propagate(False)
        right = ttk.Frame(body); right.pack(side='left', fill='both', expand=True, padx=(16, 0))

        self.v_proj, self.v_pgen, self.v_ccss = tk.StringVar(), tk.StringVar(), tk.StringVar(); self.l_pw = None
        st = card(left, fill='both', expand=True)
        ttk.Label(st, text='LD POWER 100 SINCE', style='Card.Section.TLabel').pack(anchor='w')
        r = ttk.Frame(st, style='Card.TFrame'); r.pack(fill='x', pady=(6, 0))
        self.v_since = tk.StringVar()
        ttk.Entry(r, textvariable=self.v_since, width=17, font=(F, 11)).pack(side='left')
        ttk.Button(r, text='Now', command=lambda: (self.v_since.set(dt.datetime.now().strftime('%Y-%m-%d %H:%M')), self.update_pill())).pack(side='left', padx=8)
        self.l_warm = ttk.Label(st, style='Card.Dim.TLabel', text='When LD Power was set to 100. Readings count after an hour.'); self.l_warm.pack(anchor='w', pady=(4, 0))
        self.v_since.trace_add('write', lambda *_: self.update_pill())
        tk.Frame(st, bg=LINE, height=1).pack(fill='x', pady=16)
        self.steps = {}
        def step(n, title, hint=None):
            self.steps[n] = Step(st, n, title, hint); return self.steps[n].row
        r = step(1, 'Meter on the screen', 'On its stand facing the screen, aimed at the middle of the window.')
        self.b_screen = ttk.Button(r, text='Measure', command=self.do_screen); self.b_screen.pack(side='left')
        r = step(2, 'Meter in the beam', 'Facing the lens with the diffuser on. The diffuser correction is made from these two readings. Leave the meter there.')
        self.b_beam = ttk.Button(r, text='Measure', command=self.do_beam); self.b_beam.pack(side='left')
        r = step(3, 'Sweep every aperture', 'White calibrated and contrast measured at each one, about 45 seconds apiece. The report is made at the end.')
        self.v_temp = tk.StringVar(value='6500K')
        ttk.Combobox(r, textvariable=self.v_temp, values=list(TEMPS), width=8, state='readonly').pack(side='left')
        self.b_sweep = ttk.Button(r, text='Run sweep', command=self.do_sweep); self.b_sweep.pack(side='left', padx=8)
        self.pb = ttk.Progressbar(self.steps[3].row.master, maximum=len(APS)); self.pb.pack(fill='x', pady=(10, 0))
        self.l_corr = ttk.Label(self.steps[3].row.master, style='Card.Dim.TLabel', wraplength=340, justify='left'); self.l_corr.pack(anchor='w', pady=(6, 0))
        ttk.Label(st, text='Projector checked when the app opens and before each measurement. Settings are put back after each one.',
                  style='Card.Dim.TLabel', wraplength=380, justify='left').pack(side='bottom', anchor='w')

        tiles = ttk.Frame(right); tiles.pack(fill='x')
        self.tiles = {}
        for i, (k, cap) in enumerate((('done', 'APERTURES DONE'), ('c0', 'CONTRAST · OPEN'), ('c15', 'CONTRAST · CLOSED'), ('shift', 'DIFFUSER SHIFT'))):
            c = card(tiles, side='left', fill='x', expand=True, padx=(0 if i == 0 else 12, 0))
            ttk.Label(c, text=cap, style='Card.Section.TLabel').pack(anchor='w')
            v = ttk.Label(c, text='—', style='Card.TLabel', font=(F, 20, 'bold')); v.pack(anchor='w', pady=(2, 0))
            n = ttk.Label(c, text='', style='Card.Dim.TLabel'); n.pack(anchor='w')
            self.tiles[k] = (v, n)

        ch = card(right, fill='x', pady=(14, 0))
        ttk.Label(ch, text='CONTRAST BY APERTURE', style='Card.Section.TLabel').pack(anchor='w')
        self.chart = tk.Canvas(ch, height=200, bg=CARD, highlightthickness=0); self.chart.pack(fill='x', pady=(6, 0))
        self.chart.bind('<Configure>', lambda e: self.draw_chart())

        nb_card = tk.Frame(right, bg=CARD, highlightthickness=1, highlightbackground=LINE); nb_card.pack(fill='both', expand=True, pady=(14, 0))
        self.nb = ttk.Notebook(nb_card); self.nb.pack(fill='both', expand=True, padx=2, pady=2)
        tab1 = ttk.Frame(self.nb, style='Card.TFrame', padding=(10, 4, 10, 10)); tab2 = ttk.Frame(self.nb, style='Card.TFrame', padding=(10, 4, 10, 10))
        self.nb.add(tab1, text='Apertures'); self.nb.add(tab2, text='Activity')
        cols = ('ap', 'gains', 'err', 'con', 'light', 'status')
        self.tv = ttk.Treeview(tab1, columns=cols, show='headings')
        for c, h, w in zip(cols, ('APERTURE', 'GAINS R · G · B', 'WHITE ERROR', 'CONTRAST', 'LIGHT', 'STATUS'), (80, 130, 120, 110, 70, 200)):
            self.tv.heading(c, text=h, anchor='center' if c != 'status' else 'w'); self.tv.column(c, width=w, anchor='center' if c != 'status' else 'w')
        self.tv.tag_configure('odd', background='#1a2029'); self.tv.tag_configure('todo', foreground=DIM)
        sb1 = ttk.Scrollbar(tab1, command=self.tv.yview); self.tv.configure(yscrollcommand=sb1.set)
        self.tv.pack(side='left', fill='both', expand=True); sb1.pack(side='left', fill='y')
        self.log = tk.Text(tab2, wrap='word', font=('Cascadia Mono', 9), relief='flat', bg=FIELD, fg='#c9d1d9', insertbackground=INK,
                           padx=10, pady=8, state='disabled', highlightthickness=0, bd=0)
        for tag, col in (('cmd', ACCENT), ('err', RED), ('warn', AMBER), ('ok', GREEN)): self.log.tag_configure(tag, foreground=col)
        sb2 = ttk.Scrollbar(tab2, command=self.log.yview); self.log.configure(yscrollcommand=sb2.set)
        self.log.pack(side='left', fill='both', expand=True); sb2.pack(side='left', fill='y')

    # ------------------------------------------------------------ dialogs (dark, in place of the system's white ones)
    def dialog(self, title, text, buttons=('OK',), kind='info'):
        d = tk.Toplevel(self); d.title(title); d.configure(bg=CARD); d.transient(self); d.resizable(False, False)
        f = ttk.Frame(d, style='Card.TFrame', padding=20); f.pack(fill='both', expand=True)
        col = {'error': RED, 'warn': AMBER}.get(kind, ACCENT)
        tk.Frame(f, bg=col, height=3, width=60).pack(anchor='w', pady=(0, 12))
        ttk.Label(f, text=title, style='Card.Title.TLabel', font=(F, 12, 'bold')).pack(anchor='w')
        ttk.Label(f, text=text, style='Card.TLabel', wraplength=420, justify='left').pack(anchor='w', pady=(6, 16))
        res = {'v': None}; bb = ttk.Frame(f, style='Card.TFrame'); bb.pack(anchor='e')
        for i, b in enumerate(reversed(buttons)):
            ttk.Button(bb, text=b, style='Accent.TButton' if i == 0 else 'TButton',
                       command=lambda b=b: (res.update(v=b), d.destroy())).pack(side='right', padx=(8, 0))
        d.bind('<Return>', lambda *_: (res.update(v=buttons[-1]), d.destroy())); d.bind('<Escape>', lambda *_: d.destroy())
        self.place_over(d); dark_title(d); d.grab_set(); self.wait_window(d)
        return res['v'] == buttons[-1] and len(buttons) > 1 or (len(buttons) == 1)

    def place_over(self, d):
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_reqwidth()) // 2; y = self.winfo_rooty() + (self.winfo_height() - d.winfo_reqheight()) // 3
        d.geometry('+%d+%d' % (max(x, 0), max(y, 0)))

    # ------------------------------------------------------------ settings and password
    def load_settings(self):
        c = read_config()
        self.v_proj.set(c.get('projector', '')); self.v_pgen.set(c.get('pgenerator', '')); self.v_ccss.set(c.get('ccss', ''))
        self.show_pw()

    def save_settings(self, quiet=False):
        c = read_config()
        c.update(projector=self.v_proj.get().strip(), pgenerator=self.v_pgen.get().strip(), ccss=self.v_ccss.get().strip())
        with open(CONFIG, 'w', encoding='utf8') as f: json.dump(c, f, indent=2)
        importlib.reload(sweeper)
        self.show_pw()
        if not quiet: self.say('Settings saved.', 'ok')

    def open_settings(self):
        d = tk.Toplevel(self); d.title('Settings'); d.configure(bg=CARD); d.transient(self); d.resizable(False, False)
        f = ttk.Frame(d, style='Card.TFrame', padding=22); f.pack(fill='both', expand=True)
        tk.Frame(f, bg=ACCENT, height=3, width=60).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 12))
        ttk.Label(f, text='Settings', style='Card.Title.TLabel', font=(F, 12, 'bold')).grid(row=1, column=0, columnspan=3, sticky='w', pady=(0, 10))
        saved = (self.v_proj.get(), self.v_pgen.get(), self.v_ccss.get())
        rows = (('Projector address', self.v_proj, 'Network control on in the projector\'s menu'),
                ('PGenerator address', self.v_pgen, 'The receiver must be on its input when measuring'),
                ('CCSS file', self.v_ccss, 'The correction for your projector and meter'))
        for r, (lab, var, hint) in enumerate(rows):
            ttk.Label(f, text=lab, style='Card.TLabel').grid(row=2 + 2 * r, column=0, sticky='w', pady=(6, 0))
            ttk.Entry(f, textvariable=var, width=46).grid(row=2 + 2 * r, column=1, sticky='we', pady=(6, 0), padx=(14, 0))
            ttk.Label(f, text=hint, style='Card.Dim.TLabel').grid(row=3 + 2 * r, column=1, sticky='w', padx=(14, 0))
        ttk.Button(f, text='Browse…', command=self.browse_ccss).grid(row=6, column=2, padx=(8, 0), pady=(6, 0))
        ttk.Label(f, text='Password', style='Card.TLabel').grid(row=8, column=0, sticky='w', pady=(14, 0))
        pw = ttk.Frame(f, style='Card.TFrame'); pw.grid(row=8, column=1, sticky='w', padx=(14, 0), pady=(14, 0))
        self.l_pw = ttk.Label(pw, style='Card.Dim.TLabel'); self.l_pw.pack(side='left')
        ttk.Button(pw, text='Set password…', command=lambda: (self.save_settings(quiet=True), self.ask_password())).pack(side='left', padx=12)
        self.show_pw()
        bb = ttk.Frame(f, style='Card.TFrame'); bb.grid(row=9, column=0, columnspan=3, sticky='e', pady=(22, 0))
        def cancel():
            for v, x in zip((self.v_proj, self.v_pgen, self.v_ccss), saved): v.set(x)
            d.destroy()
        ttk.Button(bb, text='Cancel', command=cancel).pack(side='right')
        ttk.Button(bb, text='Save', style='Accent.TButton', command=lambda: (self.save_settings(), d.destroy())).pack(side='right', padx=8)
        d.bind('<Escape>', lambda *_: cancel()); d.protocol('WM_DELETE_WINDOW', cancel)
        self.place_over(d); dark_title(d); d.grab_set()
        return d

    def browse_ccss(self):
        f = filedialog.askopenfilename(title='CCSS file for your projector', filetypes=[('CCSS', '*.ccss'), ('All files', '*.*')])
        if f: self.v_ccss.set(f)

    def show_pw(self):
        ok = bool(sweeper.saved_password())
        if self.l_pw and self.l_pw.winfo_exists(): self.l_pw.configure(text='● password saved' if ok else '○ no password saved', foreground=GREEN if ok else DIM)

    def ask_password(self, then=None):
        self.save_settings(quiet=True)
        if not sweeper.JVC_HOST: self.dialog('Projector password', 'Enter the projector\'s address first.'); return
        d = tk.Toplevel(self); d.title('Projector password'); d.configure(bg=CARD); d.transient(self); d.resizable(False, False)
        f = ttk.Frame(d, style='Card.TFrame', padding=20); f.pack()
        tk.Frame(f, bg=ACCENT, height=3, width=60).pack(anchor='w', pady=(0, 12))
        ttk.Label(f, text='Projector password', style='Card.Title.TLabel', font=(F, 12, 'bold')).pack(anchor='w')
        ttk.Label(f, text='The network password for the projector at %s' % sweeper.JVC_HOST, style='Card.Hint.TLabel').pack(anchor='w', pady=(2, 0))
        v = tk.StringVar(); e = ttk.Entry(f, textvariable=v, show='•', width=40, font=(F, 11)); e.pack(fill='x', pady=12); e.focus_set()
        msg = ttk.Label(f, style='Card.Dim.TLabel', wraplength=360,
                        text='Kept in %s once the projector accepts it. Never written to a file.' % sweeper.keystore_name()); msg.pack(anchor='w')
        bb = ttk.Frame(f, style='Card.TFrame'); bb.pack(anchor='e', pady=(14, 0))
        def ok(*_):
            pw = v.get()
            if not pw: return
            msg.configure(text='Checking with the projector…', foreground=SUB); d.update()
            def work():
                try: r = sweeper.try_password(pw)
                except Exception as ex: r = ex
                self.q.put(('call', lambda: done(r)))
            threading.Thread(target=work, daemon=True).start()
        def done(r):
            if isinstance(r, Exception): msg.configure(text=str(r), foreground=RED); return
            if r is None: msg.configure(text='The projector refused that password.', foreground=RED); v.set(''); return
            d.destroy(); self.show_pw()
            self.say('Password accepted by the projector%s.' % (' and saved in ' + sweeper.keystore_name() if r == 'saved' else ' (no password store here: not saved)'), 'ok')
            if then: then()
        ttk.Button(bb, text='Cancel', command=d.destroy).pack(side='right')
        ttk.Button(bb, text='Save', style='Accent.TButton', command=ok).pack(side='right', padx=8)
        d.bind('<Return>', ok); d.bind('<Escape>', lambda *_: d.destroy())
        self.place_over(d); dark_title(d); d.grab_set()

    # ------------------------------------------------------------ running steps
    def chain(self, cmds, done=None, step=None):
        """run several commands one after the other, then done"""
        if not cmds: return done() if done else None
        self.run(cmds[0], done=lambda: self.chain(cmds[1:], done, step), step=step)

    def run(self, args, done=None, retry=None, step=None, quiet=False):
        if self.busy:
            if getattr(self, 'quiet', False) and not quiet:     # a background check is running: go right after it
                self.pending = lambda: self.run(args, done, retry, step, quiet)
            return
        self.quiet = quiet
        self.save_settings(quiet=True)
        self.busy = True; self.stopped = False; self.running = step; self.refresh()
        self.say('\n› ' + ' '.join(args), 'cmd')
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        self.proc = subprocess.Popen([PY, os.path.join(HERE, 'sweeper.py'), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, cwd=HERE, env=env, creationflags=NO_WINDOW, text=True, encoding='utf-8', errors='replace')
        self.out = []
        def reader(p):
            for line in p.stdout: self.q.put(('line', line.rstrip()))
            p.wait(); self.q.put(('end', p.returncode))
        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()
        self.after_run = (done, retry or (lambda: self.run(args, done, step=step, quiet=quiet)))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'call': val()
                elif kind == 'line':
                    self.out.append(val)
                    tag = ('err' if val.split(':')[0] in ('PROJECTOR', 'METER', 'PATTERN GENERATOR') else
                           'warn' if ('WARNING' in val or 'NOTE' in val) else 'ok' if ('DONE' in val or val.startswith('Saved') or 'put back' in val) else None)
                    self.say(val, tag)
                    if 'DONE' in val or 'baseline,' in val: self.refresh()
                else: self.finished(val)
        except queue.Empty: pass
        self.after(100, self.pump)

    def finished(self, code):
        self.busy = False; self.proc = None; self.running = None
        pending, self.pending = getattr(self, 'pending', None), None
        if pending and self.quiet:                              # the background check is over: start what was asked for
            self.finished_quiet(code); return pending()
        done, retry = self.after_run or (None, None)
        self.refresh()
        if self.stopped: return
        if code == 0:
            if done: done()
            return
        err = next((l for l in reversed(self.out) if l.split(':')[0] in ('PROJECTOR', 'METER', 'PATTERN GENERATOR')), None)
        if err and 'NEEDS PASSWORD' in err:
            self.ask_password(then=retry); return
        if err and err.startswith('PROJECTOR'): self.proj = ('err', err.split(': ', 1)[-1])
        self.refresh()
        if self.quiet: return
        self.nb.select(1)
        what = err.split(':')[0].title() if err else 'Something went wrong'
        self.dialog(what, err.split(': ', 1)[-1] if err else (self.out[-1] if self.out else 'It stopped with an error.'), kind='error')

    def finished_quiet(self, code):
        if code == 0 and self.after_run and self.after_run[0]: self.after_run[0]()
        else:
            err = next((l for l in reversed(self.out) if l.startswith('PROJECTOR')), None)
            if err and 'NEEDS PASSWORD' not in err: self.proj = ('err', err.split(': ', 1)[-1])
        self.refresh()

    def stop(self):
        if not self.proc: return
        self.stopped = True; self.kill(); self.say('Stopped.', 'warn')
        if self.session():
            self.after(500, lambda: self.run(['restore']))

    def kill(self):
        """stop the step and anything it started (spotread holds the meter otherwise)"""
        if os.name == 'nt': subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.proc.pid)], capture_output=True, creationflags=NO_WINDOW)
        else: self.proc.kill()

    def on_close(self):
        if self.busy and not self.dialog('Quit', 'A step is running. Stop it, put the projector settings back and quit?', ('Keep going', 'Quit'), 'warn'): return
        if self.proc:
            self.kill()
            if self.session(): subprocess.run([PY, os.path.join(HERE, 'sweeper.py'), 'restore'], cwd=HERE, creationflags=NO_WINDOW, timeout=60)
        self.destroy()

    # ------------------------------------------------------------ the steps
    def check(self, quiet=False):
        if self.busy: return
        def done():
            info = [l.strip() for l in self.out if l.startswith('  ')]
            warn = [l.split('WARNING: ', 1)[1] for l in info if 'WARNING' in l]
            self.proj = ('warn', ' '.join(warn)) if warn else ('ok', info[0].split(' (')[0] if info else 'projector')
            self.refresh()
        self.run(['check'], done, quiet=quiet)

    def since_ok(self):
        since = self.v_since.get().strip()
        try: dt.datetime.strptime(since, '%Y-%m-%d %H:%M'); return since
        except ValueError:
            self.dialog('LD Power 100 since', 'Enter when LD Power was set to 100 at the top of the steps, like 2026-12-29 18:30, or press Now there.')
            return None

    def session_cmds(self, new_if):
        """start a session when needed, and keep its LD Power time in step with the box"""
        S = self.session(); since = self.v_since.get().strip()
        if new_if(S): return [['new', dt.datetime.now().strftime('%Y-%m-%d_%H%M%S'), '--ld100-since', since]]
        return [['since', since]] if S.get('ld100_since') != since else []

    def place(self, text):
        return self.warm_ok() and self.dialog('Place the meter', text, ('Cancel', 'Measure'))

    def do_screen(self):
        if not self.since_ok() or not self.place('Put the meter on its stand facing the screen, aimed at the middle of the white window.'): return
        self.chain(self.session_cmds(lambda S: not S or S.get('sweep')) + [['baseline', '--pos', 'screen']], step=1)

    def do_beam(self):
        if not self.since_ok() or not self.place('Put the meter in the beam facing the lens, with the diffuser over the sensor, inside the white window and '
                                                 'not right at the lens.\n\nLeave it there until the sweep is finished.'): return
        self.chain(self.session_cmds(lambda S: not S) + [['baseline', '--pos', 'beam'], ['fit']], step=2)

    def do_sweep(self):
        if not self.since_ok() or not self.warm_ok(): return
        def done():
            if self.dialog('Sweep finished', 'Every aperture is calibrated and measured, and the projector settings are put back.', ('Close', 'Open report')):
                self.open_report()
        self.chain(self.session_cmds(lambda S: not S or len(S.get('sweep', {})) == len(APS)) +
                   [['sweep', '--temp', TEMPS[self.v_temp.get()]], ['report']], done, step=3)

    def do_restore(self): self.run(['restore'])

    def open_report(self):
        S = self.session()
        if not S: return
        for f in ('report.png', 'report.html'):
            p = os.path.join(sweeper.SESS_DIR, S['name'], f)
            if os.path.exists(p): os.startfile(p); return
        self.dialog('Report', 'Make the report first.')

    # ------------------------------------------------------------ state
    def session(self):
        try:
            with open(os.path.join(sweeper.SESS_DIR, 'current.txt')) as f: name = f.read().strip()
            with open(os.path.join(sweeper.SESS_DIR, name, 'session.json'), encoding='utf8') as f: return json.load(f)
        except (OSError, ValueError): return None

    def warm_min(self, S):
        try: return (dt.datetime.now() - dt.datetime.strptime(S['ld100_since'], '%Y-%m-%d %H:%M')).total_seconds() / 60
        except (KeyError, ValueError, TypeError): return None

    def warm_ok(self):
        m = self.warm_min({'ld100_since': self.v_since.get().strip()})
        if m is not None and m < sweeper.WARM_MIN:
            return self.dialog('Still warming up', 'LD Power has been at 100 for %d minutes. Readings count after %d.' % (m, sweeper.WARM_MIN),
                               ('Wait', 'Measure anyway'), 'warn')
        return True

    def tick(self):
        self.update_pill(); self.after(30000, self.tick)

    def update_pill(self):
        m = self.warm_min({'ld100_since': self.v_since.get().strip()}); p = getattr(self, 'proj', None)
        if self.busy: text, fg, bg = '●  Measuring…', '#9cc5f5', ACCENT_D
        elif p and p[0] == 'err': text, fg, bg = '●  Projector not answering · retry', RED, '#3a1d20'
        elif m is None: text, fg, bg = '●  Enter the LD Power time', SUB, BTN
        elif m < sweeper.WARM_MIN: text, fg, bg = '●  Warming up · %d min to go' % (sweeper.WARM_MIN - m), AMBER, '#3a2c17'
        else: text, fg, bg = '●  Ready · LD 100 for %d min' % m, GREEN, '#173a20'
        self.pill.configure(text=text, fg=fg, bg=bg)
        if m is not None and hasattr(self, 'l_warm'):
            self.l_warm.configure(text=('%d min at LD Power 100: ready to measure' % m) if m >= sweeper.WARM_MIN else
                                  ('%d min at LD Power 100: readings count in %d min' % (m, sweeper.WARM_MIN - m)), foreground=GREEN if m >= sweeper.WARM_MIN else AMBER)

    def refresh(self):
        S = self.session() or {}
        has = bool(S); B = S.get('baseline', {}); F = S.get('sweep', {})
        fitted = bool(S.get('fit')) or os.path.exists(os.path.join(sweeper.SESS_DIR, 'diffuser_correction.json'))
        report = has and os.path.exists(os.path.join(sweeper.SESS_DIR, S['name'], 'report.png'))
        p = getattr(self, 'proj', None)
        sub = {'ok': ('%s · connected' % (p or ('', ''))[1], GREEN), 'warn': ('⚠ ' + (p or ('', ''))[1], AMBER), 'err': ((p or ('', ''))[1], RED)}.get((p or [None])[0])
        self.l_sub.configure(text=sub[0] if sub else 'Diffuser correction, white calibration and contrast at every lens aperture', foreground=sub[1] if sub else SUB)
        if has and not self.v_since.get(): self.v_since.set(S.get('ld100_since', ''))
        shared = os.path.exists(os.path.join(sweeper.SESS_DIR, 'diffuser_correction.json'))
        done = {1: 'screen' in B, 2: 'beam' in B and bool(S.get('fit')), 3: len(F) == len(APS)}
        able = {1: True, 2: 'screen' in B, 3: fitted}
        btns = {1: self.b_screen, 2: self.b_beam, 3: self.b_sweep}
        nxt = next((n for n in (1, 2, 3) if able[n] and not done[n]), None)
        if nxt == 1 and shared and not has: nxt = 3
        for n, st in self.steps.items():
            st.set('run' if self.running == n else 'done' if done[n] else 'ready' if able[n] else 'locked')
            btns[n].configure(state='normal' if able[n] and not self.busy else 'disabled', style='Accent.TButton' if n == nxt else 'TButton')
        if S.get('fit'): self.l_corr.configure(text='Uses the diffuser correction made in this session.')
        elif shared:
            try:
                with open(os.path.join(sweeper.SESS_DIR, 'diffuser_correction.json'), encoding='utf8') as f: made = json.load(f).get('made', '')[:16]
            except (OSError, ValueError): made = ''
            self.l_corr.configure(text='Uses the saved diffuser correction from %s. Steps 1 and 2 make a new one.' % made)
        else: self.l_corr.configure(text='')
        self.b_open.configure(state='normal' if report and not self.busy else 'disabled')
        self.b_restore.configure(state='normal' if has and not self.busy else 'disabled')
        self.b_stop.configure(state='normal' if self.busy else 'disabled')
        # tiles
        f0, fl = F.get('0'), F.get(str(APS[-1]))
        tile = lambda k, v, n='': (self.tiles[k][0].configure(text=v), self.tiles[k][1].configure(text=n))
        tile('done', '%d / %d' % (len(F), len(APS)), 'calibrated to D65' if F else 'after the sweep')
        tile('c0', '{:,}:1'.format(f0['contrast']) if f0 and f0['contrast'] else '—', 'aperture 0')
        tile('c15', '{:,}:1'.format(fl['contrast']) if fl and fl['contrast'] else '—', 'aperture %d' % APS[-1])
        if S.get('fit'):
            m = max(S['fit']['check'], key=lambda r: r['diffuser_shift_dE'])
            tile('shift', '%.1f → 0' % m['diffuser_shift_dE'], 'largest, on %s (dE ITP)' % m['color'])
        else: tile('shift', '—', 'after steps 1 and 2')
        # table
        self.tv.delete(*self.tv.get_children())
        w0 = (f0 or {}).get('W', [0, 0])[1]
        for i, ap in enumerate(APS):
            f = F.get(str(ap)); tags = ['odd'] if i % 2 else []
            if f: self.tv.insert('', 'end', tags=tags, values=(ap, ' · '.join(map(str, f['gains'])), '%.2f → %.2f' % (f['dE_start'], f['white_dE']),
                                                              '{:,}:1'.format(f['contrast']) if f['contrast'] else '—',
                                                              '%.0f%%' % (100 * f['W'][1] / w0) if w0 else '', f['status']))
            else: self.tv.insert('', 'end', tags=tags + ['todo'], values=(ap, '', '', '', '', ''))
        self.pb.configure(value=len(F))
        self.F = F; self.draw_chart(); self.update_pill()

    def draw_chart(self):
        c = self.chart; c.delete('all'); F = getattr(self, 'F', {})
        w, h = max(c.winfo_width(), 300), int(c['height']); L, R, T, B = 64, 16, 14, 28
        X = lambda i: L + i * (w - L - R) / (len(APS) - 1)
        for i, ap in enumerate(APS): c.create_text(X(i), h - 10, text=str(ap), fill=DIM, font=(F_, 9))
        pts = [(i, F[str(ap)]['contrast']) for i, ap in enumerate(APS) if str(ap) in F and F[str(ap)]['contrast']]
        if not pts:
            c.create_line(L, h - B, w - R, h - B, fill=LINE)
            c.create_text((L + w - R) / 2, (h - B) / 2, text='Contrast shows here as each aperture is done', fill=DIM, font=(F_, 10)); return
        hi = max(v for _, v in pts) * 1.15; e = 10 ** math.floor(math.log10(hi)); step = next(m * e for m in (1, 2, 2.5, 5, 10) if hi / (m * e) <= 4)
        top = step * math.ceil(hi / step); Y = lambda v: T + (top - v) / top * (h - T - B)
        v = 0
        while v <= top + 1e-9:
            c.create_line(L, Y(v), w - R, Y(v), fill=LINE if v else '#3a424e')
            c.create_text(L - 10, Y(v), text='{:,.0f}'.format(v), fill=DIM, anchor='e', font=(F_, 9)); v += step
        xy = [(X(i), Y(v)) for i, v in pts]
        if len(xy) > 1:
            c.create_polygon(*[q for p in xy for q in p], xy[-1][0], Y(0), xy[0][0], Y(0), fill='#17304f', outline='')
            c.create_line(*[q for p in xy for q in p], fill=ACCENT, width=3, smooth=False, capstyle='round', joinstyle='round')
        for (x, y), (i, v) in zip(xy, pts):
            c.create_oval(x - 4.5, y - 4.5, x + 4.5, y + 4.5, fill=ACCENT, outline=CARD, width=2)
        x, y = xy[-1]; c.create_text(x, y - 14, text='{:,}'.format(pts[-1][1]), fill=INK, font=(F_, 9, 'bold'), anchor='s' if x < w - 60 else 'se')

    def say(self, text, tag=None):
        self.log.configure(state='normal'); self.log.insert('end', text + '\n', tag or ()); self.log.see('end'); self.log.configure(state='disabled')


F_ = F

if __name__ == '__main__':
    App().mainloop()
