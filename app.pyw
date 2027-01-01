"""JVC NZ Aperture Sweeper: the app. Double-click to open (or: pythonw app.pyw).

The window runs sweeper.py for each step and shows its progress. Settings go to config.json; the
projector's password goes to the system password store (Windows Credential Manager), never to a file.
"""
import ctypes, datetime as dt, importlib, importlib.util, json, math, os, queue, re, site, subprocess, sys, threading, time, webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont

VERSION = '1.0.1'
RES = os.path.dirname(os.path.abspath(__file__))         # the app's own files
EXE = bool(getattr(sys, 'frozen', False))                # running as the single .exe: its own files are temporary, so settings and results live elsewhere
HERE = os.environ.get('SWEEP_HOME') or (os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'JVC NZ Aperture Sweeper') if EXE else RES)
if EXE:
    os.makedirs(HERE, exist_ok=True); os.environ['SWEEP_HOME'] = HERE

def as_tool():
    """the .exe started by its own window to do one step: be sweeper.py, and talk through the pipes the window gave it"""
    import msvcrt
    k = ctypes.WinDLL('kernel32'); k.GetStdHandle.restype = ctypes.c_void_p
    for name, num, mode in (('stdin', -10, 'r'), ('stdout', -11, 'w'), ('stderr', -12, 'w')):
        h = k.GetStdHandle(num) if getattr(sys, name) is None else None
        if h and h != ctypes.c_void_p(-1).value:
            try: setattr(sys, name, open(msvcrt.open_osfhandle(h, os.O_RDONLY if mode == 'r' else 0), mode, encoding='utf-8', errors='replace', buffering=1))
            except OSError: pass
    for name in ('stdout', 'stderr'):
        if getattr(sys, name) is None: setattr(sys, name, open(os.devnull, 'w'))
    import sweeper
    k.SetDllDirectoryW(None)                             # spotread and Edge must not pick up this app's libraries
    sys.argv = ['sweeper', *sys.argv[2:]]; sweeper.main()
if EXE and sys.argv[1:2] == ['--tool']: as_tool(); sys.exit()


def missing_packages():
    if EXE: return []
    return [p for m, p in (('numpy', 'numpy'), ('keyring', 'keyring'), ('PIL', 'pillow')) if importlib.util.find_spec(m) is None]

def get_packages(names):
    """the very first launch: three free Python packages are needed; get them with one click. True when they are in"""
    w = tk.Tk(); w.title('JVC NZ Aperture Sweeper'); w.configure(bg='#161b22', padx=34, pady=28); w.resizable(False, False)
    L = lambda t, size, col, bold='normal', pad=0: (lambda l: (l.pack(anchor='w', pady=(pad, 0)), l)[1])(tk.Label(w, text=t, bg='#161b22', fg=col, font=('Segoe UI', size, bold), wraplength=430, justify='left'))
    L('One thing before the first start', 15, '#f4f6f9', 'bold')
    msg = L('The app needs %d free Python packages: %s. This gets them from the internet, once. It takes about a minute.' % (len(names), ', '.join(names)), 10, '#a3acb9', pad=8)
    b = tk.Button(w, text='Get them and start', bg='#3987e5', fg='white', activebackground='#4d97ef', activeforeground='white', disabledforeground='#a3acb9',
                  relief='flat', bd=0, padx=18, pady=8, font=('Segoe UI', 10, 'bold'), cursor='hand2'); b.pack(anchor='w', pady=(20, 0))
    res = {}
    def work():
        r = subprocess.run([sys.executable.replace('pythonw.exe', 'python.exe'), '-m', 'pip', 'install', '--disable-pip-version-check', '-r', os.path.join(RES, 'requirements.txt')],
                           capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        res['r'] = r
    def poll():
        if 'r' not in res: w.after(150, poll); return
        r = res.pop('r')
        if r.returncode == 0 and site.ENABLE_USER_SITE: site.addsitedir(site.getusersitepackages())     # pip may just have made this folder
        importlib.invalidate_caches()
        if not missing_packages(): res['ok'] = True; w.destroy(); return
        if r.returncode == 0 and not os.environ.get('SWEEP_RESTARTED'):       # they are in, but this Python cannot see them: a new one can
            subprocess.Popen([sys.executable, os.path.abspath(__file__)], env=dict(os.environ, SWEEP_RESTARTED='1')); w.destroy(); return
        msg.configure(text='That did not work. Is this computer online?\n\n' + ((r.stderr or r.stdout).strip().splitlines() or ['No reason given.'])[-1][:300], fg='#eb6263')
        b.configure(state='normal', text='Try again')
    def go():
        b.configure(state='disabled', text='Getting them…'); threading.Thread(target=work, daemon=True).start(); poll()
    b.configure(command=go); w.go = go
    w.update_idletasks(); w.geometry('+%d+%d' % ((w.winfo_screenwidth() - w.winfo_reqwidth()) // 2, w.winfo_screenheight() // 3)); w.mainloop()
    return bool(res.get('ok'))

if missing_packages() and not get_packages(missing_packages()): sys.exit()
from PIL import Image, ImageDraw, ImageTk  # noqa: E402

CONFIG = os.environ.get('SWEEP_CONFIG', os.path.join(HERE, 'config.json'))

def set_aside():
    """keep an unreadable settings file under another name"""
    os.replace(CONFIG, CONFIG + '.unreadable')

def settings_trouble(text):
    """the settings file cannot be read: say so instead of not opening. 'again', 'fresh' or None"""
    w = tk.Tk(); w.title('JVC NZ Aperture Sweeper'); w.configure(bg='#161b22', padx=34, pady=28); w.resizable(False, False); res = {}
    tk.Label(w, text='The settings file has a mistake in it', bg='#161b22', fg='#f4f6f9', font=('Segoe UI', 15, 'bold')).pack(anchor='w')
    tk.Label(w, text=text + '\n\nFix it and try again, or start with new settings. The old file is kept.', bg='#161b22', fg='#a3acb9', font=('Segoe UI', 10), wraplength=480, justify='left').pack(anchor='w', pady=(8, 20))
    r = tk.Frame(w, bg='#161b22'); r.pack(anchor='w'); w.press = {}
    for t, v, bg in (('Try again', 'again', '#3987e5'), ('New settings', 'fresh', '#232a34'), ('Open the file', None, '#232a34')):
        go = (lambda v=v: (res.update(v=v), w.destroy())) if v else (lambda: subprocess.Popen(['notepad', CONFIG]))
        tk.Button(r, text=t, command=go, bg=bg, fg='white', activebackground='#4d97ef', activeforeground='white', relief='flat', bd=0, padx=16, pady=7, font=('Segoe UI', 10, 'bold'), cursor='hand2').pack(side='left', padx=(0, 8)); w.press[t] = go
    w.update_idletasks(); w.geometry('+%d+%d' % ((w.winfo_screenwidth() - w.winfo_reqwidth()) // 2, w.winfo_screenheight() // 3)); w.mainloop()
    return res.get('v')

sys.path.insert(0, RES)
while True:
    try: import sweeper; break  # noqa: E402
    except ValueError as e:
        if type(e).__name__ != 'ConfigError': raise
        what = settings_trouble(str(e))
        if not what: sys.exit()
        if what == 'fresh': set_aside()

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PY = sys.executable.replace('pythonw.exe', 'python.exe')
TOOL = [sys.executable, '--tool'] if EXE else [PY, os.path.join(RES, 'sweeper.py')]
if EXE: os.environ['PYINSTALLER_RESET_ENVIRONMENT'] = '1'      # a step unpacks its own copy, so it can still put things back if the window goes away
APS = sweeper.APERTURES
MODES = {'Custom1': 'custom1', 'Custom2': 'custom2'}    # the one mode whose gains are changed, from High Bright
WHITES = sweeper.WHITES

# the report's palette
BG, CARD, FIELD, LINE, BTN, BTN_H, OFF = '#0e1116', '#161b22', '#0b0e13', '#262d37', '#232a34', '#2d3542', '#1a2028'
INK, SUB, DIM = '#f4f6f9', '#a3acb9', '#6b7685'
ACCENT, ACCENT_H, ACCENT_D = '#3987e5', '#4d97ef', '#1d3d66'
GREEN, AMBER, RED = '#2fbf4a', '#f0a03c', '#eb6263'
F = 'Segoe UI'

# what each step does on its own, in order: (key the tool reports, what it is)
SUBS = {
    1: [('pgen', 'PGenerator to BT.2020, RGB 0-255'), ('connect', 'Connect to the projector'), ('setup', 'BT.2020, High Bright, gains and offsets 0'),
        ('aim', 'Aim the meter'), ('read', 'Read white, red, green and blue, twice'), ('restore', 'Restore the projector\'s settings')],
    2: [('pgen', 'PGenerator to BT.2020, RGB 0-255'), ('connect', 'Connect to the projector'), ('setup', 'BT.2020, High Bright, gains and offsets 0'),
        ('aim', 'Place the meter'), ('read', 'Read white, red, green and blue, twice'), ('restore', 'Restore the projector\'s settings'),
        ('fit', 'Make the diffuser correction')],
    3: [('pgen', 'PGenerator to BT.2020, RGB 0-255'), ('connect', 'Connect to the projector'), ('gaintest', 'BT.2020, High Bright, gains and offsets 0'),
        ('aperture', 'Calibrate white, measure contrast, brightness and gamut'), ('restore', 'Restore the projector\'s settings'),
        ('report', 'Make the report')],
}


FILTERS = {'Out of the light': 'out', 'In the light': 'in'}
def read_config():
    try:
        with open(CONFIG, encoding='utf-8-sig') as f: return json.load(f)
    except (OSError, ValueError): return {}


def dark_title(win):
    """Windows 11: dark title bar in the window's own color"""
    try:
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)
        for attr, val in ((20, 1), (35, 0x16110e), (36, 0xf9f6f4)):
            v = ctypes.c_int(val); ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), 4)
    except Exception: pass


def desktop(win):
    """x, y, width, height of the desktop without the taskbar"""
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0): return r.left, r.top, r.right - r.left, r.bottom - r.top     # SPI_GETWORKAREA
        except Exception: pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight() - 60

def calm_resize(win):
    """Tk has Windows repaint every control in full whenever anything changes size: about 100 ms a step while the window
    is dragged. Each control redraws what it needs by itself, so turn that off (for this app only)"""
    if os.name != 'nt': return
    try:
        import ctypes
        u = ctypes.windll.user32; get, put = u.GetClassLongPtrW, u.SetClassLongPtrW
        get.restype = ctypes.c_size_t; get.argtypes = [ctypes.c_void_p, ctypes.c_int]
        put.restype = ctypes.c_size_t; put.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t]
        for h in (int(win.wm_frame(), 16), win.winfo_id()): put(h, -26, get(h, -26) & ~3)      # GCL_STYLE without CS_HREDRAW, CS_VREDRAW
    except Exception: pass

# ---------------------------------------------------------------- smooth rounded shapes (drawn large, then shrunk)
_IMG = {}
def _rgb(h): return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
def rimg(w, h, r, fill, outline=None, width=1):
    key = ('r', w, h, r, fill, outline, width)
    if key not in _IMG:
        k = 4; im = Image.new('RGBA', (w * k, h * k), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=r * k, fill=_rgb(fill) + (255,),
                            outline=(_rgb(outline) + (255,)) if outline else None, width=width * k if outline else 0)
        _IMG[key] = ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))
    return _IMG[key]

def corner_imgs(r, fill, outline):
    """a rounded panel's corners: top left, top right, bottom left, bottom right"""
    key = ('k', r, fill, outline)
    if key not in _IMG:
        k = 4; n = 2 * r + 2; im = Image.new('RGBA', (n * k, n * k), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, n * k - 1, n * k - 1), radius=r * k, fill=_rgb(fill) + (255,), outline=_rgb(outline) + (255,), width=k)
        im = im.resize((n, n), Image.LANCZOS)
        _IMG[key] = [ImageTk.PhotoImage(im.crop((x, y, x + r, y + r))) for y in (0, n - r) for x in (0, n - r)]
    return _IMG[key]

def circle_img(state, size=26):
    key = ('c', state, size)
    if key not in _IMG:
        k = 4; s = size * k; im = Image.new('RGBA', (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im); m = 2 * k
        if state == 'done':
            d.ellipse((m, m, s - m, s - m), fill=_rgb(GREEN))
            d.line([(s * .3, s * .52), (s * .44, s * .66), (s * .71, s * .37)], fill=_rgb(BG), width=int(2.6 * k), joint='curve')
        elif state == 'run': d.ellipse((m, m, s - m, s - m), fill=_rgb(AMBER))
        elif state == 'fail': d.ellipse((m, m, s - m, s - m), fill=_rgb(RED))
        else: d.ellipse((m, m, s - m, s - m), outline=_rgb(ACCENT if state == 'ready' else LINE), width=2 * k)
        _IMG[key] = ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))
    return _IMG[key]

def small_img(state, angle=0, size=16):
    """substep markers: pending dot, done tick, failed cross, and the spinner's frames"""
    key = ('s', state, angle, size)
    if key not in _IMG:
        k = 4; s = size * k; im = Image.new('RGBA', (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        if state == 'spin':
            d.ellipse((2 * k, 2 * k, s - 2 * k, s - 2 * k), outline=_rgb(LINE), width=2 * k)
            d.arc((2 * k, 2 * k, s - 2 * k, s - 2 * k), angle, angle + 100, fill=_rgb(ACCENT), width=2 * k)
        elif state == 'done':
            d.line([(s * .22, s * .52), (s * .42, s * .72), (s * .8, s * .3)], fill=_rgb(GREEN), width=int(2.2 * k), joint='curve')
        elif state == 'todo': d.ellipse((2.5 * k, 2.5 * k, s - 2.5 * k, s - 2.5 * k), outline=_rgb(ACCENT), width=int(1.6 * k))
        elif state == 'fail':
            d.line([(s * .28, s * .28), (s * .72, s * .72)], fill=_rgb(RED), width=2 * k); d.line([(s * .72, s * .28), (s * .28, s * .72)], fill=_rgb(RED), width=2 * k)
        else: d.ellipse((s * .38, s * .38, s * .62, s * .62), fill=_rgb(LINE))
        _IMG[key] = ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))
    return _IMG[key]

def small_dot():
    key = ('dot',)
    if key not in _IMG:
        k = 4; s = 12 * k; im = Image.new('RGBA', (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.ellipse((0, 0, s - 1, s - 1), fill=_rgb(CARD)); d.ellipse((2 * k, 2 * k, s - 2 * k - 1, s - 2 * k - 1), fill=_rgb(ACCENT))
        _IMG[key] = ImageTk.PhotoImage(im.resize((12, 12), Image.LANCZOS))
    return _IMG[key]


def icon_img(name, color, size=14):
    key = ('i', name, color, size)
    if key not in _IMG:
        k = 8; s = size * k; im = Image.new('RGBA', (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im); c = s / 2; col = _rgb(color) + (255,)
        if name == 'dot': d.ellipse((c - 3.5 * k, c - 3.5 * k, c + 3.5 * k, c + 3.5 * k), fill=col)
        elif name == 'stop': d.rounded_rectangle((c - 4.5 * k, c - 4.5 * k, c + 4.5 * k, c + 4.5 * k), radius=1.5 * k, fill=col)
        elif name == 'gear':
            pts = []
            for i in range(8):                    # eight teeth
                for da, r in ((-15, 5.0), (-10, 6.8), (10, 6.8), (15, 5.0)):
                    t = math.radians(i * 45 + da); pts.append((c + r * k * math.cos(t), c + r * k * math.sin(t)))
            d.polygon(pts, fill=col); d.ellipse((c - 2.2 * k, c - 2.2 * k, c + 2.2 * k, c + 2.2 * k), fill=(0, 0, 0, 0))
        _IMG[key] = ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))
    return _IMG[key]


class RoundCard(tk.Frame):
    """a rounded panel; put widgets in .inner (background CARD). A plain frame with four corner pictures and
    four edge lines placed on it, so a resize only moves them: a canvas repainted everything, far too slowly"""
    def __init__(self, parent, bg=BG, fill=CARD, radius=14, pad=16, outline=LINE):
        super().__init__(parent, bg=fill); r = radius
        for k in (dict(relwidth=1, height=1), dict(relwidth=1, height=1, rely=1, y=-1), dict(relheight=1, width=1), dict(relheight=1, width=1, relx=1, x=-1)):
            tk.Frame(self, bg=outline).place(**k)
        for i, im in enumerate(corner_imgs(r, fill, outline)):
            right, low = i % 2, i // 2
            tk.Label(self, image=im, bg=bg, bd=0, highlightthickness=0, padx=0, pady=0).place(relx=right, rely=low, x=-r * right, y=-r * low, width=r, height=r)
        self.inner = tk.Frame(self, bg=fill); self.inner.pack(fill='both', expand=True, padx=pad, pady=pad)


class RoundButton(tk.Canvas):
    KINDS = {'primary': (ACCENT, ACCENT_H, 'white'), 'secondary': (BTN, BTN_H, INK), 'danger': (BTN, '#3a2226', RED),
             'chip': (BTN, BTN_H, SUB), 'chip-on': (ACCENT_D, ACCENT_D, INK)}
    def __init__(self, parent, text='', command=None, kind='secondary', bg=CARD, height=34, padx=16, radius=9, font=(F, 10, 'bold'), width=None, colors=None, icon=None):
        self.icon = icon
        self.f = tkfont.Font(font=font); self.padx, self.radius, self.font = padx, radius, font
        self.text, self.command, self.kind, self.state, self.colors = text, command, kind, 'normal', colors
        self.hover = self.pressed = False; self.fixed_w = width
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, height=height, width=self._width())
        self.bind('<Enter>', lambda e: self._set(hover=True)); self.bind('<Leave>', lambda e: self._set(hover=False, pressed=False))
        self.bind('<ButtonPress-1>', lambda e: self._set(pressed=True)); self.bind('<ButtonRelease-1>', self._release)
        self.draw()
    def _width(self): return self.fixed_w or self.f.measure(self.text) + 2 * self.padx + (20 if self.icon else 0)
    def _set(self, **k):
        for a, v in k.items(): setattr(self, a, v)
        self.draw()
    def _release(self, e):
        was = self.pressed; self._set(pressed=False)
        if was and self.state != 'disabled' and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self.command: self.command()
    def draw(self):
        w, h = int(self['width']), int(self['height']); self.delete('all')
        fill, hov, fg = self.colors or self.KINDS[self.kind]
        if self.state == 'disabled': fill, fg = OFF, DIM
        elif self.pressed: fill = ACCENT_D if self.kind == 'primary' else LINE
        elif self.hover: fill = hov
        self.create_image(0, 0, image=rimg(w, h, self.radius, fill), anchor='nw')
        # capitals centered: Tk centers the whole line, tails included, which sits a pixel low
        x = (w - self.f.measure(self.text) - (20 if self.icon else 0)) / 2
        if self.icon: self.create_image(round(x), h // 2 - 7, image=icon_img(self.icon, fg), anchor='nw'); x += 20
        self.create_text(x, h / 2 - 1, text=self.text, fill=fg, font=self.font, anchor='w')
        super().configure(cursor='hand2' if self.state != 'disabled' and self.command else '')
    def configure(self, cnf=None, **kw):
        st = kw.pop('state', None); style = kw.pop('style', None); kind = kw.pop('kind', None); text = kw.pop('text', None)
        colors = kw.pop('colors', None)
        if st: self.state = st
        if style: self.kind = 'primary' if style.startswith('Accent') else 'secondary'
        if kind: self.kind = kind
        if colors: self.colors = colors
        if text is not None: self.text = text; super().configure(width=self._width())
        if cnf or kw: super().configure(cnf, **kw)
        self.draw()
    def cget(self, key):
        return {'text': self.text, 'state': self.state}.get(key) if key in ('text', 'state') else super().cget(key)
    def invoke(self):
        if self.state != 'disabled' and self.command: self.command()


class RoundEntry(tk.Canvas):
    def __init__(self, parent, textvariable=None, width=160, bg=CARD, show=None, font=(F, 10), height=34):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, width=width, height=height)
        self.entry = tk.Entry(self, textvariable=textvariable, relief='flat', bd=0, bg=FIELD, fg=INK, insertbackground=INK,
                              disabledbackground=FIELD, highlightthickness=0, font=font, show=show or '', selectbackground=ACCENT)
        self.win = self.create_window(11, height / 2, window=self.entry, anchor='w', width=width - 22)
        self.focused = False; self.entry.bind('<FocusIn>', lambda e: self._f(True)); self.entry.bind('<FocusOut>', lambda e: self._f(False))
        self.bind('<Configure>', lambda e: self.draw()); self.draw()
    def _f(self, v): self.focused = v; self.draw()
    def draw(self):
        w, h = self.winfo_width() if self.winfo_width() > 4 else int(self['width']), int(self['height'])
        self.delete('bg'); self.create_image(0, 0, image=rimg(w, h, 8, FIELD, ACCENT if self.focused else LINE), anchor='nw', tags='bg'); self.tag_lower('bg')
        self.itemconfigure(self.win, width=w - 22)
    def get(self): return self.entry.get()


class Segmented(tk.Frame):
    """a row of chips, one chosen"""
    def __init__(self, parent, options, variable, bg=CARD, command=None):
        super().__init__(parent, bg=bg); self.var = variable; self.btns = {}; self.command = command
        for o in options:
            b = RoundButton(self, o, lambda o=o: self.pick(o), kind='chip', bg=bg, height=28, padx=12, radius=8, font=(F, 9, 'bold'))
            b.pack(side='left', padx=(0, 6)); self.btns[o] = b
        variable.trace_add('write', lambda *_: self.show()); self.show()
    def pick(self, o):
        self.var.set(o)
        if self.command: self.command(o)
    def show(self):
        for o, b in self.btns.items(): b.configure(kind='chip-on' if self.var.get() == o else 'chip')


class Bar(tk.Canvas):
    def __init__(self, parent, bg=CARD, height=6):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, height=height); self.v = 0; self.bind('<Configure>', lambda e: self.draw())
    def set(self, frac): self.v = max(0, min(1, frac)); self.draw()
    def draw(self):
        w, h = self.winfo_width(), int(self['height']); self.delete('all')
        if w < 10: return
        self.create_image(0, 0, image=rimg(w, h, h // 2, LINE), anchor='nw')
        fw = int(round(w * self.v))
        if fw >= h: self.create_image(0, 0, image=rimg(fw, h, h // 2, ACCENT), anchor='nw')


def styles(root):
    s = ttk.Style(root); s.theme_use('clam')
    root.option_add('*Font', (F, 10))
    s.configure('.', background=BG, foreground=INK, fieldbackground=FIELD, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                troughcolor=CARD, focuscolor=BG, selectbackground=ACCENT, selectforeground='white', insertcolor=INK, font=(F, 10))
    s.configure('TFrame', background=BG)
    for name, bg in (('', BG), ('Card.', CARD)):
        s.configure(name + 'TLabel', background=bg, foreground=INK)
        s.configure(name + 'Hint.TLabel', background=bg, foreground=SUB, font=(F, 9))
        s.configure(name + 'Dim.TLabel', background=bg, foreground=DIM, font=(F, 9))
        s.configure(name + 'Title.TLabel', background=bg, foreground=INK, font=(F, 11, 'bold'))
        s.configure(name + 'Section.TLabel', background=bg, foreground=DIM, font=(F, 9, 'bold'))
    s.configure('Treeview', background=CARD, fieldbackground=CARD, foreground=INK, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, rowheight=25, font=(F, 10))
    s.map('Treeview', background=[('selected', ACCENT_D)], foreground=[('selected', INK)])
    s.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    s.configure('Treeview.Heading', background=CARD, foreground=DIM, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD, relief='flat', font=(F, 9, 'bold'), padding=(4, 6))
    s.map('Treeview.Heading', background=[('active', CARD)])
    for o in ('Vertical.TScrollbar',):
        s.configure(o, background=BTN, troughcolor=CARD, bordercolor=CARD, arrowcolor=SUB, lightcolor=BTN, darkcolor=BTN, gripcount=0)
        s.map(o, background=[('active', BTN_H)])


def lab(parent, text='', style='Card.TLabel', **kw):
    return ttk.Label(parent, text=text, style=style, **kw)


class Step:
    """a numbered step: a status circle, a title, a hint, a row for its controls, and what it does on its own"""
    def __init__(self, parent, n, title, hint):
        self.n = n
        top = tk.Frame(parent, bg=CARD); top.pack(fill='x', pady=(14 if n > 1 else 0, 0))
        self.c = tk.Canvas(top, width=26, height=26, bg=CARD, highlightthickness=0); self.c.pack(side='left', anchor='n')
        txt = tk.Frame(top, bg=CARD); txt.pack(side='left', fill='x', expand=True, padx=(12, 0)); self.txt = txt
        self.title = lab(txt, title, 'Card.Title.TLabel'); self.title.pack(anchor='w')
        self.hint = lab(txt, hint, 'Card.Hint.TLabel', wraplength=340, justify='left') if hint else None
        if self.hint: self.hint.pack(anchor='w')
        self.row = tk.Frame(txt, bg=CARD); self.row.pack(fill='x', pady=(8, 0)); self.hint_on = True
        self.subs = tk.Frame(txt, bg=CARD)
        self.items = {}
        for key, text in SUBS[n]:
            r = tk.Frame(self.subs, bg=CARD); r.pack(fill='x', pady=1)
            ic = tk.Canvas(r, width=16, height=16, bg=CARD, highlightthickness=0); ic.pack(side='left', anchor='n', pady=2)
            body = tk.Frame(r, bg=CARD); body.pack(side='left', fill='x', expand=True, padx=(8, 0))
            l = lab(body, text, 'Card.Dim.TLabel'); l.pack(anchor='w')
            d = lab(body, '', 'Card.Dim.TLabel'); bar = Bar(body, height=5)
            self.items[key] = dict(icon=ic, label=l, detail=d, bar=bar, state='pending', shown_bar=False)
        self.state = None; self.set('locked'); self.reset()

    def set(self, state):
        if state == self.state: return
        self.c.delete('all'); self.c.create_image(0, 0, image=circle_img(state), anchor='nw')
        if state in ('ready', 'locked', 'run'):
            self.c.create_text(13, 13, text=str(self.n), fill=BG if state == 'run' else (INK if state == 'ready' else DIM), font=(F, 10, 'bold'))
        self.title.configure(foreground=DIM if state == 'locked' else INK)
        self.state = state

    def reset(self):
        for it in self.items.values():
            self.mark(it, 'pending'); it['detail'].configure(text=''); it['detail'].pack_forget(); it['bar'].pack_forget(); it['shown_bar'] = False

    def show_hint(self, on):
        if not self.hint or on == self.hint_on: return
        if on: self.hint.pack(anchor='w', before=self.row)
        else: self.hint.pack_forget()
        self.hint_on = on

    def show_subs(self, on):
        if on: self.subs.pack(fill='x', pady=(10, 0))
        else: self.subs.pack_forget()

    def mark(self, it, state, angle=0):
        it['state'] = state
        it['icon'].delete('all'); it['icon'].create_image(0, 0, image=small_img('spin' if state == 'active' else state, angle), anchor='nw')
        it['label'].configure(foreground={'active': INK, 'done': SUB, 'fail': RED}.get(state, DIM))

    def activate(self, key):
        keys = [k for k, _ in SUBS[self.n]]; i = keys.index(key)
        for k in keys[:i]:
            it = self.items[k]
            if it['state'] != 'done': self.mark(it, 'done'); it['detail'].pack_forget(); it['bar'].pack_forget(); it['shown_bar'] = False
        if self.items[key]['state'] != 'active': self.mark(self.items[key], 'active')

    def detail(self, key, text, frac=None):
        it = self.items[key]
        it['detail'].configure(text=text, foreground=SUB)
        if text: it['detail'].pack(anchor='w')
        if frac is not None:
            if not it['shown_bar']: it['bar'].pack(fill='x', pady=(4, 2)); it['shown_bar'] = True
            it['bar'].set(frac)

    def active_key(self):
        return next((k for k, _ in SUBS[self.n] if self.items[k]['state'] == 'active'), None)

    def finish(self, ok):
        for k, _ in SUBS[self.n]:
            it = self.items[k]
            if ok: self.mark(it, 'done'); it['detail'].pack_forget(); it['bar'].pack_forget(); it['shown_bar'] = False
            elif it['state'] == 'active': self.mark(it, 'fail')


def error_line(out):
    """(kind, text) of the tool's error, or (None, '')"""
    for l in reversed(out):
        for k in ('PROJECTOR', 'METER', 'PATTERN GENERATOR'):
            if l.startswith(k): return k, l[len(k):].lstrip(': ')
    return None, ''


class Setup:
    """everything needed before measuring, on one page; each line looks for itself and turns green when it is ready"""
    ROWS = (('projector', 'Projector'), ('pgen', 'Pattern generator'), ('argyll', 'ArgyllCMS'), ('meter', 'Meter'), ('ccss', 'Correction file'))

    def __init__(self, app, first):
        self.app, self.gen, self.state, self.angle, self.jobs, self.running = app, {}, {}, 0, {}, {}
        c = read_config()
        self.v_proj, self.v_pgen = tk.StringVar(value=c.get('projector', '')), tk.StringVar(value=c.get('pgenerator', ''))
        self.spotread, self.ccss = c.get('spotread', ''), c.get('ccss', ''); self.meters = []; self.v_meter = tk.StringVar(value=c.get('meter', '')); self.model = ''
        d, f = app._dlg('Welcome. Let\'s get set up' if first else 'Settings'); self.d = d
        lab(f, 'Each line turns green when it is ready. The app finds what it can by itself.', 'Card.Hint.TLabel').pack(anchor='w', pady=(3, 6))
        self.rows = {}
        for key, title in self.ROWS:
            r = tk.Frame(f, bg=CARD); r.pack(fill='x', pady=(12, 0))
            ic = tk.Canvas(r, width=16, height=16, bg=CARD, highlightthickness=0); ic.pack(side='left', anchor='n', pady=9)
            lab(r, title, 'Card.TLabel', font=(F, 10, 'bold'), width=17).pack(side='left', anchor='n', padx=(10, 0), pady=7)
            body = tk.Frame(r, bg=CARD); body.pack(side='left', fill='x', expand=True)
            top = tk.Frame(body, bg=CARD); top.pack(fill='x')
            st = lab(body, '', 'Card.Dim.TLabel', wraplength=430, justify='left'); st.pack(anchor='w', pady=(3, 0))
            self.rows[key] = dict(icon=ic, top=top, status=st)
        t = self.rows['projector']['top']
        RoundEntry(t, self.v_proj, width=200).pack(side='left')
        self.b_find = RoundButton(t, 'Find it', lambda: self.find('projector')); self.b_find.pack(side='left', padx=8)
        self.b_pw = RoundButton(t, 'Enter password…', lambda: app.ask_password(then=lambda: self.look('projector'), host=self.v_proj.get().strip()))
        t = self.rows['pgen']['top']
        RoundEntry(t, self.v_pgen, width=200).pack(side='left')
        self.b_findp = RoundButton(t, 'Find it', lambda: self.find('pgen')); self.b_findp.pack(side='left', padx=8)
        t = self.rows['argyll']['top']
        self.l_argyll = lab(t, ''); self.l_argyll.pack(side='left', pady=7)
        self.b_get = RoundButton(t, 'Download page', lambda: webbrowser.open(sweeper.ARGYLL_URL), kind='primary')
        self.b_browse = RoundButton(t, 'Browse…', self.browse_argyll); self.b_browse.pack(side='right')
        self.l_meter = lab(self.rows['meter']['top'], ''); self.l_meter.pack(anchor='w', pady=7)
        t = self.rows['ccss']['top']
        self.l_ccss = lab(t, '', wraplength=320, justify='left'); self.l_ccss.pack(side='left', pady=7)
        RoundButton(t, 'Choose…', self.choose_ccss).pack(side='right')
        lab(f, 'Version %s. Not fully tested. Use at your own risk, with no warranty. Not made or supported by JVC.' % VERSION, 'Card.Dim.TLabel').pack(anchor='w', pady=(20, 0))
        bb = tk.Frame(f, bg=CARD); bb.pack(fill='x', pady=(12, 0))
        self.b_save = RoundButton(bb, 'Save', self.save, kind='primary'); self.b_save.pack(side='right')
        RoundButton(bb, 'Later' if first else 'Cancel', d.destroy).pack(side='right', padx=8)
        if not first: RoundButton(bb, 'Results folder', app.open_folder).pack(side='left')
        d.bind('<Escape>', lambda *_: d.destroy())
        self.v_proj.trace_add('write', lambda *_: self.soon('projector')); self.v_pgen.trace_add('write', lambda *_: self.soon('pgen'))
        for key, _ in self.ROWS: self.mark(key, 'pending', '')
        for key in ('projector', 'pgen', 'argyll'):
            if first and not sweeper.SIM and key != 'argyll' and not (self.v_proj if key == 'projector' else self.v_pgen).get().strip(): self.find(key)      # a first start: look right away
            else: self.look(key)
        self.show_ccss(); self.spin(); d.after(3000, self.watch)
        app.place_over(d); dark_title(d); d.grab_set()

    # -------- status
    def mark(self, key, state, text=None):
        self.state[key] = state; r = self.rows[key]
        r['icon'].delete('all'); r['icon'].create_image(0, 0, image=small_img({'active': 'spin', 'todo': 'todo'}.get(state, state), self.angle), anchor='nw')     # todo: not done yet, nothing wrong
        if text is not None: r['status'].configure(text=text, foreground={'done': GREEN, 'fail': AMBER, 'todo': SUB}.get(state, DIM))
        missing = [n for n, _ in self.ROWS if self.state.get(n) != 'done']
        self.b_save.configure(text='Save')
    def spin(self):
        if not self.d.winfo_exists(): return
        self.angle = (self.angle + 30) % 360
        for k, s in self.state.items():
            if s == 'active': c = self.rows[k]['icon']; c.delete('all'); c.create_image(0, 0, image=small_img('spin', self.angle), anchor='nw')
        self.d.after(80, self.spin)
    def soon(self, key):
        """look again once typing stops"""
        if self.jobs.get(key): self.d.after_cancel(self.jobs[key])
        self.gen[key] = self.gen.get(key, 0) + 1; self.mark(key, 'pending', ''); self.jobs[key] = self.d.after(900, lambda: self.look(key))
    def back(self, key, work, done, ended=None):
        """work in the background; its answer counts only if nothing newer was asked and the window is still open.
        ended is called either way"""
        g = self.gen[key] = self.gen.get(key, 0) + 1; self.running[key] = self.running.get(key, 0) + 1
        def finish(r):
            self.running[key] -= 1
            if not self.d.winfo_exists(): return
            if ended: ended()
            if self.gen[key] == g: done(r)
        def go():
            try: r = work()
            except Exception as e: r = e
            self.app.q.put(('call', lambda: finish(r)))
        threading.Thread(target=go, daemon=True).start()
    def watch(self):
        """plugging the meter in or unzipping Argyll is noticed without a click"""
        if not self.d.winfo_exists(): return
        if 'todo' in (self.state.get('argyll'), self.state.get('meter')) and not self.running.get('argyll'): self.look('argyll', quiet=True)
        self.d.after(3000, self.watch)

    def look(self, key, quiet=False):
        self.jobs[key] = None
        if key == 'projector':
            h = self.v_proj.get().strip(); self.b_pw.pack_forget()
            if not h: self.mark(key, 'todo', 'Turn on network control in the projector\'s menu, then press Find it, or type its address from that menu.'); return
            self.mark(key, 'active', 'Looking for it… (up to 10 seconds)'); self.back(key, lambda: sweeper.probe_projector(h), self.got_projector)
        elif key == 'pgen':
            h = self.v_pgen.get().strip()
            if not h: self.mark(key, 'todo', 'The PGenerator that puts up the test patterns. Press Find it, or type its address.'); return
            self.mark(key, 'active', 'Looking for it…')
            self.back(key, lambda: sweeper.probe_pgen(h), lambda ok: self.mark(key, 'done' if ok is True else 'fail', 'Answering. Its picture has to be showing on the projector when you measure.' if ok is True else
                                                                               'Not answering. Is it switched on? If it is, restart it.'))
        else:
            if not quiet: self.mark('argyll', 'active', 'Looking for it…')
            path = os.path.expandvars(self.spotread)
            def work():
                p = path if path and os.path.exists(path) else sweeper.find_spotread()
                return (p,) + sweeper.argyll_info(p)
            self.back('argyll', work, self.got_argyll)

    def got_projector(self, r):
        state, text = r if isinstance(r, tuple) else ('none', str(r))
        if state == 'password': self.b_pw.pack(side='left')
        if state == 'ok':
            self.model = text; self.suggest_ccss()
        self.mark('projector', 'done' if state == 'ok' else 'fail', '%s, connected' % text if state == 'ok' else text)

    def got_argyll(self, r):
        path, ver, self.meters = r if isinstance(r, tuple) else ('', None, [])
        if not ver and sweeper.SIM: path, ver = 'simulated', '-'
        if ver:
            self.found_spotread = path; self.b_get.pack_forget()
            self.l_argyll.configure(text='Version %s' % ver)
            self.mark('argyll', 'done', 'Reads the meter. %s' % ('The copy that comes with JVC\'s AutoCal.' if 'JVCKENWOOD' in path.upper() else path))
        else:
            self.found_spotread = ''; self.l_argyll.configure(text='Not found'); self.b_get.pack(side='right', padx=(8, 0), before=self.b_browse)
            self.mark('argyll', 'todo', 'The free program that reads the meter. Get it from its download page and unzip it, in Downloads for example. It is then found by itself.')
        self.show_meters(bool(ver))

    def show_meters(self, argyll):
        t = self.rows['meter']['top']; names = [m['name'] for m in self.meters]
        for w in t.winfo_children()[1:]: w.destroy()
        if not argyll: self.l_meter.configure(text='—'); self.mark('meter', 'pending', 'Needs ArgyllCMS first.'); return
        if not names: self.l_meter.configure(text='None connected'); self.mark('meter', 'todo', 'Plug it in to USB, and close any other calibration software. It is then found by itself.'); return
        if len(names) == 1:
            self.v_meter.set(''); self.l_meter.configure(text=names[0]); self.mark('meter', 'done', 'Connected'); return
        if self.v_meter.get() not in names: self.v_meter.set(names[0])
        self.l_meter.configure(text='%d connected. Use:' % len(names))
        for n in names: Segmented(t, [n], self.v_meter).pack(anchor='w', pady=(0, 4))
        self.mark('meter', 'done', 'Both readings of a correction need the same one.')

    def find(self, key):
        what, var, btn = ('projector', self.v_proj, self.b_find) if key == 'projector' else ('pgenerator', self.v_pgen, self.b_findp)
        btn.configure(state='disabled'); self.mark(key, 'active', 'Looking on your home network…')
        def done(r):
            if not isinstance(r, list) or not r:
                self.mark(key, 'fail', 'Nothing found. ' + ('Is network control on in the projector\'s menu? Its address is shown there too.' if key == 'projector' else 'Is the PGenerator on, and on the same network?')); return
            if len(r) == 1 or var.get().strip() in r: var.set(var.get().strip() if var.get().strip() in r else r[0]); return
            i = self.pick('Which one?', 'More than one device answered.', [(h, '') for h in r], ('Address', ''))
            if i is not None: var.set(r[i])
            else: self.mark(key, 'fail', 'Several answered: %s.' % ', '.join(r[:5]))
        self.back(key, lambda: sweeper.find_on_network(what), done, ended=lambda: btn.configure(state='normal'))

    def browse_argyll(self):
        f = filedialog.askopenfilename(parent=self.d, title='Argyll\'s spotread program (in its bin folder)', filetypes=[('spotread', 'spotread*'), ('All files', '*.*')])
        if f: self.spotread = os.path.normpath(f); self.look('argyll')

    # -------- correction file
    def suggest_ccss(self):
        """the only file here for this very model: use it, unless one was chosen"""
        if self.ccss: return
        m = [c for c in sweeper.list_ccss(getattr(self, 'found_spotread', ''), self.model) if c['match']]
        m = [c for c in m if c['filter'] in (None, sweeper.FILTER)] or m
        if len(m) == 1: self.ccss = m[0]['path']; self.show_ccss('Chosen for your %s, the only one here for it.' % self.model)
        elif m: self.show_ccss()
    def show_ccss(self, note=''):
        c = self.ccss; p = os.path.expandvars(c)
        if c.lower() == 'none': self.l_ccss.configure(text='None'); self.mark('ccss', 'done', 'Colors will be off: a laser projector\'s light differs from what the meter expects. Contrast is fine.')
        elif c and os.path.exists(p) and sweeper.ccss_filter(os.path.basename(p)) not in (None, sweeper.FILTER): self.l_ccss.configure(text=os.path.splitext(os.path.basename(p))[0]); self.mark('ccss', 'fail', 'This one was made with the color filter %s the light, and the app is set to measure with it %s. Choose the other one.' % (('in', 'out') if sweeper.FILTER == 'out' else ('out of', 'in')))
        elif c and os.path.exists(p): self.l_ccss.configure(text=os.path.splitext(os.path.basename(p))[0]); self.mark('ccss', 'done', note or 'Teaches the meter your projector\'s light.')
        elif c: self.l_ccss.configure(text='Not found'); self.mark('ccss', 'fail', 'The file is gone: %s' % p)
        else: self.l_ccss.configure(text='Not chosen'); self.mark('ccss', 'todo', 'Teaches the meter your projector\'s light. Choose lists the ones on this computer, yours first.')
    def choose_ccss(self):
        L = sweeper.list_ccss(getattr(self, 'found_spotread', ''), self.model); cur = os.path.normpath(os.path.expandvars(self.ccss)) if self.ccss else ''
        rows = [(c['name'], ('For your projector. ' if c['match'] else '') + c['about']) for c in L]
        r = self.pick('Correction file', 'It has to match your projector at full laser. On models with a color filter, such as the NZ700, choose the one made with the filter %s.' % ('in' if sweeper.FILTER == 'in' else 'off') + '' if L else
                      'None on this computer yet. Browse to one, or go without.', rows, ('File', 'Made for'), next((i for i, c in enumerate(L) if c['path'] == cur), 0 if L and L[0]['match'] else None),
                      (('Browse…', 'browse'), ('No correction', 'none')))
        if r == 'browse':
            f = filedialog.askopenfilename(parent=self.d, title='Correction file for your projector', filetypes=[('CCSS', '*.ccss')]); self.ccss = os.path.normpath(f) if f else self.ccss
        elif r == 'none': self.ccss = 'none'
        elif r is not None: self.ccss = L[r]['path']
        self.show_ccss()

    def pick(self, title, text, rows, heads, sel=None, extra=()):
        """choose from a list: the row number, one of the extra buttons' values, or None"""
        d, f = self.app._dlg(title); res = {'v': None}
        lab(f, text, 'Card.Hint.TLabel', wraplength=640, justify='left').pack(anchor='w', pady=(4, 12))
        tv = ttk.Treeview(f, columns=('a', 'b'), show='headings', height=min(12, max(3, len(rows))), selectmode='browse')
        for c, h, w in zip(('a', 'b'), heads, (330, 340)): tv.heading(c, text=h.upper(), anchor='w'); tv.column(c, width=w, anchor='w')
        for i, r in enumerate(rows): tv.insert('', 'end', iid=str(i), values=r)
        tv.pack(fill='x')
        if sel is not None: tv.selection_set(str(sel)); tv.see(str(sel))
        def use(*_):
            if tv.selection(): res['v'] = int(tv.selection()[0]); d.destroy()
        bb = tk.Frame(f, bg=CARD); bb.pack(fill='x', pady=(18, 0))
        for t, v in extra: RoundButton(bb, t, lambda v=v: (res.update(v=v), d.destroy())).pack(side='left', padx=(0, 8))
        d.use = use
        RoundButton(bb, 'Use it', use, kind='primary').pack(side='right'); RoundButton(bb, 'Cancel', d.destroy).pack(side='right', padx=8)
        tv.bind('<Double-1>', use); d.bind('<Return>', use); d.bind('<Escape>', lambda *_: d.destroy())
        self.app.place_over(d); dark_title(d); d.grab_set(); self.app.wait_window(d)
        return res['v']

    def save(self):
        self.app.write_config(projector=self.v_proj.get().strip(), pgenerator=self.v_pgen.get().strip(), ccss=self.ccss, meter=self.v_meter.get(),
                              spotread=self.spotread if os.path.exists(os.path.expandvars(self.spotread)) else '')      # gone: search each time
        self.d.destroy(); self.app.say('Settings saved.', 'ok'); self.app.proj = None; self.app.refresh()
        if not self.app.setup_missing(): self.app.after(300, lambda: self.app.check(quiet=True))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('JVC NZ Aperture Sweeper'); self.configure(bg=BG)
        x, y, w, h = desktop(self); fw, fh = 16, 40             # what the window's own frame and title bar add
        W, H = min(1280, w - fw), min(930, h - fh); self.minsize(min(1120, W), min(830, H))
        self.geometry('%dx%d+%d+%d' % (W, H, x + (w - W - fw) // 2, y + (h - H - fh) // 2))
        self.proc = None; self.q = queue.Queue(); self.busy = False; self.after_run = None; self.stopped = False; self.running = None
        self.quiet = False; self.pending = None; self.proj = None; self.shown = None; self.angle = 0; self.ap_times = []
        styles(self)
        try: self.iconbitmap(default=os.path.join(RES, 'icon.ico'))
        except tk.TclError: pass
        self.build(); self.update_idletasks(); calm_resize(self); dark_title(self); self.after(60, lambda: dark_title(self))
        self.load_settings(); self.refresh()
        self.after(100, self.pump); self.after(1000, self.tick); self.after(80, self.spin)
        self.after(400, self.begin)
        self.protocol('WM_DELETE_WINDOW', self.on_close)

    def begin(self):
        """the risk first, once; nothing is contacted before that"""
        if not read_config().get('risk_accepted') and not sweeper.SIM:
            if self.ask('Before you use this', RISK, ('Quit', 'I understand, go on'), 'warn') != 'I understand, go on': self.destroy(); return
            self.write_config(risk_accepted=dt.datetime.now().strftime('%Y-%m-%d'))
        if self.setup_missing(): self.open_settings(first=True)
        else: self.check(quiet=True)

    # ------------------------------------------------------------ layout
    def build(self):
        root = tk.Frame(self, bg=BG, padx=22, pady=18); self.page = root; self.page_size = self.fit_job = None
        self.bind('<Configure>', self.resized)

        head = tk.Frame(root, bg=BG); head.pack(fill='x', pady=(0, 16))
        t = tk.Frame(head, bg=BG); t.pack(side='left')
        lab(t, 'JVC NZ Aperture Sweeper', 'TLabel', font=(F, 20, 'bold')).pack(anchor='w')
        self.l_sub = lab(t, '', 'Hint.TLabel', font=(F, 10)); self.l_sub.pack(anchor='w')
        self.pill = RoundButton(head, '', self.check, bg=BG, height=32, radius=16, font=(F, 10, 'bold'), padx=16, icon='dot')
        self.pill.pack(side='right')
        self.b_stop = RoundButton(head, 'Stop', self.stop, kind='danger', bg=BG, icon='stop'); self.b_stop.pack(side='right', padx=(0, 10))
        self.b_restore = RoundButton(head, 'Restore settings', self.do_restore, bg=BG); self.b_restore.pack(side='right', padx=(0, 8))
        self.b_settings = RoundButton(head, 'Settings', self.open_settings, bg=BG, icon='gear'); self.b_settings.pack(side='right', padx=(0, 8))
        self.b_open = RoundButton(head, 'Open report', self.open_report, bg=BG); self.b_open.pack(side='right', padx=(0, 8))

        body = tk.Frame(root, bg=BG); body.pack(fill='both', expand=True)
        left = tk.Frame(body, bg=BG, width=450); left.pack(side='left', fill='y'); left.pack_propagate(False)
        right = tk.Frame(body, bg=BG); right.pack(side='left', fill='both', expand=True, padx=(16, 0))

        self.lc = tk.Canvas(left, bg=BG, highlightthickness=0, bd=0, yscrollincrement=20); self.lbar = ttk.Scrollbar(left, command=self.lc.yview); self.lc.configure(yscrollcommand=self.lbar.set)
        self.lc.pack(side='left', fill='both', expand=True); self.left_need = None
        sc = self.left_card = RoundCard(self.lc, pad=18); self.left_win = self.lc.create_window(0, 0, window=sc, anchor='nw'); st = sc.inner
        self.bind_all('<MouseWheel>', self.wheel)
        lab(st, 'BEFORE YOU START', 'Card.Section.TLabel').pack(anchor='w')
        lab(st, 'Let the projector run for 15 to 20 minutes, best at LD Power 100. The app sets it to 100 if it is not.', 'Card.Hint.TLabel', wraplength=400, justify='left').pack(anchor='w', pady=(5, 0))
        w3 = tk.Frame(st, bg=CARD); w3.pack(fill='x', pady=(10, 0))
        lab(w3, 'Color Temp to use', 'Card.Hint.TLabel').pack(side='left', padx=(0, 12))
        self.v_mode = tk.StringVar(value='Custom1'); Segmented(w3, list(MODES), self.v_mode).pack(side='left')
        self.w_filter = tk.Frame(st, bg=CARD); self.after_modes = w3                # only for models that have one
        lab(self.w_filter, 'Color filter', 'Card.Hint.TLabel').pack(side='left', padx=(0, 12))
        self.v_filter = tk.StringVar(value='Out of the light'); Segmented(self.w_filter, list(FILTERS), self.v_filter, command=self.pick_filter).pack(side='left')
        tk.Frame(st, bg=LINE, height=1).pack(fill='x', pady=16)

        self.steps = {}
        def step(n, title, hint=None):
            self.steps[n] = Step(st, n, title, hint); return self.steps[n].row
        r = step(1, 'Meter on the screen', 'On its stand facing the screen, diffuser off.')
        self.b_screen = RoundButton(r, 'Measure', self.do_screen); self.b_screen.pack(side='left')
        r = step(2, 'Meter in the beam', 'Facing the lens with the diffuser on. Leave it there until the sweep is finished.')
        self.b_beam = RoundButton(r, 'Measure', self.do_beam); self.b_beam.pack(side='left')
        r = step(3, 'Sweep every aperture', 'White calibrated and contrast measured at each one, about a minute apiece. The report is made at the end.')
        w1 = tk.Frame(r, bg=CARD); w1.pack(fill='x')
        lab(w1, 'Target white', 'Card.Hint.TLabel', width=12).pack(side='left')
        self.v_wname = tk.StringVar(value='D65')
        Segmented(w1, list(WHITES), self.v_wname, command=self.pick_white).pack(side='left')
        w2 = tk.Frame(r, bg=CARD); w2.pack(fill='x', pady=(6, 0))
        lab(w2, '', 'Card.Hint.TLabel', width=12).pack(side='left')
        self.v_x, self.v_y = tk.StringVar(value='0.3127'), tk.StringVar(value='0.3290')
        lab(w2, 'x', 'Card.Hint.TLabel').pack(side='left'); RoundEntry(w2, self.v_x, width=80).pack(side='left', padx=(6, 12))
        lab(w2, 'y', 'Card.Hint.TLabel').pack(side='left'); RoundEntry(w2, self.v_y, width=80).pack(side='left', padx=(6, 0))
        for v in (self.v_x, self.v_y): v.trace_add('write', lambda *_: self.match_white())
        self.ready_modes = set(); self.offered = False; self.asked_dynamic = self.mine = False
        w4 = tk.Frame(r, bg=CARD); w4.pack(fill='x', pady=(10, 0))
        self.b_sweep = RoundButton(w4, 'Run sweep', self.do_sweep); self.b_sweep.pack(side='left')
        self.l_corr = lab(w4, '', 'Card.Dim.TLabel', wraplength=230, justify='left'); self.l_corr.pack(side='left', padx=12)

        tiles = tk.Frame(right, bg=BG); tiles.pack(fill='x')
        self.tiles = {}
        for i, (k, cap) in enumerate((('done', 'APERTURES DONE'), ('c0', 'CONTRAST · OPEN'), ('c15', 'CONTRAST · CLOSED'), ('shift', 'DIFFUSER SHIFT'))):
            c = RoundCard(tiles); c.grid(row=0, column=i, sticky='nsew', padx=(0 if i == 0 else 12, 0)); tiles.columnconfigure(i, weight=1, uniform='tiles')
            lab(c.inner, cap, 'Card.Section.TLabel').pack(anchor='w')
            v = lab(c.inner, '—', font=(F, 20, 'bold')); v.pack(anchor='w', pady=(2, 0))
            n = lab(c.inner, '', 'Card.Dim.TLabel'); n.pack(anchor='w')
            self.tiles[k] = (v, n)

        ch = RoundCard(right); ch.pack(fill='x', pady=(14, 0))
        self.v_chart = tk.StringVar(value='Contrast by aperture')
        Segmented(ch.inner, ['Contrast by aperture', 'Contrast vs. brightness'], self.v_chart, command=lambda n: self.draw_chart()).pack(anchor='w')
        self.chart = tk.Canvas(ch.inner, height=200, bg=CARD, highlightthickness=0); self.chart.pack(fill='x', pady=(6, 0))
        self.chart_job = None; self.chart.bind('<Configure>', self.chart_soon)

        rc = RoundCard(right); rc.pack(fill='both', expand=True, pady=(14, 0))
        self.v_tab = tk.StringVar(value='Apertures')
        Segmented(rc.inner, ['Apertures', 'Activity'], self.v_tab, command=self.show_tab).pack(anchor='w', pady=(0, 10))
        self.tab1 = tk.Frame(rc.inner, bg=CARD); self.tab2 = tk.Frame(rc.inner, bg=CARD)
        cols = ('ap', 'gains', 'err', 'con', 'light', 'status')
        self.tv = ttk.Treeview(self.tab1, columns=cols, show='headings')
        for c, h, w in zip(cols, ('APERTURE', 'GAINS R · G · B', 'WHITE ERROR', 'CONTRAST', 'ON SCREEN', 'STATUS'), (80, 130, 120, 110, 90, 190)):
            self.tv.heading(c, text=h, anchor='center' if c != 'status' else 'w'); self.tv.column(c, width=w, anchor='center' if c != 'status' else 'w')
        self.tv.tag_configure('odd', background='#1a2029'); self.tv.tag_configure('todo', foreground=DIM)
        sb1 = ttk.Scrollbar(self.tab1, command=self.tv.yview); self.tv.configure(yscrollcommand=sb1.set)
        self.tv.pack(side='left', fill='both', expand=True); sb1.pack(side='left', fill='y')
        lf = RoundCard(self.tab2, bg=CARD, fill=FIELD, radius=10, pad=10, outline=FIELD); lf.pack(fill='both', expand=True)
        self.log = tk.Text(lf.inner, wrap='word', font=('Cascadia Mono', 9), relief='flat', bg=FIELD, fg='#c9d1d9', insertbackground=INK,
                           state='disabled', highlightthickness=0, bd=0)
        for tag, col in (('cmd', ACCENT), ('err', RED), ('warn', AMBER), ('ok', GREEN)): self.log.tag_configure(tag, foreground=col)
        sb2 = ttk.Scrollbar(lf.inner, command=self.log.yview); self.log.configure(yscrollcommand=sb2.set)
        self.log.pack(side='left', fill='both', expand=True); sb2.pack(side='left', fill='y')
        self.show_tab('Apertures')

    def resized(self, e):
        """lay out what is in the window at most once per few moves of its edge, so the edge keeps up with the mouse"""
        if e.widget is self and (e.width, e.height) != self.page_size and not self.fit_job: self.fit_job = self.after(15 if self.page_size else 0, self.fit_page)

    def fit_page(self):
        self.fit_job = None; self.page_size = w, h = self.winfo_width(), self.winfo_height()
        tall = 200 if h >= 800 else 130                         # leave the table some room on a short screen
        if int(self.chart['height']) != tall: self.chart.configure(height=tall); self.after_idle(self.draw_chart)
        self.page.place(x=0, y=0, width=w, height=h); self.update_idletasks(); self.fit_left()

    def fit_left(self, see=None):
        """the steps fill their column, or scroll where the screen is too short for them"""
        have, need = self.lc.winfo_height(), self.left_card.winfo_reqheight()
        if have < 50: return
        if (have, need) != self.left_need:
            self.left_need = (have, need); over = need > have
            if over: self.lbar.pack(side='right', fill='y')
            else: self.lbar.pack_forget(); self.lc.yview_moveto(0)
            self.lc.itemconfigure(self.left_win, width=450 - (16 if over else 0), height=max(have, need)); self.lc.configure(scrollregion=(0, 0, 450, max(have, need)))
        if see and need > have:
            self.update_idletasks(); self.lc.yview_moveto(max(0, see.c.winfo_rooty() - self.left_card.winfo_rooty() - 20) / need)

    def wheel(self, e):
        if self.left_need and self.left_need[1] > self.left_need[0] and str(e.widget).startswith(str(self.lc)): self.lc.yview_scroll(-1 if e.delta > 0 else 1, 'units')

    def show_tab(self, name):
        self.v_tab.set(name)
        (self.tab2 if name == 'Apertures' else self.tab1).pack_forget()
        (self.tab1 if name == 'Apertures' else self.tab2).pack(fill='both', expand=True)

    def pick_white(self, name):
        x, y = WHITES[name]; self.v_x.set('%.4f' % x); self.v_y.set('%.4f' % y)

    def match_white(self):
        try: x, y = float(self.v_x.get()), float(self.v_y.get())
        except ValueError: self.v_wname.set(''); return
        self.v_wname.set(next((n for n, (a, b) in WHITES.items() if abs(a - x) < 5e-5 and abs(b - y) < 5e-5), ''))

    # ------------------------------------------------------------ dialogs (dark, in place of the system's white ones)
    def _dlg(self, title, color=ACCENT):
        under = self.grab_current(); under = under.winfo_toplevel() if under else None
        d = tk.Toplevel(self); d.title(title); d.configure(bg=CARD); d.transient(under or self); d.resizable(False, False)
        d.bind('<Destroy>', lambda e: under.grab_set() if e.widget is d and under and under.winfo_exists() else None)
        f = tk.Frame(d, bg=CARD, padx=24, pady=22); f.pack(fill='both', expand=True)
        strip = tk.Canvas(f, width=56, height=4, bg=CARD, highlightthickness=0); strip.pack(anchor='w', pady=(0, 14))
        strip.create_image(0, 0, image=rimg(56, 4, 2, color), anchor='nw')
        lab(f, title, 'Card.Title.TLabel', font=(F, 13, 'bold')).pack(anchor='w')
        return d, f

    def dialog(self, title, text, buttons=('OK',), kind='info'):
        """True if the last button was pressed (or it is the only one)"""
        return self.ask(title, text, buttons, kind) == buttons[-1] or len(buttons) == 1

    def ask(self, title, text, buttons, kind='info'):
        """the button pressed, or None"""
        d, f = self._dlg(title, {'error': RED, 'warn': AMBER}.get(kind, ACCENT))
        lab(f, text, wraplength=430, justify='left').pack(anchor='w', pady=(8, 18))
        res = {'v': None}; bb = tk.Frame(f, bg=CARD); bb.pack(anchor='e')
        for i, b in enumerate(reversed(buttons)):
            RoundButton(bb, b, lambda b=b: (res.update(v=b), d.destroy()), kind='primary' if i == 0 else 'secondary').pack(side='right', padx=(8, 0))
        d.bind('<Return>', lambda *_: (res.update(v=buttons[-1]), d.destroy())); d.bind('<Escape>', lambda *_: d.destroy())
        self.place_over(d); dark_title(d); d.grab_set(); self.wait_window(d)
        return res['v']

    def place_over(self, d):
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_reqwidth()) // 2; y = self.winfo_rooty() + (self.winfo_height() - d.winfo_reqheight()) // 3
        dx, dy, dw, dh = desktop(self)
        if dx <= self.winfo_rootx() < dx + dw: y = min(y, dy + dh - d.winfo_reqheight() - 40)      # above the taskbar (another screen: leave it)
        d.geometry('+%d+%d' % (x, max(y, 0)))

    # ------------------------------------------------------------ settings and password
    def load_settings(self):
        c = read_config()
        if c.get('gain_mode') in MODES: self.v_mode.set(c['gain_mode'])
        self.show_filter()

    def show_filter(self):
        self.v_filter.set(next(k for k, v in FILTERS.items() if v == sweeper.FILTER))
        if sweeper.CFG['model_code'] in sweeper.HAS_FILTER: self.w_filter.pack(fill='x', pady=(8, 0), after=self.after_modes)
        else: self.w_filter.pack_forget()

    def pick_filter(self, name):
        """the light is a different one with the filter in, so the correction file changes with it, and a new session starts"""
        want = FILTERS[name]
        if want == sweeper.FILTER: return
        if self.busy and not self.quiet: return self.show_filter()
        kw = dict(filter=want); missing = False
        if not sweeper.NO_CCSS and sweeper.ccss_filter(os.path.basename(sweeper.CCSS or '')) != want:
            m = [c for c in sweeper.list_ccss(sweeper.SPOTREAD, sweeper.MODELS.get(sweeper.CFG['model_code'], '')) if c['match'] and c['filter'] == want]
            m.sort(key=lambda c: os.path.dirname(c['path']).lower() != os.path.dirname(os.path.normpath(sweeper.CCSS or '')).lower())      # one next to the file in use first
            if m: kw['ccss'] = m[0]['path']
            else: missing = True
        self.write_config(**kw); self.show_filter(); self.refresh()
        self.say('Color filter %s the light from now on.%s' % ('in' if want == 'in' else 'out of', ' Correction file: %s.' % os.path.basename(kw['ccss']) if 'ccss' in kw else ''))
        if missing:
            self.dialog('Correction file', 'There is no correction file on this computer that was made for your projector with the filter %s. Choose one in Settings, or go without: contrast is fine, colors will be off.' % ('in' if want == 'in' else 'off'), kind='warn')
            self.open_settings()

    def write_config(self, **kw):
        c = read_config()
        if not c and os.path.exists(CONFIG) and os.path.getsize(CONFIG) > 4: set_aside()      # someone broke it while the app was open: do not lose it
        c.update(kw)
        with open(CONFIG, 'w', encoding='utf8') as f: json.dump(c, f, indent=2)
        importlib.reload(sweeper)

    def setup_missing(self):
        """what still has to be set up before anything can be measured"""
        if sweeper.SIM: return []
        return [n for n, ok in (('the projector', sweeper.JVC_HOST), ('the pattern generator', sweeper.PGEN_HOST), ('ArgyllCMS', sweeper.SPOTREAD and os.path.exists(sweeper.SPOTREAD)),
                                ('the correction file', sweeper.NO_CCSS or (sweeper.CCSS and os.path.exists(sweeper.CCSS)))) if not ok]

    def set_up(self, ask=True):
        """True if ready to measure; otherwise opens the setup window"""
        if not self.setup_missing():
            if not ask: return True
            if not self.same_projector(): return False
            if self.left_over(): self.offer_restore(); return False            # never measure on top of settings that are not back
            return True
        self.open_settings(); return False

    def open_settings(self, first=False):
        self.setup = Setup(self, first or bool(self.setup_missing())); return self.setup.d

    def ask_password(self, then=None, host=None):
        host = host or sweeper.JVC_HOST
        d, f = self._dlg('Projector password')
        lab(f, 'The network password for the projector at %s' % host, 'Card.Hint.TLabel').pack(anchor='w', pady=(2, 0))
        v = tk.StringVar(); e = RoundEntry(f, v, width=400, show='•', font=(F, 11), height=38); e.pack(anchor='w', pady=(12, 10)); e.entry.focus_set()
        kinds = {'NZ500, NZ700 or newer': 'hash', 'NZ7, NZ8 or NZ9': 'plain'}
        k = tk.StringVar(value=next(n for n, x in kinds.items() if x == sweeper._style())); Segmented(f, list(kinds), k).pack(anchor='w', pady=(0, 10))
        about = 'Kept in %s once the projector accepts it. Never written to a file.' % sweeper.keystore_name()
        msg = lab(f, about, 'Card.Dim.TLabel', wraplength=400, justify='left'); msg.pack(anchor='w')
        plain = 'These models take the password unscrambled over your home network, and only with that login switched on in their menu.'
        k.trace_add('write', lambda *_: msg.configure(text=plain if kinds.get(k.get()) == 'plain' else about, foreground=DIM))
        bb = tk.Frame(f, bg=CARD); bb.pack(anchor='e', pady=(16, 0))
        def ok(*_):
            pw, style = v.get(), kinds[k.get()]
            if not pw: return
            msg.configure(text='Checking with the projector…', foreground=SUB); d.update()
            def work():
                try: r = sweeper.try_password(pw, host, style)
                except Exception as ex: r = ex
                self.q.put(('call', lambda: done(r, style)))
            threading.Thread(target=work, daemon=True).start()
        def done(r, style):
            if not d.winfo_exists(): return
            if isinstance(r, Exception): msg.configure(text=str(r), foreground=RED); return
            if r is None: msg.configure(text='The projector refused that password.', foreground=RED); v.set(''); return
            d.destroy()
            if style != sweeper._style(): self.write_config(password_style=style)
            self.say('Password accepted by the projector%s.' % (' and saved in ' + sweeper.keystore_name() if r == 'saved' else ' (no password store here: not saved)'), 'ok')
            if then: then()
        RoundButton(bb, 'Cancel', d.destroy).pack(side='right')
        d.save_button = RoundButton(bb, 'Save', ok, kind='primary'); d.save_button.pack(side='right', padx=8); d.entry_widget = e.entry
        d.bind('<Return>', ok); d.bind('<Escape>', lambda *_: d.destroy())
        self.place_over(d); dark_title(d); d.grab_set()

    # ------------------------------------------------------------ running steps
    def chain(self, cmds, done=None, step=None):
        """run several commands one after the other, then done"""
        if not cmds:
            if step: self.steps[step].finish(True)
            return done() if done else None
        self.run(cmds[0], done=lambda: self.chain(cmds[1:], done, step), step=step)

    def run(self, args, done=None, retry=None, step=None, quiet=False, failed=None):
        if self.busy:
            if self.quiet and not quiet:                        # a background check is running: go right after it
                self.pending = lambda: self.run(args, done, retry, step, quiet, failed)
            return
        if read_config().get('gain_mode') != self.v_mode.get(): self.write_config(gain_mode=self.v_mode.get())
        self.quiet = quiet; self.busy = True; self.stopped = False
        if step and self.shown != step:                         # this step's own list of what it does
            for n, s in self.steps.items(): s.show_subs(n == step)
            self.shown = step; self.update_idletasks(); self.fit_left(self.steps[step])
        if step and self.running != step:                       # a fresh start of this step (not its next command)
            self.steps[step].reset(); self.ap_times = []
        self.args = args; self.running = step; self.refresh()
        if args[0] in ('baseline', 'sweep', 'dynamic-off') or args == ['restore']: self.mine = True        # this window answers for it from here until a restore worked
        self.say('\n› ' + ' '.join(args), 'cmd')
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        self.proc = subprocess.Popen([*TOOL, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.PIPE if '--aim' in args else subprocess.DEVNULL, cwd=HERE, env=env, creationflags=NO_WINDOW, text=True, encoding='utf-8', errors='replace')
        self.out = []
        def reader(p):
            for line in p.stdout: self.q.put(('line', line.rstrip()))
            p.wait(); self.q.put(('end', p.returncode))
        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()
        self.failed = failed
        self.after_run = (done, retry or (lambda: self.run(args, done, step=step, quiet=quiet)))

    def progress(self, line):
        """»stage|i|n|detail from the tool: move the running step's list along"""
        st = self.steps.get(self.running)
        if not st: return
        key, i, n, detail = (line[1:].split('|', 3) + ['', '', ''])[:4]
        keys = [k for k, _ in SUBS[st.n]]
        if key == 'aim': st.activate(key); return self.aim_show(float(i or 0), int(n or 0), detail)
        if key in keys:
            st.activate(key)
            frac = (int(i) / int(n)) if i and n else None
            if key == 'aperture' and i and n:
                k, tot = int(i), int(n)
                if not self.ap_times or self.ap_times[-1][0] != k: self.ap_times.append((k, time.time()))
                left = ''
                if len(self.ap_times) >= 2 and k < tot:
                    per = (self.ap_times[-1][1] - self.ap_times[0][1]) / (self.ap_times[-1][0] - self.ap_times[0][0])
                    left = '  ·  about %d min left' % max(1, round(per * (tot - k) / 60))
                detail = '%s%s' % (detail, left)
                frac = k / tot
            elif key == 'read' and i and n: detail = '%s  ·  %s of %s' % (detail, i, n)
            st.detail(key, detail, frac)
        else:                                                   # a part of the active one (reading during the sweep, ...)
            a = st.active_key()
            if a:
                extra = ('reading red, green and blue once ' + detail) if key == 'primaries' else detail
                st.detail(a, extra + (('  ·  %s of %s' % (i, n)) if key == 'read' and i and n else ''))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'call': val()
                elif kind == 'line':
                    if val.startswith('\u00bb'): self.progress(val); continue
                    self.out.append(val)
                    tag = ('err' if error_line([val])[0] else
                           'warn' if ('WARNING' in val or 'NOTE' in val) else 'ok' if ('DONE' in val or val.startswith('Saved') or 'put back' in val) else None)
                    self.say(val, tag)
                    if 'DONE' in val or 'baseline,' in val: self.refresh()
                else: self.finished(val)
        except queue.Empty: pass
        finally: self.after(100, self.pump)     # whatever happens, keep listening

    def spin(self):
        """turn the spinner of whatever is happening"""
        self.angle = (self.angle + 30) % 360; self.fit_left()
        st = self.steps.get(self.running)
        if st:
            k = st.active_key()
            if k: st.mark(st.items[k], 'active', self.angle)
        self.after(80, self.spin)

    def finished(self, code):
        step = self.running
        self.busy = False; self.proc = None; self.running = None; self.aim_close()
        pending, self.pending = self.pending, None
        if pending and self.quiet:                              # the background check is over: start what was asked for
            self.finished_quiet(code); return pending()
        done, retry = self.after_run or (None, None)
        if self.stopped:
            if step: self.steps[step].finish(False)
            self.refresh()
            if self.not_back() and self.mine: self.run(['restore'])
            return
        if code == 0:
            if self.args[0] == 'restore': self.mine = False     # everything is back
            if step and self.proj and self.proj[0] != 'ok': self.proj = None        # it answers again
            self.running = step if done else None               # keep the step lit while the next command of it starts
            if done: done()
            if not self.busy: self.running = None
            self.refresh(); return
        if code == 5:                                           # cancelled while placing the meter
            if step: self.steps[step].reset(); self.steps[step].show_subs(False); self.shown = None
            self.refresh(); return
        kind, err = error_line(self.out)
        if 'NEEDS PASSWORD' in err:
            self.refresh(); self.ask_password(then=retry); return
        if step: self.steps[step].finish(False)
        if 'Dynamic Control is on' in err:
            self.proj = ('warn', 'Dynamic Control is on.'); self.refresh(); self.offer_dynamic(retry); return
        self.trouble(kind, err)
        if self.quiet: return
        if 'SET CORRECTION' in err:
            m = self.v_mode.get()
            if self.dialog('Set %s to High Bright' % m, 'The projector does not say what %s is based on, so the app will not change that: it could not put it back.\n\n'
                           'In the projector\'s menu, choose Color Temp %s, note its Correction, set it to High Bright, then choose your usual Color Temp again. '
                           'Afterwards, set the Correction back yourself.' % (m, m), ('Cancel', 'It is set, go on'), 'warn'):
                self.ready_modes.add(m); self.run(self.args + ['--correction-ready'], done, step=step)
            return
        self.show_tab('Activity')
        what = {'PROJECTOR': 'Projector', 'METER': 'Meter', 'PATTERN GENERATOR': 'Pattern generator'}.get(kind, 'Something went wrong')
        failed = self.failed
        self.dialog(what, err or (self.out[-1] if self.out else 'It stopped with an error.'), kind='error')
        if failed: failed()

    def finished_quiet(self, code):
        if code == 0 and self.after_run and self.after_run[0]: self.after_run[0]()
        else: self.trouble(*error_line(self.out))
        self.refresh()

    def trouble(self, kind, err):
        """keep what is wrong in view, also after a check nobody asked for"""
        if 'NEEDS PASSWORD' not in err and 'SET CORRECTION' not in err and kind != 'METER':
            silent = any(w in err for w in ('no answer', 'refuses', 'busy', 'lost', 'dropped', 'closed'))
            label = ('Pattern generator not answering · retry' if kind == 'PATTERN GENERATOR' else 'Projector not answering · retry' if silent else 'Projector needs a look · check again') if kind else 'The check did not finish · retry'
            if kind or self.quiet: self.proj = ('err', err or (self.out[-1] if self.out else ''), label)
        self.refresh()
        if kind != 'PROJECTOR': self.offer_later()

    def stop(self):
        if not self.proc: return
        self.stopped = True; self.say('Stopped.', 'warn'); self.kill()      # finished() then puts the projector back

    def kill(self):
        """stop the step and anything it started (spotread holds the meter otherwise)"""
        if os.name == 'nt': subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.proc.pid)], capture_output=True, creationflags=NO_WINDOW)
        else: self.proc.kill()
        if EXE: threading.Thread(target=self.tidy, args=(self.proc.pid,), daemon=False).start()

    def tidy(self, pid):
        """a step of the .exe that was stopped cannot clear the folder it unpacked itself into"""
        import glob, shutil, tempfile
        for _ in range(10):
            left = [d for d in glob.glob(os.path.join(tempfile.gettempdir(), '_MEI%d?' % pid)) if os.path.isdir(d)]
            if not left: return
            for d in left: shutil.rmtree(d, ignore_errors=True)
            time.sleep(.5)

    def on_close(self):
        if self.busy and not self.quiet and not self.dialog('Quit', 'A step is running. Stop it, restore the projector\'s settings and quit?', ('Keep going', 'Quit'), 'warn'): return
        if self.proc: self.stopped = True; self.kill()
        f = self.not_back()
        if f and 'broken' not in f and self.mine:              # what this session changed; an older note waits for the owner's answer
            self.pill.configure(text='Restoring settings…', colors=(ACCENT_D, ACCENT_D, '#9cc5f5')); self.update_idletasks(); out = ''
            try: r = subprocess.run([*TOOL, 'restore'], cwd=HERE, creationflags=NO_WINDOW, timeout=240, env=dict(os.environ, PYTHONIOENCODING='utf-8'), stdin=subprocess.DEVNULL, capture_output=True); out = r.stdout + r.stderr
            except subprocess.TimeoutExpired: pass
            if self.not_back():
                why = error_line(out.decode('utf-8', 'replace').splitlines())[1] if out else ''
                self.dialog('Settings not restored', 'Not everything is back the way it was found%s\n\nIt is all noted: turn the projector and the PGenerator on, open this app again, and it will offer to restore it.' % (': ' + why if why else '.'), kind='error')
        self.destroy()

    # ------------------------------------------------------------ the steps
    def check(self, quiet=False):
        if self.busy or not self.set_up(ask=False): return
        def done():
            info = [l.strip() for l in self.out if l.startswith('  ')]
            warn = [l.split('WARNING: ', 1)[1] for l in info if 'WARNING' in l]
            code = re.search(r'model code (\w+)', ' '.join(info[:1]))
            if code and code.group(1) != sweeper.CFG['model_code']: self.write_config(model_code=code.group(1)); self.show_filter()
            self.proj = ('warn', ' '.join(warn)) if warn else ('ok', info[0].split(' (')[0] if info else 'projector')
            self.offer_later()
            if 'Dynamic Control is on' in ' '.join(warn) and not (quiet and self.asked_dynamic) and not self.left_over():
                self.after(200, self.offer_dynamic)
        self.run(['check'], done, quiet=quiet)

    def offer_dynamic(self, then=None):
        """turn Dynamic Control off, then go on with what was asked for"""
        if self.busy: return
        self.asked_dynamic = True
        if not self.dialog('Turn off Dynamic Control?', 'It dims the laser on black, so contrast would read far too high.\n\n'
                           'The app turns it back on when the sweep is finished or when you close the app.', ('Not now', 'Turn it off'), 'warn'): return
        def off(): self.mine = True; self.proj = None; (then or (lambda: self.check(quiet=True)))()
        self.run(['dynamic-off'], off)

    def not_back(self):
        """the note of settings that are not back yet; with 'broken' if it is there but cannot be read"""
        try: return sweeper.found_pending()
        except sweeper.JvcError as e: return dict(t='', broken=str(e))
    def moved(self):
        try: return sweeper.found_moved()
        except sweeper.JvcError: return None

    def left_over(self):
        """the note of a run that was cut off (not what this session changed and wants to stay changed between the steps)"""
        f = self.not_back()
        return f if f and ('aperture' in f or 'broken' in f or not self.mine) else None

    def offer_later(self):
        if (self.left_over() or self.moved()) and not self.offered: self.offered = True; self.after(200, self.offer_restore)

    def same_projector(self):
        """a run was cut off at another address: is it this projector? False only if that is left open"""
        mv = self.moved()
        if not mv: return True
        a = self.ask('Is this the same projector?', 'A run on %s was cut off before the projector got its settings back. The projector was at %s then; now it is at %s.'
                     % (mv[1]['t'][:16], mv[0], sweeper.JVC_HOST), ('Not now', 'Another projector', 'The same one'), 'warn')
        if a in ('Another projector', 'The same one'): sweeper.found_settle(mv[0], a == 'The same one'); self.refresh(); return True
        return False

    def offer_restore(self):
        """an earlier run was cut off before everything was put back: the owner decides"""
        if self.busy or not self.same_projector(): return
        f = self.left_over()
        if not f: return
        if 'broken' in f:
            if self.ask('The settings note cannot be read', 'The app noted how your projector was set before it changed anything, and that note is damaged, so it cannot put the settings back by itself. Check your picture settings. The note is kept if you go on.',
                        ('Not now', 'Go on without it'), 'error') == 'Go on without it': self.run(['restore', '--forget'])
            return
        a = self.ask('Restore the projector\'s settings?', 'A run on %s did not finish, so this is not back yet: %s.\n\nIf you have set the projector up again since, keep the settings as they are now.' % (f.get('t', '')[:16], 'the settings it was measuring with' if 'aperture' in f else 'Dynamic Control, LD Power or the PGenerator\'s signal'),
                     ('Not now', 'Keep as they are now', 'Restore'), 'warn')
        if a == 'Restore': self.do_restore()
        elif a == 'Keep as they are now': self.run(['restore', '--forget'])

    def session_cmds(self, new_if):
        """start a session when needed"""
        return [['new', dt.datetime.now().strftime('%Y-%m-%d_%H%M%S')]] if new_if(self.session()) else []

    def mode_args(self): return ['--mode', MODES[self.v_mode.get()]] + (['--correction-ready'] if self.v_mode.get() in self.ready_modes else [])

    def do_screen(self):
        if not self.set_up(): return
        self.chain(self.session_cmds(lambda S: not S or S.get('sweep')) + [['baseline', '--pos', 'screen', '--aim', *self.mode_args()]], step=1)

    def do_beam(self):
        if not self.set_up(): return
        self.chain(self.session_cmds(lambda S: not S) + [['baseline', '--pos', 'beam', '--aim', *self.mode_args()], ['fit']], step=2)

    # ------------------------------------------------------------ placing the meter, by live nits on the screen or live lux in the beam
    def aim_open(self):
        beam = self.running != 1
        d, f = self._dlg('Place the meter in the beam' if beam else 'Aim the meter at the screen'); A = self.aim = dict(d=d, best=0, beam=beam, last=[])
        lab(f, 'Diffuser over the sensor, facing the lens, in the middle of the white window. Move it toward the lens until the bar is in the green, then tilt it for the highest number.' if beam else
            'On its stand with the diffuser off, aimed at the middle of the white window. Adjust it for the highest number, then let it settle.',
            'Card.Hint.TLabel', wraplength=520, justify='left').pack(anchor='w', pady=(8, 6))
        row = tk.Frame(f, bg=CARD); row.pack(fill='x')
        A['lux'] = lab(row, '…', font=(F, 60, 'bold')); A['lux'].pack(side='left')
        lab(row, 'lux' if beam else 'nits', 'Card.Hint.TLabel', font=(F, 20)).pack(side='left', anchor='s', padx=(10, 0), pady=(0, 16))
        A['peak'] = lab(row, '', 'Card.Hint.TLabel', justify='right'); A['peak'].pack(side='right', anchor='s', pady=(0, 18))
        A['bar'] = tk.Canvas(f, width=540, height=46 if beam else 1, bg=CARD, highlightthickness=0); A['bar'].pack(anchor='w', pady=(2, 8))
        A['say'] = lab(f, 'Reading…', font=(F, 12, 'bold'), wraplength=540, justify='left'); A['say'].pack(anchor='w')
        A['more'] = lab(f, 'Leave it exactly there until the sweep is finished.' if beam else 'If the white window isn\'t showing, switch the projector to the PGenerator\'s picture.', 'Card.Hint.TLabel', wraplength=540, justify='left'); A['more'].pack(anchor='w', pady=(4, 16))
        bb = tk.Frame(f, bg=CARD); bb.pack(anchor='e')
        A['go'] = RoundButton(bb, 'Measure here', lambda: self.aim_send('go'), kind='primary'); A['go'].pack(side='right', padx=(8, 0)); A['go'].configure(state='disabled')
        RoundButton(bb, 'Cancel', lambda: self.aim_send('cancel')).pack(side='right')
        d.protocol('WM_DELETE_WINDOW', lambda: self.aim_send('cancel')); d.bind('<Escape>', lambda *_: self.aim_send('cancel'))
        self.place_over(d); dark_title(d); d.grab_set()

    def aim_show(self, lux, limit, state):
        if getattr(self, 'aim', None) == 'sent': return         # Measure or Cancel was pressed: these are the last few lines
        if not getattr(self, 'aim', None): self.aim_open()
        A = self.aim; lo, best, hi, full = sweeper.AIM_LOW, sweeper.AIM_BEST, 1, 1.3; p = lux / limit if limit else 0
        if state == 'bright': text, col = 'Too bright for the meter. Move it back.', RED
        elif state == 'diffuser': text, col = 'Turn the diffuser over the sensor.' if A['beam'] else 'Take the diffuser off the sensor.', AMBER
        elif not A['beam']: text, col = self.aim_steady(A, lux)
        elif not limit: text, col = 'Get as much light on it as you can, short of too bright.', INK
        elif p > hi: text, col = 'Too much light to be accurate. Move it back a little.', RED
        elif p >= lo: text, col = 'That\'s it. Hold it there.', GREEN
        else:
            text = 'Closer. Try about %d%% of this distance from the lens.' % max(5, 5 * round(20 * math.sqrt(p / best))) if p > .005 else 'Hardly any light. Is it in the white window, facing the lens?'
            col = AMBER
        ok = state == 'ok'
        if ok: A['best'] = max(A['best'], lux)
        num = lambda v: ('{:,.0f}' if A['beam'] else '{:,.1f}').format(v)
        A['lux'].configure(text=num(lux) if ok else '—'); A['say'].configure(text=text, foreground=col)
        A['peak'].configure(text='highest so far\n' + num(A['best']) if A['best'] else ''); A['go'].configure(state='normal' if ok else 'disabled')
        c = A['bar']; c.delete('all'); w = 540
        if limit: A['limit'] = limit
        limit = A.get('limit')
        if limit:
            c.create_image(0, 0, image=rimg(w, 20, 6, LINE), anchor='nw'); c.create_rectangle(w * lo / full, 0, w * hi / full, 20, fill='#1d5a2c', width=0)
            n = w if state == 'bright' else int(w * min(p / full, 1))
            if n >= 14: c.create_image(0, 4, image=rimg(n, 12, 5, col if col != INK else ACCENT), anchor='nw')
            for v, t in ((lo, '{:,}'.format(round(limit * lo, -2))), (hi, '{:,}'.format(round(limit * hi, -2)))): c.create_text(w * v / full, 34, text=t.replace('.0', ''), fill=DIM, font=(F, 9))
            c.create_text(0, 34, text='0', fill=DIM, font=(F, 9), anchor='w')

    def aim_steady(self, A, v):
        """on the screen: is it at its highest, and has it stopped moving?"""
        A['last'] = L = (A['last'] + [v])[-6:]; best = max(A['best'], v)
        if len(L) < 6 or (max(L) - min(L)) > .006 * max(L): return 'Settling…', INK
        if v < .985 * best: return 'Steady, but %.0f%% below the highest. Aim it a little better.' % (100 * (1 - v / best)), AMBER
        return 'Steady. Good to measure.', GREEN

    def aim_send(self, word):
        try: self.proc.stdin.write(word + '\n'); self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError): pass
        self.aim_close(); self.aim = 'sent'

    def aim_close(self):
        A = getattr(self, 'aim', None); self.aim = None
        if isinstance(A, dict) and A['d'].winfo_exists(): A['d'].grab_release(); A['d'].destroy()

    def do_sweep(self):
        if not self.set_up(): return
        try:
            x, y = float(self.v_x.get()), float(self.v_y.get()); assert 0.2 < x < 0.5 and 0.2 < y < 0.5
        except (ValueError, AssertionError):
            self.dialog('Target white', 'The target white is two numbers, x and y, like 0.3127 and 0.3290 for D65.'); return
        def done():
            F = sweeper.matching(self.session() or {}); off = [k for k, f in F.items() if f['status'] != 'calibrated']
            text = 'All %d apertures are measured, with white calibrated to %s.' % (len(F), sweeper.target_name([x, y]))
            if off: text += ' White stayed a little off at %s: the table shows by how much.' % ', '.join(sorted(off, key=int, reverse=True))
            text += '\n\nEverything is back the way it was found.' if not self.not_back() else '\n\nNot everything is back yet. Press Restore settings.'
            if self.dialog('Sweep finished', text, ('Close', 'Open report')): self.open_report()
        def report(): self.chain([['report']], done, step=3)
        def after(): self.run(['restore'], report, step=3, failed=report)            # the report is made either way
        def go(cmds): self.run(cmds[0], (lambda: go(cmds[1:])) if cmds[1:] else after, step=3)
        go(self.session_cmds(lambda S: not S or len(sweeper.matching(S)) == len(APS)) + [['sweep', '--white', '%.4f,%.4f' % (x, y), *self.mode_args()]])

    def do_restore(self):
        self.run(['restore'], lambda: self.check(quiet=True))

    def open_folder(self): os.makedirs(sweeper.SESS_DIR, exist_ok=True); os.startfile(sweeper.SESS_DIR)

    def open_report(self, made=False):
        S = self.session()
        if not S: return
        d = os.path.join(sweeper.SESS_DIR, S['name']); t = lambda f: os.path.getmtime(os.path.join(d, f)) if os.path.exists(os.path.join(d, f)) else 0
        if not made and sweeper.matching(S) and max(t('report.png'), t('report.html')) < t('session.json'): return self.run(['report'], lambda: self.open_report(True))      # a sweep that was stopped, or went on since
        for f in ('report.png', 'report.html'):
            if t(f): os.startfile(os.path.join(d, f)); return
        self.dialog('Report', 'There is no report yet.')

    # ------------------------------------------------------------ state
    def session(self):
        try:
            with open(os.path.join(sweeper.SESS_DIR, 'current.txt')) as f: name = f.read().strip()
            with open(os.path.join(sweeper.SESS_DIR, name, 'session.json'), encoding='utf8') as f: S = json.load(f)
            if not S.get('sweep') and any(not b.get('color_profile') for b in S.get('baseline', {}).values()): return None     # read before BT.2020 was set: start over
            if S.get('filter') != sweeper.filter_for(S.get('model_code')): return None     # with the color filter the other way
            return S if S.get('ccss') == sweeper.ccss_name() else None     # made with another correction file: a new session
        except (OSError, ValueError): return None

    def tick(self):
        self.update_pill(); self.after(30000, self.tick)

    def update_pill(self):
        p = self.proj
        gone = self.setup_missing()
        if gone: text, fg, bg = 'Finish setting up', AMBER, '#3a2c17'
        elif self.busy and not self.quiet: text, fg, bg = 'Measuring…', '#9cc5f5', ACCENT_D
        elif self.busy: text, fg, bg = 'Checking the projector…', SUB, BTN
        elif p and p[0] == 'err': text, fg, bg = p[2], RED, '#3a1d20'
        elif p and p[0] == 'warn': text, fg, bg = 'Needs a look · check again', AMBER, '#3a2c17'
        elif p: text, fg, bg = 'Ready', GREEN, '#173a20'
        else: text, fg, bg = 'Check the projector', SUB, BTN
        self.pill.configure(text=text, colors=(bg, bg, fg))

    def refresh(self):
        S = self.session() or {}
        has = bool(S); B = S.get('baseline', {}); F = sweeper.matching(S)
        shared = sweeper.shared_fit() if not B else None         # with readings of its own, a session uses only its own correction
        fitted = bool(S.get('fit') or shared)
        report = has and (bool(F) or any(os.path.exists(os.path.join(sweeper.SESS_DIR, S['name'], f)) for f in ('report.png', 'report.html')))
        p = self.proj
        sub = {'ok': ('%s · connected' % (p or ('', ''))[1], GREEN), 'warn': ('⚠ ' + (p or ('', ''))[1], AMBER), 'err': ((p or ('', ''))[1].split('. ')[0][:80], RED)}.get((p or [None])[0])
        self.l_sub.configure(text=sub[0] if sub else 'Diffuser correction, white calibration and contrast at every lens aperture', foreground=sub[1] if sub else SUB)
        done = {1: 'screen' in B, 2: 'beam' in B and bool(S.get('fit')), 3: len(F) == len(APS)}
        able = {1: True, 2: 'screen' in B, 3: fitted}
        btns = {1: self.b_screen, 2: self.b_beam, 3: self.b_sweep}
        nxt = next((n for n in (1, 2, 3) if able[n] and not done[n]), None)
        if nxt == 1 and shared and not has: nxt = 3
        busy = self.busy and not self.quiet
        for n, st in self.steps.items():
            st.set('run' if self.running == n else 'done' if done[n] else 'ready' if able[n] else 'locked')
            st.show_hint(not (done[n] and self.shown and self.shown != n))     # room for the running step's list
            btns[n].configure(state='normal' if able[n] and not busy else 'disabled', kind='primary' if n == nxt else 'secondary')
        if S.get('fit'): self.l_corr.configure(text='{:,.0f} lux at the meter = {:.0f} nits on screen.'.format(S['fit']['lux'], S['fit']['nits']) if S['fit'].get('nits') else 'Uses the diffuser correction made in this session.')
        elif shared:
            made = shared.get('made', '')[:16]
            self.l_corr.configure(text='Uses the saved correction from %s. For nits on screen, do steps 1 and 2 first.' % made)
        else: self.l_corr.configure(text='Needs step 2 first.' if 'screen' in B else 'Needs steps 1 and 2 first.')
        self.b_open.configure(state='normal' if report and not busy else 'disabled')
        self.b_restore.configure(state='normal' if self.not_back() and not busy else 'disabled')
        self.b_stop.configure(state='normal' if busy else 'disabled'); self.b_settings.configure(state='disabled' if busy else 'normal')
        f0, fl = F.get('0'), F.get(str(APS[-1]))
        tile = lambda k, v, n='': (self.tiles[k][0].configure(text=v), self.tiles[k][1].configure(text=n))
        tn = sweeper.target_name(S.get('target') or sweeper.D65)
        tile('done', '%d / %d' % (len(F), len(APS)), ('calibrated to %s' % tn) if F else 'after the sweep')
        tile('c0', '{:,}:1'.format(f0['contrast']) if f0 and f0['contrast'] else '—', 'aperture 0' + (' · %.0f nits' % f0['nits'] if f0 and f0.get('nits') else ''))
        tile('c15', '{:,}:1'.format(fl['contrast']) if fl and fl['contrast'] else '—', 'aperture %d' % APS[-1] + (' · %.0f nits' % fl['nits'] if fl and fl.get('nits') else ''))
        if S.get('fit'):
            m = max(S['fit']['check'], key=lambda r: r['diffuser_shift_dE'])
            tile('shift', '%.1f → 0' % m['diffuser_shift_dE'], 'largest, on %s (dE ITP)' % m['color'])
        else: tile('shift', '—', 'after steps 1 and 2')
        self.tv.delete(*self.tv.get_children())
        w0 = (f0 or {}).get('W', [0, 0])[1]
        for i, ap in enumerate(APS):
            f = F.get(str(ap)); tags = ['odd'] if i % 2 else []
            if f: self.tv.insert('', 'end', tags=tags, values=(ap, ' · '.join(map(str, f['gains'])), '%.2f → %.2f' % (f['dE_start'], f['white_dE']),
                                                              ('≈ ' if len({tuple(k) for k in f.get('Ks', ())}) == 1 else '') + '{:,}:1'.format(f['contrast']) if f['contrast'] else '—',
                                                              '%.0f nits' % f['nits'] if f.get('nits') else '%.0f%%' % (100 * f['W'][1] / w0) if w0 else '', f['status']))
            else: self.tv.insert('', 'end', tags=tags + ['todo'], values=(ap, '', '', '', '', ''))
        self.F = F; self.draw_chart(); self.update_pill()

    def chart_soon(self, e=None):
        """once per resize step, and not for a change in height alone"""
        if e and e.width == getattr(self, 'chart_w', None): return
        self.chart_w = e.width
        if self.chart_job: self.after_cancel(self.chart_job)
        self.chart_job = self.after_idle(self.draw_chart)

    def draw_chart(self):
        self.chart_job = None
        c = self.chart; c.delete('all'); D = getattr(self, 'F', {})
        w, h = max(c.winfo_width(), 300), int(c['height']); L, R, T, B = 64, 16, 14, 28
        X = lambda i: L + i * (w - L - R) / (len(APS) - 1)
        if self.v_chart.get() != 'Contrast by aperture': return self.draw_trade(c, D, w, h)
        for i, ap in enumerate(APS): c.create_text(X(i), h - 10, text=str(ap), fill=DIM, font=(F, 9))
        pts = [(i, D[str(ap)]['contrast']) for i, ap in enumerate(APS) if str(ap) in D and D[str(ap)]['contrast']]
        if not pts:
            c.create_line(L, h - B, w - R, h - B, fill=LINE)
            c.create_text((L + w - R) / 2, (h - B) / 2, text='Contrast shows here as each aperture is done', fill=DIM, font=(F, 10)); return
        lo, top, step = sweeper.span([v for _, v in pts], 4); Y = lambda v: T + (top - v) / (top - lo) * (h - T - B)
        for k in range(round((top - lo) / step) + 1):
            v = lo + k * step; c.create_line(L, Y(v), w - R, Y(v), fill=LINE if k else '#3a424e'); c.create_text(L - 10, Y(v), text='{:,.0f}'.format(v), fill=DIM, anchor='e', font=(F, 9))
        xy = [(X(i), Y(v)) for i, v in pts]
        if len(xy) > 1: c.create_line(*[q for p in xy for q in p], fill=ACCENT, width=3, capstyle='round', joinstyle='round')
        for x, y in xy: c.create_image(x, y, image=small_dot(), anchor='center')
        x, y = xy[-1]; c.create_text(x, y - 14, text='{:,}'.format(pts[-1][1]), fill=INK, font=(F, 9, 'bold'), anchor='s' if x < w - 60 else 'se')

    def draw_trade(self, c, D, w, h):
        """a dot per aperture: how much light each step down costs, and what it gives in contrast"""
        L, R, T, B = 64, 30, 22, 28; got = [(ap, D[str(ap)]) for ap in APS if str(ap) in D and D[str(ap)]['contrast']]
        nits = bool(got) and all(f.get('nits') for _, f in got); y0 = D['0']['W'][1] if '0' in D else None
        pts = [(ap, f['nits'] if nits else 100 * f['W'][1] / y0, f['contrast']) for ap, f in got] if nits or y0 else []
        if not pts:
            c.create_line(L, h - B, w - R, h - B, fill=LINE)
            c.create_text((L + w - R) / 2, (h - B) / 2, text='Brightness on screen and contrast show here as each aperture is done', fill=DIM, font=(F, 10)); return
        x0, x1, sx = sweeper.span([p[1] for p in pts], 8); y0_, y1, sy = sweeper.span([p[2] for p in pts], 4)
        X = lambda v: L + (v - x0) / (x1 - x0) * (w - L - R); Y = lambda v: T + (y1 - v) / (y1 - y0_) * (h - T - B)
        for k in range(round((y1 - y0_) / sy) + 1): v = y0_ + k * sy; c.create_line(L, Y(v), w - R, Y(v), fill=LINE if k else '#3a424e'); c.create_text(L - 10, Y(v), text='{:,.0f}'.format(v), fill=DIM, anchor='e', font=(F, 9))
        for k in range(round((x1 - x0) / sx) + 1): c.create_text(X(x0 + k * sx), h - 10, text='{:,g} nits'.format(x0 + k * sx) if nits else '%g%%' % (x0 + k * sx), fill=DIM, font=(F, 9))
        if len(pts) > 1: c.create_line(*[q for _, b, v in pts for q in (X(b), Y(v))], fill=ACCENT, width=3, capstyle='round', joinstyle='round')
        for ap, b, v in pts: c.create_image(X(b), Y(v), image=small_dot(), anchor='center')
        for ap, x, y in sweeper.spread([(ap, X(b) + 10, Y(v) - 12) for ap, b, v in pts], 24, 14): c.create_text(x, y, text=str(ap), fill=INK, font=(F, 9, 'bold'))

    def say(self, text, tag=None):
        self.log.configure(state='normal'); self.log.insert('end', text + '\n', tag or ()); self.log.see('end'); self.log.configure(state='disabled')


RISK = ('This app has not been fully tested. It changes settings on your projector and PGenerator while it measures, and is made to put them back, '
        'but that cannot be promised. Write down the picture settings you care about before you start.\n\nYou use it at your own risk. It comes with no warranty of any kind. It is not made or supported by JVC.')

if __name__ == '__main__':
    ONE = ctypes.WinDLL('kernel32', use_last_error=True).CreateMutexW(None, False, 'JVC NZ Aperture Sweeper') if os.name == 'nt' else None
    if ONE and ctypes.get_last_error() == 183:
        w = tk.Tk(); w.withdraw(); from tkinter import messagebox; messagebox.showinfo('JVC NZ Aperture Sweeper', 'The app is open already.'); sys.exit()
    App().mainloop()
