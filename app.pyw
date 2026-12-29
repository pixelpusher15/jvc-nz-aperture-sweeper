"""JVC NZ Aperture Sweeper: the app. Double-click to open (or: pythonw app.pyw).

The window runs sweeper.py for each step and shows its progress. Settings go to config.json; the
projector's password goes to the system password store (Windows Credential Manager), never to a file.
"""
import datetime as dt, importlib, json, os, queue, subprocess, sys, threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sweeper  # noqa: E402

CONFIG = os.environ.get('SWEEP_CONFIG', os.path.join(HERE, 'config.json'))
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PY = sys.executable.replace('pythonw.exe', 'python.exe')
APS = sweeper.APERTURES
TEMPS = {'6500K': '6500k', 'Custom1': 'custom1'}


def read_config():
    try:
        with open(CONFIG, encoding='utf8') as f: return json.load(f)
    except (OSError, ValueError): return {}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('JVC NZ Aperture Sweeper' + ('  (simulated projector)' if sweeper.SIM else ''))
        self.geometry('1180x840'); self.minsize(1000, 800)
        self.proc = None; self.q = queue.Queue(); self.busy = False; self.after_run = None; self.stopped = False
        style = ttk.Style(self)
        if 'vista' in style.theme_names(): style.theme_use('vista')
        style.configure('Step.TLabel', font=('Segoe UI', 10, 'bold'))
        style.configure('Hint.TLabel', foreground='#5f6b7a')
        style.configure('Big.TButton', padding=(10, 6))
        self.build()
        self.load_settings(); self.refresh()
        self.after(100, self.pump); self.after(1000, self.tick)
        self.protocol('WM_DELETE_WINDOW', self.on_close)

    # ------------------------------------------------------------ layout
    def build(self):
        root = ttk.Frame(self, padding=14); root.pack(fill='both', expand=True)
        left = ttk.Frame(root, width=430); left.pack(side='left', fill='y'); left.pack_propagate(False)
        right = ttk.Frame(root); right.pack(side='left', fill='both', expand=True, padx=(16, 0))

        s = ttk.LabelFrame(left, text='Settings', padding=10); s.pack(fill='x')
        self.v_proj, self.v_pgen, self.v_ccss = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for r, (lab, var) in enumerate((('Projector address', self.v_proj), ('PGenerator address', self.v_pgen), ('CCSS file', self.v_ccss))):
            ttk.Label(s, text=lab).grid(row=r, column=0, sticky='w', pady=2)
            ttk.Entry(s, textvariable=var, width=30).grid(row=r, column=1, sticky='we', pady=2, padx=(8, 0))
        ttk.Button(s, text='Browse…', command=self.browse_ccss).grid(row=2, column=2, padx=(6, 0))
        b = ttk.Frame(s); b.grid(row=3, column=0, columnspan=3, sticky='w', pady=(8, 0))
        ttk.Button(b, text='Save settings', command=self.save_settings).pack(side='left')
        ttk.Button(b, text='Projector password…', command=self.ask_password).pack(side='left', padx=8)
        self.l_pw = ttk.Label(b, style='Hint.TLabel'); self.l_pw.pack(side='left')
        s.columnconfigure(1, weight=1)

        st = ttk.LabelFrame(left, text='Steps', padding=10); st.pack(fill='both', expand=True, pady=(12, 0))
        self.ticks = {}
        def step(n, title, hint):
            f = ttk.Frame(st); f.pack(fill='x', pady=(8 if n > 1 else 0, 0))
            t = ttk.Label(f, text='', width=2, foreground='#0a8a2a', font=('Segoe UI', 11, 'bold')); t.pack(side='left')
            ttk.Label(f, text='%d. %s' % (n, title), style='Step.TLabel').pack(side='left')
            self.ticks[n] = t
            if hint: ttk.Label(st, text=hint, style='Hint.TLabel', wraplength=380, justify='left').pack(fill='x', padx=(22, 0))
            row = ttk.Frame(st); row.pack(fill='x', padx=(22, 0), pady=(4, 0)); return row
        r = step(1, 'Check the projector', 'Projector on, receiver on PGen, AutoCal and HCFR closed, Home Assistant\'s JVC integration off.')
        self.b_check = ttk.Button(r, text='Check', command=self.do_check); self.b_check.pack(side='left')
        self.l_check = ttk.Label(r, style='Hint.TLabel', wraplength=300); self.l_check.pack(side='left', padx=8)

        r = step(2, 'Start a session', 'When was LD Power set to 100? Readings count after an hour.')
        self.v_since = tk.StringVar()
        ttk.Entry(r, textvariable=self.v_since, width=17).pack(side='left')
        ttk.Button(r, text='Now', width=5, command=lambda: self.v_since.set(dt.datetime.now().strftime('%Y-%m-%d %H:%M'))).pack(side='left', padx=4)
        self.b_new = ttk.Button(r, text='Start', command=self.do_new); self.b_new.pack(side='left', padx=4)
        self.l_warm = ttk.Label(st, style='Hint.TLabel'); self.l_warm.pack(fill='x', padx=(22, 0))

        r = step(3, 'Screen baseline', 'Meter on its stand facing the screen, aimed at the middle of the window.')
        self.b_screen = ttk.Button(r, text='Measure', command=lambda: self.do_baseline('screen')); self.b_screen.pack(side='left')
        r = step(4, 'Beam baseline', 'Meter in the beam facing the lens, diffuser over the sensor. Leave it there to the end.')
        self.b_beam = ttk.Button(r, text='Measure', command=lambda: self.do_baseline('beam')); self.b_beam.pack(side='left')
        r = step(5, 'Diffuser correction', None)
        self.b_fit = ttk.Button(r, text='Make it', command=self.do_fit); self.b_fit.pack(side='left')
        self.l_fit = ttk.Label(r, style='Hint.TLabel'); self.l_fit.pack(side='left', padx=8)
        r = step(6, 'Sweep every aperture', 'Calibrates white and measures contrast at each one. About 45 s each.')
        self.v_temp = tk.StringVar(value='6500K')
        ttk.Combobox(r, textvariable=self.v_temp, values=list(TEMPS), width=8, state='readonly').pack(side='left')
        self.b_sweep = ttk.Button(r, text='Run sweep', command=self.do_sweep); self.b_sweep.pack(side='left', padx=6)
        self.pb = ttk.Progressbar(st, maximum=len(APS)); self.pb.pack(fill='x', padx=(22, 0), pady=(6, 0))
        r = step(7, 'Report', None)
        self.b_report = ttk.Button(r, text='Make report', command=self.do_report); self.b_report.pack(side='left')
        self.b_open = ttk.Button(r, text='Open', command=self.open_report); self.b_open.pack(side='left', padx=6)

        top = ttk.Frame(right); top.pack(fill='x')
        self.l_session = ttk.Label(top, font=('Segoe UI', 11, 'bold')); self.l_session.pack(side='left')
        self.b_restore = ttk.Button(top, text='Put projector settings back', command=self.do_restore); self.b_restore.pack(side='right')
        self.b_stop = ttk.Button(top, text='Stop', command=self.stop); self.b_stop.pack(side='right', padx=8)
        cols = ('ap', 'gains', 'err', 'con', 'light', 'status')
        self.tv = ttk.Treeview(right, columns=cols, show='headings', height=16)
        for c, h, w in zip(cols, ('Aperture', 'Gains R, G, B', 'White error', 'Contrast', 'Light', 'Status'), (80, 120, 130, 100, 70, 220)):
            self.tv.heading(c, text=h); self.tv.column(c, width=w, anchor='center' if c != 'status' else 'w')
        self.tv.pack(fill='x', pady=(6, 0))
        ttk.Label(right, text='What it is doing', style='Step.TLabel').pack(anchor='w', pady=(12, 2))
        lf = ttk.Frame(right); lf.pack(fill='both', expand=True)
        self.log = tk.Text(lf, height=10, wrap='word', font=('Consolas', 9), relief='flat', background='#f6f7f9', state='disabled')
        sb = ttk.Scrollbar(lf, command=self.log.yview); self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side='left', fill='both', expand=True); sb.pack(side='left', fill='y')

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
        if not quiet: self.say('Settings saved.')

    def browse_ccss(self):
        f = filedialog.askopenfilename(title='CCSS file for your projector', filetypes=[('CCSS', '*.ccss'), ('All files', '*.*')])
        if f: self.v_ccss.set(f)

    def show_pw(self):
        self.l_pw.configure(text='password saved' if sweeper.saved_password() else 'no password saved')

    def ask_password(self, then=None):
        self.save_settings(quiet=True)
        if not sweeper.JVC_HOST: messagebox.showinfo('Projector password', 'Enter the projector\'s address first.'); return
        d = tk.Toplevel(self); d.title('Projector password'); d.transient(self); d.resizable(False, False); d.grab_set()
        f = ttk.Frame(d, padding=16); f.pack()
        ttk.Label(f, text='Network password for the projector at %s' % sweeper.JVC_HOST).pack(anchor='w')
        v = tk.StringVar(); e = ttk.Entry(f, textvariable=v, show='•', width=34); e.pack(fill='x', pady=8); e.focus_set()
        msg = ttk.Label(f, style='Hint.TLabel', wraplength=320,
                        text='Kept in %s once the projector accepts it. Never written to a file.' % sweeper.keystore_name()); msg.pack(anchor='w')
        bb = ttk.Frame(f); bb.pack(anchor='e', pady=(10, 0))
        def ok(*_):
            pw = v.get()
            if not pw: return
            msg.configure(text='Checking with the projector…', foreground='#5f6b7a'); d.update()
            def work():
                try: r = sweeper.try_password(pw)
                except Exception as ex: r = ex
                self.q.put(('call', lambda: done(r)))
            threading.Thread(target=work, daemon=True).start()
        def done(r):
            if isinstance(r, Exception): msg.configure(text=str(r), foreground='#b3261e'); return
            if r is None: msg.configure(text='The projector refused that password.', foreground='#b3261e'); v.set(''); return
            d.destroy(); self.show_pw()
            self.say('Password accepted by the projector%s.' % (' and saved in ' + sweeper.keystore_name() if r == 'saved' else ' (no password store here: not saved)'))
            if then: then()
        ttk.Button(bb, text='Cancel', command=d.destroy).pack(side='right')
        ttk.Button(bb, text='OK', command=ok).pack(side='right', padx=6)
        d.bind('<Return>', ok); d.bind('<Escape>', lambda *_: d.destroy())

    # ------------------------------------------------------------ running steps
    def run(self, args, done=None, retry=None):
        if self.busy: return
        self.save_settings(quiet=True)
        self.busy = True; self.stopped = False; self.refresh()
        self.say('\n> ' + ' '.join(args))
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        self.proc = subprocess.Popen([PY, os.path.join(HERE, 'sweeper.py'), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, cwd=HERE, env=env, creationflags=NO_WINDOW, text=True, encoding='utf-8', errors='replace')
        self.out = []
        def reader(p):
            for line in p.stdout: self.q.put(('line', line.rstrip()))
            p.wait(); self.q.put(('end', p.returncode))
        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()
        self.after_run = (done, retry or (lambda: self.run(args, done)))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'call': val()
                elif kind == 'line':
                    self.out.append(val); self.say(val)
                    if 'DONE' in val or 'baseline,' in val: self.refresh()
                else: self.finished(val)
        except queue.Empty: pass
        self.after(100, self.pump)

    def finished(self, code):
        self.busy = False; self.proc = None
        done, retry = self.after_run or (None, None)
        self.refresh()
        if self.stopped: return
        if code == 0:
            if done: done()
            return
        err = next((l for l in reversed(self.out) if l.split(':')[0] in ('PROJECTOR', 'METER', 'PATTERN GENERATOR') or l.startswith('PATTERN GENERATOR')), None)
        if err and 'NEEDS PASSWORD' in err:
            self.ask_password(then=retry); return
        text = err or (self.out[-1] if self.out else 'It stopped with an error.')
        messagebox.showerror('JVC NZ Aperture Sweeper', text.split(': ', 1)[-1] if err else text)

    def stop(self):
        if not self.proc: return
        self.stopped = True; self.kill(); self.say('Stopped.')
        if self.session():
            self.after(500, lambda: self.run(['restore']))

    def kill(self):
        """stop the step and anything it started (spotread holds the meter otherwise)"""
        if os.name == 'nt': subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.proc.pid)], capture_output=True, creationflags=NO_WINDOW)
        else: self.proc.kill()

    def on_close(self):
        if self.busy and not messagebox.askyesno('Quit', 'A step is running. Stop it, put the projector settings back and quit?'): return
        if self.proc:
            self.kill()
            if self.session(): subprocess.run([PY, os.path.join(HERE, 'sweeper.py'), 'restore'], cwd=HERE, creationflags=NO_WINDOW, timeout=60)
        self.destroy()

    # ------------------------------------------------------------ the steps
    def do_check(self):
        def done():
            info = [l.strip() for l in self.out if l.startswith('  ')]
            warn = [l.split('WARNING: ', 1)[1] for l in info if 'WARNING' in l]
            self.l_check.configure(text=(info[0] if info else '') + ('  ⚠ ' + ' '.join(warn) if warn else ': ready'),
                                   foreground='#a15c00' if warn else '#0a8a2a')
            self.ticks[1].configure(text='✓')
        self.run(['check'], done)

    def do_new(self):
        since = self.v_since.get().strip()
        try: dt.datetime.strptime(since, '%Y-%m-%d %H:%M')
        except ValueError: messagebox.showinfo('Start a session', 'Enter when LD Power was set to 100, like 2026-12-29 18:30 (or press Now).'); return
        name = dt.datetime.now().strftime('%Y-%m-%d_%H%M%S')
        self.run(['new', name, '--ld100-since', since])

    def do_baseline(self, pos):
        text = ('Put the meter on its stand facing the screen, aimed at the middle of the white window.' if pos == 'screen' else
                'Put the meter in the beam facing the lens, with the diffuser over the sensor, inside the white window and not right at the lens.\n\nLeave it there until the sweep is finished.')
        if not self.warm_ok() or not messagebox.askokcancel('Place the meter', text): return
        self.run(['baseline', '--pos', pos])

    def do_fit(self): self.run(['fit'])

    def do_sweep(self):
        if not self.warm_ok(): return
        self.run(['sweep', '--temp', TEMPS[self.v_temp.get()]], done=lambda: self.say('Sweep finished. Projector settings put back.'))

    def do_report(self): self.run(['report'], done=self.open_report)

    def do_restore(self): self.run(['restore'])

    def open_report(self):
        S = self.session()
        if not S: return
        for f in ('report.png', 'report.html'):
            p = os.path.join(sweeper.SESS_DIR, S['name'], f)
            if os.path.exists(p): os.startfile(p); return
        messagebox.showinfo('Report', 'Make the report first.')

    # ------------------------------------------------------------ state
    def session(self):
        try:
            with open(os.path.join(sweeper.SESS_DIR, 'current.txt')) as f: name = f.read().strip()
            with open(os.path.join(sweeper.SESS_DIR, name, 'session.json'), encoding='utf8') as f: return json.load(f)
        except (OSError, ValueError): return None

    def warm_min(self, S):
        try: return (dt.datetime.now() - dt.datetime.strptime(S['ld100_since'], '%Y-%m-%d %H:%M')).total_seconds() / 60
        except (KeyError, ValueError): return None

    def warm_ok(self):
        S = self.session(); m = self.warm_min(S) if S else None
        if m is not None and m < sweeper.WARM_MIN:
            return messagebox.askyesno('Still warming up', 'LD Power has been at 100 for %d minutes. Readings count after %d.\n\nMeasure anyway?' % (m, sweeper.WARM_MIN))
        return True

    def tick(self):
        S = self.session(); m = self.warm_min(S) if S else None
        if m is None: self.l_warm.configure(text='')
        elif m < sweeper.WARM_MIN: self.l_warm.configure(text='LD Power 100 for %d min: ready in %d min' % (m, sweeper.WARM_MIN - m), foreground='#a15c00')
        else: self.l_warm.configure(text='LD Power 100 for %d min: ready' % m, foreground='#0a8a2a')
        self.after(30000, self.tick)

    def refresh(self):
        S = self.session()
        has = bool(S); B = (S or {}).get('baseline', {}); F = (S or {}).get('sweep', {})
        fitted = bool((S or {}).get('fit')) or os.path.exists(os.path.join(sweeper.SESS_DIR, 'diffuser_correction.json'))
        self.l_session.configure(text=('Session %s · %s' % (S['name'], S.get('model', ''))) if S else 'No session yet')
        if S and not self.v_since.get(): self.v_since.set(S.get('ld100_since', ''))
        for n, ok in ((2, has), (3, 'screen' in B), (4, 'beam' in B), (5, bool((S or {}).get('fit'))), (6, len(F) == len(APS)),
                      (7, bool(S) and os.path.exists(os.path.join(sweeper.SESS_DIR, S['name'], 'report.png')))):
            self.ticks[n].configure(text='✓' if ok else '')
        if S and S.get('fit'):
            self.l_fit.configure(text='largest shift %.1f, corrected' % max(r['diffuser_shift_dE'] for r in S['fit']['check']))
        idle = 'disabled' if self.busy else 'normal'
        self.b_check.configure(state=idle); self.b_new.configure(state=idle)
        for b, ok in ((self.b_screen, has), (self.b_beam, has), (self.b_fit, 'screen' in B and 'beam' in B),
                      (self.b_sweep, has and fitted), (self.b_report, bool(F)), (self.b_open, bool(F)), (self.b_restore, has)):
            b.configure(state='normal' if ok and not self.busy else 'disabled')
        self.b_stop.configure(state='normal' if self.busy else 'disabled')
        self.tv.delete(*self.tv.get_children())
        w0 = F.get('0', {}).get('W', [0, 0])[1]
        for ap in APS:
            f = F.get(str(ap))
            if f: self.tv.insert('', 'end', values=(ap, ', '.join(map(str, f['gains'])), '%.2f → %.2f' % (f['dE_start'], f['white_dE']),
                                                    '{:,}:1'.format(f['contrast']) if f['contrast'] else '-',
                                                    '%.0f%%' % (100 * f['W'][1] / w0) if w0 else '', f['status']))
            else: self.tv.insert('', 'end', values=(ap, '', '', '', '', ''))
        self.pb.configure(value=len(F))

    def say(self, text):
        self.log.configure(state='normal'); self.log.insert('end', text + '\n'); self.log.see('end'); self.log.configure(state='disabled')


if __name__ == '__main__':
    App().mainloop()
