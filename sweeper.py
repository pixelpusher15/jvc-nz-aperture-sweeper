#!/usr/bin/env python
"""JVC NZ Aperture Sweeper: a diffuser correction, then white calibration and contrast at every lens aperture
of a JVC DLA-NZ series laser projector.

Plain-language guide: README.md next to this file.

1. baseline --pos screen   meter on the screen (spotread -p), aperture 0, High Bright: white, red, green, blue
2. baseline --pos beam     meter in the beam facing the lens, diffuser on (spotread -a): the same four
3. fit                     one 3x3 correction that turns diffuser readings into screen readings
4. sweep                   meter still in the beam: at every aperture, calibrate white to D65 (or --white x,y) with
                           Gain red/green/blue (each change checked with a new reading), then contrast
5. report / restore        results.csv, report.html, report.png / settings put back as they were

The model's CCSS is used for every reading; the diffuser correction goes on top of it. Patterns are 10%
windows from the PGenerator. The projector is driven over its own network control (TCP 20554), so no
home automation is needed; only one controller may be connected at a time.

Commands (run from anywhere):
  check    [--meter screen|beam]         projector, pattern generator, meter files; optionally one reading
  new      NAME   start a session
  baseline --pos screen|beam
  fit
  sweep    [--mode custom1|custom2] [--apertures 0,-1,...] [--redo] [--keep]
  report
  restore
  password [--forget]                     enter (or remove) the projector's network password; it is kept in the
                                          system's password store (Windows Credential Manager, macOS Keychain)
Addresses and files are set in config.json next to this script (copy config.example.json).
Set SWEEP_SIM=1 to run everything against a simulated projector and meter.
"""
import argparse, datetime as dt, getpass, glob, hashlib, html as html_, json, math, os, queue, re, shutil, socket, subprocess, sys, threading, time
import numpy as np

HERE = os.environ.get('SWEEP_HOME') or os.path.dirname(os.path.abspath(__file__))      # settings and sessions; the .exe keeps them in the user's own folder
SIM = os.environ.get('SWEEP_SIM') == '1'

# ---------------------------------------------------------------- settings: config.json, then SWEEP_* environment variables
ARGYLL_URL = 'https://www.argyllcms.com/downloadwin.html'
def find_spotread():
    """ArgyllCMS's spotread: on the PATH, with JVC's AutoCal, or unzipped in one of the usual places"""
    e = lambda k: os.environ.get(k, ''); home = os.path.expanduser('~')
    hit = shutil.which('spotread')
    if hit: return hit
    for g in (os.path.join(e('ProgramFiles(x86)'), 'JVCKENWOOD', '*', 'ArgyllCMS', 'spotread.exe'), os.path.join(e('ProgramFiles'), 'JVCKENWOOD', '*', 'ArgyllCMS', 'spotread.exe'),
              *(os.path.join(d, 'Argyll*', 'bin', 'spotread.exe') for d in (e('ProgramFiles'), e('ProgramFiles(x86)'), 'C:\\', 'C:\\Tools', HERE, home, os.path.join(e('APPDATA'), 'DisplayCAL', 'dl'))),
              *(os.path.join(home, d, 'Argyll*', sub, 'spotread.exe') for d in ('Downloads', 'Desktop', 'Documents') for sub in ('bin', os.path.join('*', 'bin'))),
              '/Applications/Argyll*/bin/spotread', '/usr/bin/spotread', '/usr/local/bin/spotread'):
        hits = sorted(glob.glob(g)) if os.path.isabs(g) else []
        if hits: return hits[-1]
    return ''
class ConfigError(ValueError): pass
def _settings():
    c = dict(projector='', pgenerator='', ccss='', spotread='', model_name='', model_code='', filter='out', aperture_min=-15, password_style='hash', meter='',
             sessions=os.path.join(HERE, 'sessions'))
    f = os.environ.get('SWEEP_CONFIG', os.path.join(HERE, 'config.json'))
    if os.path.exists(f):
        try:
            with open(f, encoding='utf-8-sig') as h: got = json.load(h)
            if not isinstance(got, dict): raise ValueError('it is not a list of settings')
        except ValueError as e:
            raise ConfigError('%s cannot be read: %s. In a path, write / or \\\\ instead of a single \\.' % (f, e))
        c.update({k: v for k, v in got.items() if not k.startswith('_')})
    for k in list(c):
        if os.environ.get('SWEEP_' + k.upper()): c[k] = os.environ['SWEEP_' + k.upper()]
    for k in ('ccss', 'spotread', 'sessions'):
        if c[k]: c[k] = os.path.expandvars(os.path.expanduser(c[k]))
    if not c['spotread'] or not os.path.exists(c['spotread']): c['spotread'] = find_spotread() or c['spotread']      # moved or deleted: look again
    try: c['aperture_min'] = int(c['aperture_min'])
    except (TypeError, ValueError): raise ConfigError('%s: aperture_min must be a whole number, like -15' % f)
    if SIM and not os.environ.get('SWEEP_SESSIONS'): c['sessions'] += '-sim'         # never mixed with real measurements
    return c
try: CFG = _settings()
except ConfigError as e:
    if __name__ == '__main__': sys.exit(str(e))
    raise                                         # the app shows it in a window
SESS_DIR, SPOTREAD = CFG['sessions'], CFG['spotread']
NO_CCSS = CFG['ccss'].strip().lower() == 'none'       # chosen on purpose: read without a correction file
CCSS = '' if NO_CCSS else CFG['ccss']
FILTER = 'in' if str(CFG['filter']).strip().lower() in ('in', 'on') else 'out'      # measure with the color filter in the light, or out of it
def ccss_name(): return 'none' if NO_CCSS else os.path.basename(CCSS) if CCSS else 'sim.ccss' if SIM else ''
PGEN_HOST = CFG['pgenerator'] or ('pgenerator.sim' if SIM else '')
JVC_HOST = CFG['projector'] or ('projector.sim' if SIM else '')
JVC_PORT = 20554
EDGE = next((e for e in (os.path.join(os.environ.get(k, ''), 'Microsoft', 'Edge', 'Application', 'msedge.exe') for k in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')) if os.path.exists(e)), '')
# the projector's MD answer, by JVC's command specifications; others show as their code. RS and other regional names share the codes
MODELS = {'D8A2': 'DLA-NZ500', 'D8A1': 'DLA-NZ700', 'B8A2': 'DLA-NZ800', 'B8A1': 'DLA-NZ900', 'B5A3': 'DLA-NZ7', 'B5A2': 'DLA-NZ8', 'B5A1': 'DLA-NZ9'}
HAS_FILTER = ('D8A1', 'B8A2', 'B8A1', 'B5A2', 'B5A1')         # models with a color filter that some Color Profiles move into the light
FILTER_IN = ('0B', '25')                  # those profiles: BT.2020 (Wide) and Off (Wide)
def filter_for(code):
    """'in' or 'out', as chosen; None for a model without a filter"""
    return FILTER if code in HAS_FILTER else None
def ccss_filter(name):
    """what a correction file's name says it was made with: 'in', 'out' or None"""
    m = re.search(r'filter[\s_-]*(on|in|off|out)(?![a-z])', name, re.I); return None if not m else 'in' if m.group(1).lower() in ('on', 'in') else 'out'
def need(value, what):
    if not value and not SIM: sys.exit('Set %s in config.json (copy config.example.json to start).' % what)
    return value

D65 = (0.3127, 0.3290)
APERTURES = list(range(0, max(-15, min(0, int(CFG['aperture_min']))) - 1, -1))
GAIN_MIN, GAIN_MAX = -255, 0
POS_FLAGS = {'screen': ['-p'], 'beam': ['-a']}
PATTERNS = dict(W=(255, 255, 255), R=(255, 0, 0), G=(0, 255, 0), B=(0, 0, 255), K=(0, 0, 0))
HIGH_BRIGHT = '09'
WIDE = '24'                                     # Color Profile BT.2020 (Normal): the widest that puts no filter in the light
LASER_100 = 219                                 # the laser current LD Power 100 stands for (0 is 109)
NATURAL = '03'                                  # the picture mode that takes it
PROFILES = {'00': 'Off', '03': 'BT.709', '04': 'Cinema', '08': 'Video', '0B': 'BT.2020 (Wide)', '25': 'Off (Wide)', '21': 'DCI', '23': 'Vivid', '24': 'BT.2020 (Normal)', '26': 'Auto'}
LEVELS = {'0': 'Standard (16-235)', '1': 'Enhanced (0-255)', '2': 'Super White (16-255)', '3': 'Auto'}
# what the PGenerator has to send: RGB, full range, BT.2020, SDR (the patterns are 0 to 255)
PGEN_WANT = {'COLOR_FORMAT': '0', 'RGB_QUANT_RANGE': '2', 'COLORIMETRY': '9', 'IS_SDR': '1', 'IS_HDR': '0', 'IS_LL_DOVI': '0', 'IS_STD_DOVI': '0'}
MODES = {'custom1': '0A', 'custom2': '0B'}      # where gains are changed: one of these, based on High Bright, and nowhere else
GAIN_TEMPS = ('0A', '0B', '0C', '14')           # the color temperatures that have gains, by JVC's specification
TEMP_NAMES = {'00': '5500K', '02': '6500K', '04': '7500K', '08': '9300K', '09': 'High Bright', '0A': 'Custom1', '0B': 'Custom2',
              '0C': 'HDR10', '14': 'HLG', '15': 'HDR10+'}
DE_OK = 0.5        # white is done below this dE ITP
MAX_ROUNDS = 6
P_START = 2.2      # first guess for light vs gain: light ~ ((256+g)/256)^p; learned from the readings
APERTURE_WAIT = 5  # s for the aperture motor

# ---------------------------------------------------------------- color math (as fast/gm.py)
_M = np.array([[0.3592832590121217, 0.6976051147779502, -0.0358915932320290],
               [-0.1920808463704993, 1.1004767970374321, 0.0753748658519118],
               [0.0070797844607479, 0.0748396662186362, 0.8433265453898765]])
def _pq(n):
    y = (max(n, 0) / 1e4) ** 0.1593017578125
    return ((0.8359375 + 18.8515625 * y) / (1 + 18.6875 * y)) ** 78.84375
def _itp(v):
    l, m, s = [_pq(x) for x in _M @ v]
    return np.array([(l + m) / 2, .5 * (6610 * l - 13613 * m + 7003 * s) / 4096, (17933 * l - 17390 * m - 543 * s) / 4096])
def dE(a, b): return 720 * float(np.linalg.norm(_itp(np.asarray(a, float)) - _itp(np.asarray(b, float))))
def xyz_of_xy(x, y, Y=1.0): return np.array([x / y * Y, Y, (1 - x - y) / y * Y])
def xy(v): v = np.asarray(v, float); s = v.sum(); return (v[0] / s, v[1] / s) if s > 0 else (0.0, 0.0)
D65_XYZ = xyz_of_xy(*D65)
TARGET = list(D65)                          # the white to calibrate to; sweep --white x,y changes it
def target_xyz(): return xyz_of_xy(*TARGET)
WHITES = {'D75': (0.2990, 0.3149), 'D70': (0.3053, 0.3216), 'D65': D65, 'D60': (0.3216, 0.3377), 'DCI': (0.3140, 0.3510)}   # CIE daylight, and DCI
def target_name(t=None):
    t = t or TARGET
    for n, k in WHITES.items():
        if abs(k[0] - t[0]) < 5e-5 and abs(k[1] - t[1]) < 5e-5: return n
    return 'x %.4f, y %.4f' % tuple(t)
def white_dE(v, t=None):
    """color error of a white against the target, brightness left out: both scaled to 100 nits"""
    v = np.asarray(v, float)
    return dE(v / v[1] * 100, xyz_of_xy(*(t or TARGET)) * 100) if v[1] > 0 else float('nan')

def prog(stage, i='', n='', detail=''):
    """a progress line for the app: »stage|i|n|detail"""
    print('\u00bb%s|%s|%s|%s' % (stage, i, n, detail), flush=True)
PATTERN_WORDS = dict(W='white', R='red', G='green', B='blue', K='black')
def dE_scaled(a, b, ref_Y):
    k = 100 / ref_Y
    return dE(np.asarray(a) * k, np.asarray(b) * k)

def nap(sec):
    if not SIM: time.sleep(sec)

# ---------------------------------------------------------------- simulated projector and meter (SWEEP_SIM=1)
_sim = dict(pattern='K', dc=os.environ.get('SWEEP_SIM_DC', '0'), pm='03', ip='6', laser=219, others={}, ap=-5, prof='26', level='3', pgen=dict(PGEN_WANT, COLORIMETRY='2'), offs={'0A': [1, 0, -2], '0B': [0, 0, 0]}, temp='02', gains={'0A': [-4, -9, -22], '0B': [-30, 0, -7]}, corr={'0A': '02', '0B': '04'}, pos='screen')
_SIM_STATE = os.environ.get('SWEEP_SIM_STATE')
if SIM and _SIM_STATE and os.path.exists(_SIM_STATE): _sim.update(json.load(open(_SIM_STATE)))
_SIM_P = np.array([[.62, .20, .17], [.30, .70, .07], [.01, .09, .98]])     # native primaries, columns R G B
_SIM_TEMP = {'09': (1, 1, 1), '02': (.97, .93, .90), '04': (.90, .92, 1)}   # what each color temperature does to the channels
_SIM_DIFF = np.array([[1.012, .010, -.004], [.006, .995, .002], [-.003, .012, 1.045]])  # screen -> diffuser
def sim_save():
    if _SIM_STATE:
        with open(_SIM_STATE + '.tmp', 'w') as f: json.dump({k: _sim[k] for k in ('ap', 'temp', 'gains', 'corr', 'dc', 'prof', 'level', 'offs', 'pgen', 'pm', 'laser', 'others', 'ip')}, f)
        swap(_SIM_STATE + '.tmp', _SIM_STATE)
def sim_read(pos):
    rng = np.random.default_rng(abs(hash((_sim['pattern'], _sim['ap'], str(_sim['gains']), pos, time.time_ns()))) % 2**32)
    a = -_sim['ap']
    P = _SIM_P * np.array([1 - .004 * a, 1, 1 + .009 * a]) * (1 - .045 * a) * 150 / 1.17
    g = _sim['gains'].get(_sim['temp'], [0, 0, 0])
    f = ((256 + np.array(g, float)) / 256) ** 1.6
    clip = float(os.environ.get('SWEEP_SIM_CLIP', 0)); f[0] = min(1, f[0] / ((256 + clip) / 256) ** 1.6)      # red has no effect above this gain
    f = np.array(_SIM_TEMP[_sim['corr'].get(_sim['temp'], _sim['temp'])]) * f
    rgb = np.array(PATTERNS[_sim['pattern']]) / 255.0
    black = P.sum(1) / (24000 * (1 + .1 * a))
    v = P @ (rgb * f) + black
    if pos == 'beam': v = 42 * _SIM_DIFF @ v
    time.sleep(float(os.environ.get('SWEEP_SIM_READ', 0)))   # to watch the app's progress in a test
    return list(v * (1 + rng.normal(0, .0008, 3)))

# ---------------------------------------------------------------- pattern generator
_frame = []
def window():
    """(w, h) of the 10% window and the frame it is for: its size follows what the PGenerator sends"""
    if not _frame:
        r = (4096, 2160) if SIM else None
        if not r:
            m = re.match(r'(\d{3,5})x(\d{3,5})', pgen_ask(PGEN_HOST, 'CMD:GET_RESOLUTION'))
            if not m: raise PgenError('it does not say which resolution it sends')
            r = (int(m.group(1)), int(m.group(2)))
        _frame[:] = r
    w, h = _frame; return round(w * math.sqrt(.1)), round(h * math.sqrt(.1))
def window_text(): w = window(); return '10%% (%dx%d of %dx%d)' % (*w, *_frame)
def show(name, tries=2):
    _sim['pattern'] = name
    if SIM: return
    r, g, b = PATTERNS[name]
    if not PGEN_HOST: raise PgenError('its address is not set')
    for left in reversed(range(tries)):      # the same pattern twice does no harm
        try: pgen_ask(PGEN_HOST, 'RGB=RECTANGLE;%d,%d;100;%d,%d,%d;0,0,0;-1,-1' % (*window(), r, g, b)); return
        except PgenError:
            if not left: raise
            time.sleep(1)
class PgenError(RuntimeError): host = None

def pgen_ask(host, cmd, timeout=5):
    try: return _pgen_ask(host, cmd, timeout)
    except PgenError as e: e.host = host; raise
def _pgen_ask(host, cmd, timeout):
    """send one command and return what follows OK. A PGenerator (seen on 1.5) answers OK, or OK:value, then 02 0D, within
    about 50 ms. Anything else is an error: a pattern that never came up would be measured as if it had."""
    end = time.monotonic() + timeout; buf = b''
    try:
        with socket.create_connection((host, 85), timeout=timeout) as s:
            s.sendall(cmd.encode() + b'\x02\r')
            while b'\x02' not in buf:
                left = end - time.monotonic()
                if left <= 0: raise socket.timeout()
                s.settimeout(left); d = s.recv(4096)
                if not d: raise PgenError('it closed the connection without a full reply')
                buf += d
                if len(buf) > 65536: raise PgenError('its reply makes no sense')
    except socket.timeout: raise PgenError('no reply within %g seconds. If it is on, it may be stuck: restart it' % timeout)
    except OSError as e: raise PgenError(str(e))
    r = buf.split(b'\x02')[0].decode('latin1').strip()
    if r != 'OK' and not r.startswith('OK:'): raise PgenError('it replied "%s" instead of OK' % r[:60])
    return r[3:]

def pgen_get(k, host=None): return _sim['pgen'][k] if SIM else pgen_ask(host or PGEN_HOST, 'CMD:GET_PGENERATOR_CONF_' + k)
def pgen_set(new, host=None):
    """change its settings, restart it (they count only then) and check"""
    if SIM: _sim['pgen'].update(new); sim_save(); return
    host = host or PGEN_HOST
    for k, v in new.items(): pgen_ask(host, 'CMD:SET_PGENERATOR_CONF_%s:%s' % (k, v))
    time.sleep(.2); pgen_ask(host, 'RESTARTPGENERATOR:', 15); end = time.time() + 25
    while True:
        try: got = {k: pgen_get(k, host) for k in new}; break
        except PgenError:
            if time.time() > end: raise PgenError('it did not come back after its restart')
            time.sleep(.5)
    bad = [k for k in new if got[k] != new[k]]
    if bad: raise PgenError('it did not take %s' % ', '.join('%s %s' % (k, new[k]) for k in bad))
def pgen_signal():
    """RGB full range, BT.2020, SDR; what it was goes in the as-found note, and stays changed until `restore`"""
    if not PGEN_HOST: raise PgenError('its address is not set')
    no_left_over(); prog('pgen'); was = {k: pgen_get(k) for k in PGEN_WANT}; new = {k: v for k, v in PGEN_WANT.items() if was[k] != v}
    if not new: return
    f = found_pending() or dict(t=now()); old = dict(was, **f.get('pgen', {}))         # the first note of it is how it was found
    if f.get('pgen') and f.get('pgen_host', PGEN_HOST) != PGEN_HOST: raise PgenError('another PGenerator (%s) is not back to its own settings yet. Use Restore settings first' % f['pgen_host'])
    _found_save(dict(f, pgen={k: old[k] for k in set(new) | set(f.get('pgen', {}))}, pgen_host=PGEN_HOST))
    pgen_set(new); print('PGenerator set to BT.2020, RGB full range (0-255), SDR.'); nap(6)      # the picture drops while everything locks on again

# ---------------------------------------------------------------- projector network control (JVC, TCP 20554)
class JvcError(RuntimeError): pass
OFFSETS = ('PMOR', 'PMOG', 'PMOB')
GAINS = ('PMGR', 'PMGG', 'PMGB')
DYNAMIC = {'1': 'Low', '2': 'High', '3': 'Balanced'}     # as an NZ500 names them

def _hex4(v): return '%04X' % (int(v) & 0xFFFF)
def _num(h):
    try: v = int(h, 16)
    except (TypeError, ValueError): raise JvcError('the projector gave an answer that makes no sense (%r)' % (h,))
    return v - 0x10000 if v >= 0x8000 else v

class Jvc:
    """JVC's public commands: '!' sets, '?' reads; header 89 01, end 0A. One command at a time."""
    host = JVC_HOST
    guard = None        # (color temperature, picture mode or None): the only one gains, offsets and Correction may be written in
    late = False        # a question went unanswered: its answer may still come, and must not be taken for the next one's
    def __init__(self, patience=12):
        self.s = None; self.last = 0
        end = time.time() + patience
        while not SIM:                            # just after a connection ends, the projector can refuse the next one for a while
            try: self._connect(); break
            except JvcError as e:
                if 'password' in str(e) or time.time() > end: raise
                self.close(); time.sleep(3)
    def _try(self, pw, style):
        try: self.s = socket.create_connection((need(self.host, 'the projector\'s address ("projector")'), JVC_PORT), timeout=5)
        except ConnectionRefusedError: raise JvcError('the projector at %s is there but refuses the connection. Another app or controller may be connected to it, and it takes one at a time: close any other calibration software, and pause home automation or a control system that talks to it. Or network control is off in its menu.' % self.host)
        except OSError as e: self.s = None; raise JvcError('no answer from the projector at %s:%d (%s). Is it on its network, with network control on?' % (self.host, JVC_PORT, e))
        try:
            hello = self._exact(5)
            if hello == b'PJ_NG': raise JvcError('the projector is busy. Another app or controller may be connected to it, and it takes one at a time: close any other calibration software, and pause home automation or a control system that talks to it.')
            if hello != b'PJ_OK': raise JvcError('unexpected greeting from the projector: %r' % hello)
            if style == 'hash': self.s.sendall(b'PJREQ_' + hashlib.sha256((pw + 'JVCKWPJ').encode()).hexdigest().upper().encode())   # 2024 models
            elif style == 'plain': self.s.sendall(b'PJREQ_' + pw.encode()[:16].ljust(16, b'\0'))                                  # 2021 models
            else: self.s.sendall(b'PJREQ')
            ans = self._exact(5)
        except OSError as e: self.close(); raise JvcError('the projector dropped the connection while logging in (%s)' % e)
        except JvcError: self.close(); raise
        if ans == b'PJACK': return True
        self.close()
        if ans == b'PJNAK': return False
        raise JvcError('unexpected login answer from the projector: %r' % ans)
    def _connect(self, ask=False):
        """log in with the saved password; if there is none or it is refused, ask for it (in a terminal) and save it"""
        style = CFG['password_style'] if CFG['password_style'] in ('hash', 'plain') else 'hash'
        from_env = os.environ.get('SWEEP_PASSWORD')
        pw = from_env or (None if ask else saved_password())
        if not ask and self._try(pw, style if pw else None): self.last = time.time(); return
        if from_env: raise JvcError('the projector refused the password in SWEEP_PASSWORD.')
        if not interactive():
            raise JvcError('NEEDS PASSWORD: the projector needs its network password%s. Enter it in the app (or run: python "%s" password)'
                           % (' and the saved one was refused' if pw else '', os.path.abspath(__file__)))
        print('The projector at %s needs its network password%s.' % (JVC_HOST, ' (the saved one was refused)' if pw else ''))
        for _ in range(3):
            pw = getpass.getpass('Projector network password (not shown as you type): ')
            if not pw: break
            if self._try(pw, style):
                self.last = time.time()
                if save_password(pw): print('Saved in %s. You will not be asked again for this projector.' % keystore_name())
                else: print('NOTE: no password store on this computer, so it was not saved; you will be asked each time.')
                return
            print('The projector refused that password.')
        raise JvcError('no password the projector accepted.')
    def _exact(self, n, timeout=5):
        self.s.settimeout(timeout); b = b''
        while len(b) < n:
            try: d = self.s.recv(n - len(b))
            except socket.timeout: break
            if not d: break
            b += d
        return b
    def _line(self, timeout):
        self.s.settimeout(timeout); b = b''
        while not b.endswith(b'\n'):
            try: d = self.s.recv(1)
            except socket.timeout: return None
            except OSError as e: self.close(); raise JvcError('the connection to the projector was lost (%s)' % e)
            if not d: self.close(); raise JvcError('the projector closed the connection')
            b += d
        return b
    def _send(self, raw, want_value, timeout):
        if self.s is None: self._connect()        # the last command lost the connection
        elif time.time() - self.last > 40:          # the projector drops a connection after 60 s without a command
            try:
                self.s.sendall(b'!\x89\x01\x00\x00\n'); self._line(3)
            except (OSError, JvcError): self.close(); self._connect()
        if self.late: self.late = False; time.sleep(.6)
        self._drain()                             # a late ACK from an earlier set must not be taken for this one
        try: self.s.sendall(raw)
        except OSError: self.close(); self._connect(); self.s.sendall(raw)
        ack = self._line(timeout); self.last = time.time()
        if not want_value: return ack is not None
        if ack is None: return None
        end = time.time() + 3
        while time.time() < end:
            val = self._line(max(.1, end - time.time()))
            if val is None: return None
            if val.startswith(b'@\x89\x01'): return val[5:-1].decode('latin1')
        return None
    def _drain(self):
        self.s.settimeout(0)
        try:
            while self.s.recv(256): pass
        except (BlockingIOError, socket.timeout, OSError): pass
    def get(self, cmd):
        if SIM: return self._sim_get(cmd)
        v = self._send(b'?\x89\x01' + cmd.encode() + b'\n', True, 3)
        if v is None: self.late = True; raise JvcError('the projector did not answer the read %s' % cmd)
        return v
    def set(self, cmd, value, check=True, timeout=8):
        """set, then read back: the projector ignores what it will not take, without saying so"""
        if SIM: self._sim_set(cmd, value); took = True
        else: took = self._send(b'!\x89\x01' + cmd.encode() + value.encode() + b'\n', False, timeout)
        if check:
            miss = 0
            for i in range(20 if took else 3):    # it can take a moment before the new value reads back, longer when a filter moves
                v = self.read(cmd)
                if v is not None and v.upper() == value.upper(): return True
                if v is None:                     # busy with the change: a few missed answers are fine, a lost connection is not
                    miss += 1
                    if (self.s is None and not SIM) or miss > 3: raise JvcError('the projector stopped answering after %s was set' % cmd)
                nap(.5)
            return False
        return True
    # typed helpers
    def aperture(self): return _num(self.get('PMLA'))
    def set_aperture(self, ap):
        if not self.set('PMLA', _hex4(ap)): raise JvcError('the projector did not take aperture %d (it reads %d)' % (ap, self.aperture()))
    def temp(self): return self.get('PMCL').upper()
    def set_temp(self, code):
        if not self.set('PMCL', code): raise JvcError('the projector did not take color temperature %s (it reads %s)' % (TEMP_NAMES.get(code, code), TEMP_NAMES.get(self.temp(), self.temp())))
    def gains(self): return [_num(self.get(c)) for c in ('PMGR', 'PMGG', 'PMGB')]
    def still(self):
        """nobody changed the color temperature or picture mode on the projector meanwhile: what follows would go to the wrong one"""
        if self.guard and (self.temp() != self.guard[0] or (self.guard[1] and self.get('PMPM') != self.guard[1])):
            raise JvcError('the picture mode or Color Temp was changed on the projector while this was running. It stopped, so nothing else gets changed. Leave the remote alone during a run.')
    def set_gains(self, g):
        self.still()
        for c, v in zip(('PMGR', 'PMGG', 'PMGB'), g):
            if self._gain_now(c) == v: continue
            if not self.set(c, _hex4(v)):
                raise JvcError('the projector did not take gain %s %d in %s (it reads %s)' % (c[-1], v, TEMP_NAMES.get(self.temp(), '?'), self._gain_now(c)))
    def correction(self):
        """what a custom color temperature is based on; None if the projector will not say"""
        try: return self.get('PMCC').upper()
        except JvcError: return None
    def set_correction(self, code):
        self.still()
        if not self.set('PMCC', code): raise JvcError('the projector did not take %s as the Correction of %s' % (TEMP_NAMES.get(code, code), TEMP_NAMES.get(self.temp(), '?')))
    def offsets(self):
        """of the custom mode in use; None if the projector will not say"""
        try: return [_num(self.get(c)) for c in OFFSETS]
        except JvcError: return None
    def set_offsets(self, o):
        self.still()
        for c, v in zip(OFFSETS, o):
            if _num(self.get(c)) != v and not self.set(c, _hex4(v)): raise JvcError('the projector did not take offset %s %d in %s' % (c[-1], v, TEMP_NAMES.get(self.temp(), '?')))
    def read(self, cmd):
        try: return self.get(cmd)
        except JvcError: return None
    def put(self, cmd, v, what):
        if v is not None and self.read(cmd) != v and not self.set(cmd, v): raise JvcError('the projector did not take %s' % what)
    def put_mode(self, code):
        if self.read('PMPM') == code: return
        if not self.set('PMPM', code, timeout=12): raise JvcError('the projector did not take picture mode %s' % ('Natural' if code == NATURAL else code))
        nap(4)                                    # it loads that mode's own settings
    def set_dynamic(self, v):
        if not self.set('PMDC', v): raise JvcError('the projector did not turn Dynamic Control %s' % ('off' if v == '0' else 'back on'))
    def _gain_now(self, c): return _num(self.get(c))
    def close(self):
        if self.s:
            try: self.s.close()
            except OSError: pass
            self.s = None
    # simulated projector
    def _sim_get(self, cmd):
        t = _sim['temp']
        if cmd in ('PMGR', 'PMGG', 'PMGB'):
            if t not in _sim['gains']: raise JvcError('the projector did not answer the read %s' % cmd)
            return _hex4(_sim['gains'][t][('PMGR', 'PMGG', 'PMGB').index(cmd)])
        if cmd in OFFSETS:
            if t not in _sim['offs']: raise JvcError('the projector did not answer the read %s' % cmd)
            return _hex4(_sim['offs'][t][OFFSETS.index(cmd)])
        if cmd == 'PMCC':
            if t not in _sim['corr'] or os.environ.get('SWEEP_SIM_NO_CORR') == '1': raise JvcError('the projector did not answer the read PMCC')
            return _sim['corr'][t]
        return {'PW': '1', 'SC': os.environ.get('SWEEP_SIM_SC', '1'), 'PMPM': _sim['pm'], 'PMPR': _sim['prof'], 'PMGT': '08', 'ISIL': _sim['level'], 'IFCM': '9' if _sim['pgen']['COLORIMETRY'] == '9' else '2', 'IFXV': '0', 'PMDC': _sim['dc'], 'IP': _sim['ip'], 'PMCV': _hex4(_sim['laser']), 'MD': 'ILAFPJ -- ' + os.environ.get('SWEEP_SIM_MODEL', 'D8A2'),
                'PMLA': _hex4(_sim['ap']), 'PMCL': t}[cmd]
    def _sim_set(self, cmd, value):
        t = _sim['temp']
        if cmd == 'PMLA':
            if os.environ.get('SWEEP_SIM_STUCK') == str(_num(value)): return      # an aperture it will not take
            _sim['ap'] = _num(value)
        elif cmd == 'PMCL': _sim['temp'] = value
        elif cmd == 'PMDC': _sim['dc'] = value
        elif cmd == 'PMPR':
            if os.environ.get('SWEEP_SIM_NO_2020') not in ('1', _sim['pm']) or value != WIDE: _sim['prof'] = value
        elif cmd == 'PMCV': _sim['laser'] = _num(value)
        elif cmd == 'ISIL': _sim['level'] = value
        elif cmd == 'PMPM' and value != _sim['pm']:
            own = ('ap', 'temp', 'gains', 'corr', 'dc', 'prof', 'offs', 'laser')
            here = json.loads(json.dumps({k: _sim[k] for k in own})); _sim['others'][_sim['pm']] = here; _sim.update(_sim['others'].pop(value, json.loads(json.dumps(here)))); _sim['pm'] = value
        elif cmd in OFFSETS and t in _sim['offs']: _sim['offs'][t][OFFSETS.index(cmd)] = _num(value)
        elif cmd == 'PMCC' and t in _sim['corr']: _sim['corr'][t] = value
        elif cmd in ('PMGR', 'PMGG', 'PMGB') and t in _sim['gains']: _sim['gains'][t][('PMGR', 'PMGG', 'PMGB').index(cmd)] = _num(value)
        sim_save()

def interactive():
    """a person at a terminal who can type the password (NUL and pipes don't count)"""
    if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()): return False
    if os.name == 'nt':
        try:
            import ctypes, msvcrt
            return bool(ctypes.windll.kernel32.GetConsoleMode(msvcrt.get_osfhandle(sys.stdin.fileno()), ctypes.byref(ctypes.c_ulong())))
        except Exception: return False
    return True

KEY_SERVICE = 'jvc-nz-aperture-sweeper'
def _keyring():
    try:
        import keyring
        from keyring.backends import fail
        return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring
    except Exception: return None
def keystore_name():
    return {'win32': 'Windows Credential Manager', 'darwin': 'the macOS Keychain'}.get(sys.platform, 'your system\'s password store')
def saved_password(host=None):
    k = _keyring()
    try: return k.get_password(KEY_SERVICE, host or JVC_HOST) if k else None
    except Exception: return None
def save_password(pw, host=None):
    k = _keyring()
    if not k: return False
    try: k.set_password(KEY_SERVICE, host or JVC_HOST, pw); return True
    except Exception: return False
def forget_password():
    k = _keyring()
    try: k.delete_password(KEY_SERVICE, JVC_HOST); return True
    except Exception: return False

# ---------------------------------------------------------------- finding things, for the setup window
def _style(): return CFG['password_style'] if CFG['password_style'] in ('hash', 'plain') else 'hash'
def _jvc_at(host):
    j = Jvc.__new__(Jvc); j.s = None; j.last = 0; j.host = host; return j
def model_name(code): return CFG['model_name'] or MODELS.get(code) or ('model code %s' % code if code else 'unknown model')

def probe_projector(host):
    """(state, text): 'ok' and the model, 'password', 'busy' or 'none'. Reads only"""
    if SIM: return 'ok', 'DLA-NZ500'
    end = time.time() + 9
    while True:
        j = _jvc_at(host); pw = saved_password(host)
        try:
            if not j._try(pw, _style() if pw else None): return 'password', 'The saved password was refused.' if pw else 'It needs its network password.'
            code = j.get('MD').split()[-1]
            return 'ok', model_name(code)
        except (JvcError, OSError, IndexError) as e:
            m = str(e); wait = 'busy' in m or 'refuses' in m      # it can need a moment after the last connection
            if wait and time.time() < end: j.close(); time.sleep(2); continue
            if 'refuses' in m: return 'busy', 'It is there, but refuses the connection. Another app or controller may be connected to it, and it takes one at a time: close any other calibration software, and pause home automation or a control system that talks to it. Or network control is off in its menu.'
            if 'busy' in m: return 'busy', 'It is busy. Another app or controller may be connected to it, and it takes one at a time: close any other calibration software, and pause home automation or a control system that talks to it.'
            return 'none', 'Not answering. Is it plugged in, with network control on in its menu?'
        finally: j.close()

def probe_pgen(host):
    if SIM: return True
    try: return bool(pgen_ask(host, 'CMD:GET_PGENERATOR_VERSION', 3))
    except PgenError: return False

def _local_nets():
    ips = set()
    try: ips |= set(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError: pass
    return sorted({ip.rsplit('.', 1)[0] for ip in ips if re.match(r'(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.', ip)})[:4]
def find_on_network(what, hosts=None):
    """addresses on this computer's own home network where a JVC projector (or a PGenerator) answers"""
    from concurrent.futures import ThreadPoolExecutor
    port = JVC_PORT if what == 'projector' else 85
    def look(h):
        try:
            with socket.create_connection((h, port), timeout=1.0) as c:
                if what == 'projector': c.settimeout(2); return h if c.recv(5).startswith(b'PJ_') else None
            return h if probe_pgen(h) else None
        except OSError: return None
    hosts = hosts or ['%s.%d' % (n, i) for n in _local_nets() for i in range(1, 255)]
    with ThreadPoolExecutor(64) as ex: return [h for h in ex.map(look, hosts) if h]

def argyll_info(spotread):
    """(version, meters) as spotread lists them; takes no reading. meters: dicts with index and name"""
    if SIM: return '3.5.0', [dict(index=1, name='simulated meter')]
    if not spotread or not os.path.exists(spotread): return None, []
    try: o = subprocess.run([spotread, '-?'], capture_output=True, timeout=20, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired): return None, []
    return parse_argyll((o.stdout + o.stderr).decode('latin1'))
def parse_argyll(text):
    v = re.search(r'Version\s+([\d.]+)', text); meters = []; seen = {}
    for i, name in re.findall(r"^\s+(\d+) = '[^'(]*\((.+)\)'\s*$", text, re.M):     # a plain COM port has no name: not a meter
        seen[name] = seen.get(name, 0) + 1
        meters.append(dict(index=int(i), name=name if seen[name] == 1 else '%s #%d' % (name, seen[name])))
    return (v.group(1) if v else None), meters

def list_ccss(spotread='', model=''):
    """correction files on this computer, the ones for this model first: dicts with path, name, about, match"""
    e = lambda k: os.environ.get(k) or os.path.join(HERE, '-'); out = {}
    dirs = [os.path.join(HERE, 'corrections'), os.path.join(e('LOCALAPPDATA'), 'JvcAutoCalBettererPatch', 'Corrections'), os.path.join(e('APPDATA'), 'ArgyllCMS'),
            os.path.join(e('ProgramData'), 'ArgyllCMS'), os.path.join(e('APPDATA'), 'DisplayCAL'), os.path.join(os.path.expanduser('~'), 'Downloads')]
    if spotread: b = os.path.dirname(spotread); dirs += [os.path.join(b, '..', 'ref'), os.path.join(b, 'ref')]
    if CCSS: dirs.append(os.path.dirname(CCSS))
    num = re.search(r'(N[ZPX]\d+|RS\d+)', model or '')
    for d in dirs:
        for f in glob.glob(os.path.join(d, '*.ccss')) + glob.glob(os.path.join(d, '*', '*.ccss')):
            try:
                with open(f, encoding='utf8', errors='replace') as h: head = h.read(3000)
            except OSError: continue
            if not head.startswith('CCSS'): continue
            g = lambda k: (re.search(r'^%s "(.*)"' % k, head, re.M) or [None, ''])[1]
            about = g('DISPLAY') or g('DESCRIPTOR') or g('TECHNOLOGY'); name = os.path.splitext(os.path.basename(f))[0]
            text = name + ' ' + about
            out.setdefault((name, os.path.getsize(f)), dict(path=os.path.normpath(f), name=name, about=about, technology=g('TECHNOLOGY'),
                match=bool(num and re.search(num.group(1) + r'(?!\d)', text)), filter=ccss_filter(name), projector=bool(re.search(r'JVC|DLA|projector', text + g('TECHNOLOGY'), re.I))))
    return sorted(out.values(), key=lambda c: (not c['match'], not c['projector'], c['filter'] not in (None, FILTER), c['name'].lower()))

def projector_state(j):
    st = dict(power=j.get('PW'))
    if st['power'] != '1': raise JvcError('the projector is not on (power state %s)' % st['power'])
    try: st['model_code'] = j.get('MD').split()[-1]
    except (JvcError, IndexError): st['model_code'] = None
    st['model'] = model_name(st['model_code'])
    for k, c in (('signal', 'SC'), ('picture_mode', 'PMPM'), ('color_profile', 'PMPR'), ('gamma', 'PMGT'), ('dynamic_control', 'PMDC'), ('laser_current', 'PMCV')):
        try: st[k] = j.get(c)
        except JvcError: st[k] = None
    st['laser_current'] = _num(st['laser_current']) if st['laser_current'] else None
    st['aperture'] = j.aperture(); st['temp'] = j.temp()
    st['gains'] = j.gains() if st['temp'] in GAIN_TEMPS else None
    return st

# ---------------------------------------------------------------- meter
class MeterError(RuntimeError): pass
class Cancelled(Exception): pass

# How much light the i1 Display Pro should get in the beam. X-Rite rates it to 5,000 lux; in practice it has stayed accurate
# to about 15,000. ArgyllCMS (3.5.0, i1d3.c) refuses a reading only once a sensor passes 250 kHz, about 36,000 lux on this
# light. The matrix is the one it uses for the diffuser, read from one meter; it guards light of other colors.
I1D3_HZ_TO_XYZ = np.array([[.191664, -.115401, .091375], [.072277, .091610, .003967], [-.001643, .003309, .439573]])
I1D3_MAX_HZ = 250000
ACCURATE_LUX = 15000
AIM_MINUTES = 15                                # no bright still picture for longer than this
AIM_LOW, AIM_BEST = 2 / 3, .87                  # of that: from 10,000 lux on open white the darkest blacks still read well
def lux_limit(name, xyz):
    """the most lux this meter reads accurately, for light of this color; None for a meter this is not known for"""
    if 'i1 DisplayPro' not in name and not SIM: return None
    return min(ACCURATE_LUX, float(.9 * xyz[1] * I1D3_MAX_HZ / max(np.linalg.solve(I1D3_HZ_TO_XYZ, xyz).max(), 1e-9)))
def aim(S, m, j, ctx):
    """live lux (nits on the screen) while the meter is moved, until `go` (or Enter) comes in; `cancel` or the end of input stops"""
    words = queue.Queue()
    def listen():
        for l in sys.stdin or (): words.put(l.strip().lower() or 'go')
        words.put('cancel')
    show('W'); threading.Thread(target=listen, daemon=True).start(); ok = False; ping = time.time(); end = time.time() + AIM_MINUTES * 60
    while True:
        if Out.gone: raise Cancelled()
        if time.time() > end: raise MeterError('placing the meter was left open for %d minutes, so the white window was taken down and the settings were put back. Press Measure to start again.' % AIM_MINUTES)
        try: w = words.get_nowait()
        except queue.Empty: w = None
        if w == 'cancel': raise Cancelled()
        if w == 'go' and ok: nap(2); return
        if time.time() - ping > 25: j.read('PW'); ping = time.time()      # the projector drops a quiet connection after a minute
        state, xyz = m.glance(); ok = state == 'ok'
        if ok:
            beam = m.pos == 'beam'; lim = lux_limit(m.name, xyz) if beam else None
            log_reading(S, dict(ctx, t=now(), step='aim', pattern='W', xyz=xyz, unit='lux' if beam else 'cd/m2', meter=m.name))
            prog('aim', round(xyz[1]) if beam else round(xyz[1], 1), round(lim) if lim else 0, state)
        else: prog('aim', 0, 0, state)
def check_linear(B):
    """red, green and blue should add up to white in the beam as they do on the screen; near its limit a meter falls short"""
    add = lambda b: sum(b[c][1] for c in 'RGB') / b['W'][1]
    return add(B['beam']) / add(B['screen']) - 1

class Meter:
    """one spotread session for many readings"""
    def __init__(self, pos):
        self.pos = pos; self.name = 'simulated meter'; self.said = None
        if SIM: return
        if not NO_CCSS: need(CCSS, 'the correction file for your projector ("ccss"; "none" for no correction)')
        if not SPOTREAD or not os.path.exists(SPOTREAD): raise MeterError('ArgyllCMS was not found. Get it at %s, or choose its spotread in Settings.' % ARGYLL_URL)
        if not NO_CCSS and not os.path.exists(CCSS): raise MeterError('the correction file was not found: %s' % CCSS)
        found = argyll_info(SPOTREAD)[1]
        if not found: raise MeterError('no meter was found. Is it plugged in?')
        pick = next((m for m in found if m['name'] == CFG['meter']), None) if CFG['meter'] else found[0]
        if not pick: raise MeterError('the meter chosen in Settings (%s) is not connected. Connected: %s.' % (CFG['meter'], ', '.join(m['name'] for m in found)))
        self.name = pick['name']
        env = dict(os.environ, ARGYLL_NOT_INTERACTIVE='1')
        args = [SPOTREAD, *POS_FLAGS[pos], '-c', str(pick['index']), '-x'] + ([] if NO_CCSS else ['-X', CCSS])
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        self.q = queue.Queue(); threading.Thread(target=self._pump, daemon=True).start()
        try: self._wait(r'any other key to take a reading', 40)
        except BaseException: self.p.kill(); self.p.wait(); raise      # do not leave it running with the meter
    def _pump(self):
        while True:
            b = self.p.stdout.read(1)
            if not b: break
            self.q.put(b.decode('latin1'))
    def _wait(self, pat, timeout):
        end = time.time() + timeout; buf = ''
        while time.time() < end:
            try: buf += self.q.get(timeout=.2)
            except queue.Empty:
                if self.p.poll() is not None: break
                continue
            if re.search(pat, buf, re.I | re.S): return buf
            if re.search(r'saturat|too bright', buf, re.I):
                raise MeterError('there is too much light for the meter. Move it a little further from the lens.')
            if re.search(r'failed|error|no instrument|not found', buf, re.I) and re.search(r'\n', buf[-200:]):
                time.sleep(.5)
                while not self.q.empty(): buf += self.q.get()
                if re.search('too bright', buf, re.I): raise MeterError('there is too much light for the meter. Move it a little further from the lens.')
                raise MeterError('spotread: ' + buf.strip()[-400:] + '\n(Close any other calibration software that is open: it may hold the meter.)')
        raise MeterError('spotread did not answer: ' + buf.strip()[-400:])
    def read(self):
        if SIM: return sim_read(self.pos)
        self.p.stdin.write(b'\n'); self.p.stdin.flush()
        o = self._wait(r'XYZ:\s*[-\d.]+\s+[-\d.]+\s+[-\d.]+[^\n]*\n', 90)
        m = re.search(r'XYZ:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)', o)
        o += self._wait(r'any other key to take a reading', 30)
        self.said = ' | '.join(l.strip() for l in o.splitlines() if re.search(r'XYZ|Ambient|CCT|temperature', l))
        return [float(x) for x in m.groups()]
    def glance(self):
        """a reading that may fail without ending anything: ('ok', XYZ), ('bright', None) or ('diffuser', None)"""
        if SIM:
            seq = os.environ.get('SWEEP_SIM_LUX', '').split(','); i = self.seen = getattr(self, 'seen', -1) + 1; time.sleep(.05)
            v = seq[min(i, len(seq) - 1)] if seq[0] else ''
            if v in ('bright', 'diffuser'): return v, None
            x = sim_read(self.pos); return 'ok', [c * float(v) / x[1] for c in x] if v else x
        self.p.stdin.write(b'\n'); self.p.stdin.flush(); buf = ''; end = time.time() + 40; again = r'any other key to take a reading'
        while time.time() < end:
            try: buf += self.q.get(timeout=.2)
            except queue.Empty:
                if self.p.poll() is not None: break
                continue
            m = re.search(r'XYZ:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)', buf)
            if m and re.search(again, buf[m.end():], re.I): return 'ok', [float(x) for x in m.groups()]
            w = re.search(r'wrong position', buf, re.I)
            if w and re.search(again, buf[w.end():], re.I): return 'diffuser', None
            if re.search(r'to retry:', buf):
                if not re.search('too bright', buf, re.I): raise MeterError('spotread: ' + buf.strip()[-400:])
                self.p.stdin.write(b'\n'); self.p.stdin.flush(); self._again(again); return 'bright', None
        raise MeterError('the meter stopped answering: ' + buf.strip()[-300:])
    def _again(self, pat):
        """back at the prompt after a failed reading"""
        buf = ''; end = time.time() + 20
        while time.time() < end and not re.search(pat, buf, re.I):
            try: buf += self.q.get(timeout=.2)
            except queue.Empty: pass
    def close(self):
        if SIM: return
        try: self.p.stdin.write(b'q\n'); self.p.stdin.flush(); self.p.wait(5)
        except Exception: self.p.kill()

# ---------------------------------------------------------------- session file
def now(): return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
def cur_name():
    f = os.path.join(SESS_DIR, 'current.txt')
    if not os.path.exists(f): sys.exit('No session yet. Start one with: sweeper.py new NAME')
    return open(f).read().strip()
def sess_path(name): return os.path.join(SESS_DIR, name, 'session.json')
def load(name=None):
    name = name or cur_name()
    with open(sess_path(name), encoding='utf8') as f: return json.load(f)
def swap(tmp, p):
    for i in range(50):                       # Windows refuses while the app is reading the file: try again
        try: os.replace(tmp, p); return
        except PermissionError:
            if i == 49: raise
            time.sleep(.1)
def save(S):
    p = sess_path(S['name']); tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf8') as f: json.dump(S, f, indent=1)
    swap(tmp, p)
def gstr(g): return ','.join(map(str, g)) if g is not None else 'none'

# Every reading goes to measurements.jsonl in the session's folder the moment it is taken, so Stop or a crash loses
# none. measurements.csv is the same for a spreadsheet, written when a step ends.
RUN = {}        # what stays the same during a run: the projector's settings, the correction in use, ...
def _log_file(S): return os.path.join(SESS_DIR, S['name'], 'measurements.jsonl')
def begin_run(S, step, st, **more):
    S['window'] = window_text(); RUN.clear(); RUN.update(run='%s %s' % (now(), step), model=S.get('model'), ccss=S.get('ccss'), window=S.get('window'), sim=SIM, **more,
                            **{k: st.get(k) for k in ('picture_mode', 'color_profile', 'gamma', 'dynamic_control', 'laser_current')})
def log_reading(S, r):
    p = _log_file(S); new = not os.path.exists(p)
    with open(p, 'a', encoding='utf8') as f:
        if new:
            for old in S['readings']: f.write(json.dumps(dict(old, unit='lux' if old.get('pos') == 'beam' else 'cd/m2')) + '\n')      # from before there was a log
        f.write(json.dumps(dict(r, **RUN)) + '\n'); f.flush(); os.fsync(f.fileno())
def log_csv(S):
    p = _log_file(S)
    if not os.path.exists(p): return
    import csv
    with open(p, encoding='utf8') as f: rows = [json.loads(l) for l in f if l.strip()]
    flat = []
    for r in rows:
        r = dict(r); X, C, g = r.pop('xyz', None) or [None] * 3, r.pop('xyz_screen', None) or [None] * 3, r.pop('gains', None) or [None] * 3
        ok = X[0] is not None and sum(X) > 0; x, y = xy(X) if ok else (None, None); t = r.pop('target', None) or [None, None]
        flat.append(dict(time=r.pop('t', None), step=r.pop('step', None), position=r.pop('pos', None), aperture=r.pop('ap', None), pattern=r.pop('pattern', None), unit=r.pop('unit', None),
                         X=X[0], Y=X[1], Z=X[2], x=x and round(x, 5), y=y and round(y, 5), screen_X=C[0], screen_Y=C[1], screen_Z=C[2],
                         gain_red=g[0], gain_green=g[1], gain_blue=g[2], target_x=t[0], target_y=t[1], **r))
    cols = list(dict.fromkeys(k for r in flat for k in r))
    try:
        with open(p[:-5] + 'csv', 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(flat)
    except OSError as e: print('NOTE: measurements.csv was not updated (%s). Is it open in Excel? Nothing is lost: it is all in measurements.jsonl.' % e)

def measure(S, m, ctx, names, M=None, settle=2.5, stage=None, detail=''):
    """read the patterns in order; raw XYZ goes in the session, corrected values come back"""
    out = {}
    for i, n in enumerate(names):
        if stage == 'read': prog('read', i + 1, len(names), 'reading %s' % PATTERN_WORDS[n])
        elif stage: prog(stage, *stage_count(), '%s · reading %s' % (detail, PATTERN_WORDS[n]))
        if Out.gone: raise Cancelled()            # the app is gone: stop and put everything back
        show(n); nap(settle + (1.0 if n == 'K' else 0))
        r = dict(t=now(), pattern=n, **ctx)
        try: raw = m.read()
        except MeterError as e: log_reading(S, dict(r, xyz=None, error=str(e))); raise
        log_reading(S, dict(r, xyz=raw, unit='lux' if ctx['pos'] == 'beam' else 'cd/m2', xyz_screen=[round(float(v), 6) for v in M @ np.array(raw)] if M is not None else None,
                            meter=m.name, meter_said=m.said))
        S['readings'].append(dict(r, xyz=raw))
        out.setdefault(n, []).append(M @ np.array(raw) if M is not None else np.array(raw))
    show('K')
    return out

_count = [0, 0]
def stage_count(): return _count

# Written before the first change of a run and removed once everything reads back as it was. If a run is
# cut off (Stop, a crash, a lost connection), the file stays, and `restore` still knows how the projector
# was found. Each picture mode has settings of its own, so the note says which one everything belongs to.
RUN_KEYS = ('mode', 'input', 'aperture', 'temp', 'profile', 'gamma', 'level', 'modes', 'own_mode', 'own_profile', 'switched', 'dynamic_there')
def _found_file(): return os.path.join(SESS_DIR, 'projector-as-found.json')
def _found_all():
    """every note. One that is there but cannot be read is an error, never the same as none: the next run would
    take the test settings for the owner's"""
    for i in range(20):
        try:
            with open(_found_file(), encoding='utf8') as f: a = json.load(f)
            if not isinstance(a, dict) or not all(isinstance(v, dict) for v in a.values()): raise ValueError('it is not a note')
            return a
        except FileNotFoundError: return {}
        except OSError as e: err = e; time.sleep(.1)          # another program has it open for a moment
        except ValueError as e: err = e; break
    raise JvcError('NOTE UNREADABLE: the note of how the projector was found cannot be read (%s: %s). Nothing was changed.' % (_found_file(), err))
def found_pending(): return _found_all().get(JVC_HOST)
def _found_save(f):
    a = _found_all(); a.pop(JVC_HOST, None)
    if f: a[JVC_HOST] = f
    _found_write(a)
def _found_write(a):
    os.makedirs(SESS_DIR, exist_ok=True); tmp = _found_file() + '.tmp'
    with open(tmp, 'w', encoding='utf8') as o: json.dump(a, o, indent=1); o.flush(); os.fsync(o.fileno())      # on the disk before anything changes
    swap(tmp, _found_file())
def found_moved():
    """(address, note) of a cut-off run at another address, unless that one is known to be another projector"""
    if found_pending(): return None
    return next(((h, f) for h, f in _found_all().items() if h != JVC_HOST and JVC_HOST not in f.get('not_at', [])), None)
def found_settle(host, same):
    """the note under host is for this projector (same), or for another one"""
    a = _found_all(); f = a.get(host)
    if not f: return False
    if same:
        if a.get(JVC_HOST): raise JvcError('there is a note for %s already. Restore that first.' % JVC_HOST)
        a[JVC_HOST] = a.pop(host)
    else: f.setdefault('not_at', []).append(JVC_HOST)
    _found_write(a); return True
def found_forget():
    """the owner keeps the settings as they are now; the note is kept under another name"""
    try: a = _found_all()
    except JvcError: a = None
    if os.path.exists(_found_file()): shutil.copy2(_found_file(), _found_file()[:-5] + dt.datetime.now().strftime('-set-aside-%Y%m%d-%H%M%S.json'))
    if a: a.pop(JVC_HOST, None)
    _found_write(a or {})
def no_moved():
    mv = found_moved()
    if mv: raise JvcError('a run on the projector at %s (%s) was cut off before its settings were restored. If this is the same projector at a new address, run `restore --from %s`; if not, `restore --not-from %s`.' % (mv[0], mv[1].get('t', '')[:16], mv[0], mv[0]))

def no_left_over():
    """before anything is touched: never on top of a run that is not put back, and never putting it back unasked"""
    no_moved()
    if 'aperture' in (found_pending() or {}): raise JvcError('an earlier run did not finish, and its settings are not back yet. Use "Restore settings" first (or `restore`; `restore --forget` to keep the settings as they are now).')

def sure(j, cmd):
    """read it until two answers in a row agree (replies do not say which question they answer); None if it will not say"""
    last = j.read(cmd); miss = last is None
    for _ in range(5):
        v = j.read(cmd)
        if v is None and miss: return None
        if v is not None and v == last: return v
        last, miss = v, v is None
    return None
def must(j, cmd, what):
    v = sure(j, cmd)
    if v is None: raise JvcError('it does not say its %s, so that could not be put back. Nothing was changed.' % what)
    return v
def steady_mode(j):
    """the picture mode, once the projector has settled on one: a new signal can make it choose another"""
    m = must(j, 'PMPM', 'picture mode')
    for _ in range(6):
        nap(1); n = must(j, 'PMPM', 'picture mode')
        if n == m: return m
        m = n
    raise JvcError('its picture mode keeps changing. Nothing was changed.')
def powered(j):
    p = j.read('PW')
    if p != '1': raise JvcError('it is not on (power state %s). Turn it on, wait for the picture, then try again.' % p)
def known(st):
    """only models whose commands are known get anything written to them"""
    if not st['model_code']: raise JvcError('it does not say which model it is, so nothing was changed.')
    if st['model_code'] not in MODELS and not CFG['model_name']:
        raise JvcError('this app does not know its model (code %s), so nothing was changed. If JVC lists the same network commands for it, you can put its name in config.json as "model_name", at your own risk.' % st['model_code'])

def note_found(j, st):
    """call before changing anything"""
    no_left_over(); f = found_pending() or {}
    _found_save(dict(f, t=now(), model_code=st['model_code'], mode=steady_mode(j), input=sure(j, 'IP'), aperture=_num(must(j, 'PMLA', 'aperture')), temp=must(j, 'PMCL', 'color temperature').upper(),
                     profile=must(j, 'PMPR', 'Color Profile'), gamma=sure(j, 'PMGT'), level=sure(j, 'ISIL'), modes={}))
def note_mode(j, code):
    """call in a custom mode before changing its Correction or gains"""
    f = found_pending()
    if code not in f['modes']:
        o = [sure(j, c) for c in OFFSETS]; c = sure(j, 'PMCC')
        f['modes'][code] = dict(correction=c and c.upper(), gains=[_num(must(j, c, 'gains')) for c in GAINS], offsets=None if None in o else [_num(v) for v in o]); _found_save(f)
    return f['modes'][code]

class _Tries:
    """do each part even if another fails, and say at the end what did not work"""
    def __init__(self, j): self.j, self.bad = j, []
    def __call__(self, fn, *a):
        try: fn(*a); return True
        except JvcError as e:
            if self.j.s is None and not SIM: raise                # the connection is gone: start over on a new one
            self.bad.append(str(e)); return False
    def done(self):
        if self.bad: raise JvcError('; '.join(dict.fromkeys(self.bad)))
def _put_found(j, f):
    """everything a run changes, in the picture mode it was found in"""
    if f.get('input') and j.read('IP') not in (None, f['input']): raise JvcError('it is on another input now. Switch it back to the PGenerator\'s picture, then restore.')
    now_in = j.read('PMPM'); first = NATURAL if f.get('own_mode') and f.get('switched') else f.get('own_mode') or f.get('mode')
    if first:
        try: j.put_mode(first)
        except JvcError as e:
            if j.s is None and not SIM: raise
            raise JvcError('%s. It only offers that for some pictures: switch it to the PGenerator\'s picture, then restore' % e)
    do = _Tries(j)
    if not f.get('own_mode') or f.get('switched'): _put_picture(j, f, do)
    if f.get('own_mode'):
        do(j.put_mode, f['own_mode'])
        if f.get('own_profile'): do(j.put, 'PMPR', f['own_profile'], 'its Color Profile back')
    elif now_in and first and now_in != first: do(j.put_mode, now_in)          # the owner has chosen another mode since: leave them in it
    do.done()
def _put_picture(j, f, do):
    for code, m in f['modes'].items():
        if not do(j.set_temp, code): continue                     # never write one mode's gains into another
        j.guard = (code, None)
        if m['correction']: do(j.set_correction, m['correction'])
        do(j.set_gains, m['gains'])
        if m.get('offsets'): do(j.set_offsets, m['offsets'])
        j.guard = None
    if f.get('dynamic_there'): do(j.set_dynamic, f['dynamic_there'])
    do(j.put, 'PMPR', f.get('profile'), 'its Color Profile back'); do(j.set_temp, f['temp']); do(j.set_aperture, f['aperture'])
    do(j.put, 'PMGT', f.get('gamma'), 'its Gamma back'); do(j.put, 'ISIL', f.get('level'), 'its Input Level back')
    def same():
        for c, v, n in (('PMPR', f.get('profile'), 'Color Profile'), ('PMCL', f['temp'], 'color temperature'), ('PMLA', _hex4(f['aperture']), 'aperture')):
            if v is not None and (j.read(c) or '').upper() != v.upper(): raise JvcError('the %s does not read back as it was found' % n)
    do(same)
def _put_kept(j, f):
    """Dynamic Control and LD Power, each in the picture mode it was changed in"""
    lit, dyn = f.get('laser') or {}, f.get('dynamic') or {}
    home = f.get('return_to') or j.read('PMPM')
    if not home: raise JvcError('it does not say its picture mode')
    if f.get('return_to') != home: f['return_to'] = home; _found_save(f)      # if this is cut off, the next try still knows where to end
    do = _Tries(j)
    for mode in dict.fromkeys((*lit, *dyn)):
        if not do(j.put_mode, mode): continue
        ok = do(j.put, 'PMCV', lit[mode], 'its LD Power back') if mode in lit else True
        if (do(j.set_dynamic, dyn[mode]) if mode in dyn else True) and ok:           # this mode is done: do not come back to it if another one fails
            f = {**f, **{k: {m: v for m, v in f[k].items() if m != mode} for k in ('laser', 'dynamic') if f.get(k)}}; _found_save({k: v for k, v in f.items() if v != {}})
    do(j.put_mode, home); do.done()

def restore(j=None, dynamic=True):
    """put everything back as found and check it; on a fresh connection if this one no longer works.
    dynamic=False, between the steps: Dynamic Control, LD Power and the PGenerator stay as they are, and stay noted"""
    f = found_pending()
    if not f: print('Nothing to put back: everything is as it was found.'); return
    def projector(j):
        f = found_pending()
        if 'aperture' not in f and not (dynamic and ('dynamic' in f or 'laser' in f)): return
        powered(j); code = (j.read('MD') or '').split()[-1:]
        if f.get('model_code') and code and code[0] != f['model_code']: raise JvcError('the projector at this address is another model than the one this note is for')
        if 'aperture' in f:
            _put_found(j, f); _found_save({k: v for k, v in f.items() if k not in RUN_KEYS})
            print('Settings put back and checked: aperture %d, color temperature %s%s; Color Profile %s' % (f['aperture'], TEMP_NAMES.get(f['temp'], f['temp']),
                  ''.join('; %s: %sgains %s' % (TEMP_NAMES.get(c, c), 'Correction %s, ' % TEMP_NAMES.get(m['correction'], m['correction']) if m['correction'] else '', gstr(m['gains'])) for c, m in f['modes'].items()),
                  PROFILES.get(f.get('own_profile') or f.get('profile'), f.get('own_profile') or f.get('profile'))))
            f = found_pending() or {}
        if dynamic and ('dynamic' in f or 'laser' in f):
            _put_kept(j, f); _found_save({k: v for k, v in f.items() if k not in ('dynamic', 'laser', 'return_to')})
            if f.get('dynamic'): print('Dynamic Control is back on (%s).' % ', '.join(DYNAMIC.get(v, v) for v in f['dynamic'].values()))
            if f.get('laser'): print('LD Power is back at %s.' % ', '.join('%.0f' % ((_num(v) - 109) / 1.1) for v in f['laser'].values()))
    def attempt(j):
        try:
            if j:
                try: projector(j); return None
                except (JvcError, OSError): j.guard = None; j.close()
            j2 = Jvc(patience=40)
            try: projector(j2)
            finally: j2.close()
        except (JvcError, OSError) as e: return e
    need = 'aperture' in f or (dynamic and ('dynamic' in f or 'laser' in f)); err = attempt(j) if need else None
    f = found_pending() or {}
    if err:                                       # the PGenerator keeps the test signal too: a picture mode may only be offered with the signal it was noted under
        if dynamic and 'pgen' in f: raise JvcError('%s. The PGenerator stays as it is until the projector is back' % str(err).rstrip('.'))
        raise err if isinstance(err, JvcError) else JvcError(str(err))
    if dynamic and 'pgen' in f:
        try: pgen_set(f['pgen'], f.get('pgen_host'))
        except PgenError:
            if f.get('pgen_host') in (None, PGEN_HOST): raise
            pgen_set(f['pgen'])                   # it may have a new address
        _found_save(None); print('PGenerator put back to its own signal settings.')
    f = found_pending() or {}
    if not any(k in f for k in ('aperture', 'dynamic', 'laser', 'pgen')): _found_save(None)
    elif 'dynamic' in f: print('Dynamic Control stays off until the settings are restored.')

def put_back(j, keep):
    """at the end of a run, however it ended"""
    if keep: return
    cause = sys.exc_info()[1]
    prog('restore')
    try: restore(j, dynamic=False)
    except (JvcError, OSError) as e:
        raise JvcError('the settings were NOT put back (%s). Use "Restore settings" (or `restore`) to try again.%s' % (e, ' What went wrong first: %s' % cause if cause else ''))

def blank():
    try: show('K', tries=1)      # do not keep the projector's restore waiting on a stuck generator
    except (PgenError, OSError): pass

def check_picture(st):
    """before anything is changed or read"""
    if st['dynamic_control'] not in ('0', None): raise JvcError('Dynamic Control is on. It dims the laser on black, so contrast would read far too high. Turn it off (`dynamic-off` does that, and `restore` turns it back on), then start again.')
    if st['signal'] == '0': raise JvcError('the projector has no signal. Make sure the PGenerator\'s picture is showing on it, then start again.')

def to_natural(j, st):
    """for a picture mode that does not take the Color Profile. Every mode has settings of its own, so what is found in Natural is
    noted once there, and goes back before the projector's own mode does"""
    f = found_pending(); f['own_mode'], f['own_profile'] = f['mode'], f['profile']; _found_save(f)
    j.put_mode(NATURAL); dc = sure(j, 'PMDC')
    f.update(aperture=_num(must(j, 'PMLA', 'aperture')), temp=must(j, 'PMCL', 'color temperature').upper(), profile=must(j, 'PMPR', 'Color Profile'), gamma=sure(j, 'PMGT'), level=sure(j, 'ISIL'), switched=True)
    if dc not in (None, '0'): f['dynamic_there'] = dc
    _found_save(f)
    print('Picture mode Natural for this: the one it was in does not take that Color Profile. It goes back afterwards.')
    if 'dynamic_there' in f: j.set_dynamic('0')
    return dict(st, picture_mode=NATURAL, gamma=f['gamma'], dynamic_control='0' if dc is not None else None)

def prepare(j, S, st, temp, step, ready, **more):
    """the same for both baselines and the sweep: BT.2020, 0-255, the custom mode based on High Bright, gains and offsets 0"""
    known(st); note_found(j, st); st = dict(st, picture_mode=found_pending()['mode'])
    prog('gaintest', detail='BT.2020, %s based on High Bright, gains and offsets 0' % TEMP_NAMES[temp])
    take = lambda c: j.read('PMPR') == c or j.set('PMPR', c)
    before = j.read('PMPR'); filt = filter_for(st['model_code']); want = FILTER_IN[0] if filt == 'in' else WIDE
    if filt and not NO_CCSS and ccss_filter(ccss_name()) not in (None, filt):
        raise MeterError('the correction file %s was made with the color filter %s the light, and this is set to measure with it %s. Choose the other file in Settings.' % (ccss_name(), *(('in', 'out') if filt == 'out' else ('out of', 'in'))))
    if not take(want):
        if st['picture_mode'] != NATURAL: st = to_natural(j, st)
        if not take(want):                        # never whatever it happens to be in: that could have the filter the wrong way
            if filt == 'in': raise JvcError('it does not take Color Profile BT.2020 (Wide), the one that puts the color filter in the light. Choose picture mode Natural in its menu, then start again.')
            if not take('03'): raise JvcError('it takes neither Color Profile BT.2020 (Normal) nor BT.709, so its light cannot be measured without a filter. Choose picture mode Natural in its menu, then start again.')
            print('  NOTE: the projector does not take Color Profile BT.2020 (Normal), so it is measured in BT.709.')
    if filt and (st['picture_mode'] != found_pending()['mode'] or before == '26' or (before in FILTER_IN) != (filt == 'in')):
        print('Color filter %s the light for this. It goes back with the Color Profile afterwards.' % ('into' if filt == 'in' else 'out of')); nap(8)       # it is a moving part
    S['laser_current'] = laser_100(j, st['picture_mode']); st = dict(st, laser_current=S['laser_current'])
    lev = found_pending()['level']                # never changed if it could not be noted
    if lev is None: print('  NOTE: the projector does not say its Input Level. Check in its menu that it is Auto or Enhanced (0-255).')
    elif lev != '1' and not j.set('ISIL', '1') and j.read('ISIL') != '3':
        raise JvcError('its Input Level is %s and it will not change. Set it to Enhanced (0-255) in the menu: the patterns are 0 to 255.' % LEVELS.get(lev, lev))
    j.set_temp(temp); was = note_mode(j, temp)      # the only mode whose gains, offsets or Correction are touched
    j.guard = (temp, st['picture_mode'])
    if was['correction']: j.set_correction(HIGH_BRIGHT)
    elif not ready:
        raise JvcError('SET CORRECTION: the projector does not say what %s is based on, so the tool will not change it: it could not put it back. '
                       'Set the Correction of %s to High Bright in the projector\'s menu, then run this again with --correction-ready.' % (TEMP_NAMES[temp], TEMP_NAMES[temp]))
    j.set_gains([-1, -1, -1]); j.set_gains([0, 0, 0])   # shows gains can be changed, and leaves plain High Bright to start from
    if was['offsets']: j.set_offsets([0, 0, 0])
    else: print('  NOTE: the projector does not say what the offsets of %s are. Check that they are 0.' % TEMP_NAMES[temp])
    now_ = dict(st, color_profile=j.read('PMPR')); sig = dict(input_level=j.read('ISIL'), signal_colorimetry=j.read('IFCM'), signal_color_space=j.read('IFXV'))
    if sig['signal_colorimetry'] not in (None, '8', '9'): print('  NOTE: the projector does not see the signal as BT.2020 (it reads %s). Does something between it and the PGenerator change it?' % sig['signal_colorimetry'])
    if sig['signal_color_space'] not in (None, '0'): print('  NOTE: the projector gets YCbCr, not RGB. If the signal goes through a receiver, splitter or scaler, set that to pass it on unchanged.')
    begin_run(S, step, now_, color_filter=filt, **sig, **more)
    return now_

def signal_back(j, st):
    """after the PGenerator restarts, the picture can take a while, and the projector may choose another picture mode for it"""
    if st['signal'] != '0' or SIM: return st
    for _ in range(20):
        nap(1.5)
        if j.read('SC') != '0': nap(3); return projector_state(j)
    return st

def laser_100(j, mode):
    """LD Power 100 in the picture mode in use. It stays there between the steps, for the light to stay steady; `restore` puts it back"""
    lc = sure(j, 'PMCV')
    if must(j, 'PMPM', 'picture mode') != mode: raise JvcError('the picture mode changed while this was being set up. Start again.')
    if lc is None: print('  NOTE: the projector does not say its LD Power. Check in the menu that it is 100.'); return None
    if _num(lc) != LASER_100:
        f = found_pending(); f['laser'] = dict({mode: lc}, **f.get('laser', {})); _found_save(f)      # the first note of a mode is how it was found
        j.put('PMCV', _hex4(LASER_100), 'LD Power 100'); nap(3)
        print('  NOTE: LD Power was %.0f and is now 100, until the settings are restored. The light can take 15 to 20 minutes to settle.' % ((_num(lc) - 109) / 1.1))
    return LASER_100

# ---------------------------------------------------------------- white calibration math
def next_gains(P, W, g, p, tops=(0, 0, 0)):
    """P: primaries (columns); W: white read at gains g. Gains that bring white to the target, with the
    brightest channel at its top: 0, or the gain above which it does nothing (find_tops).
    Only the primaries' colors matter here, not their brightness, so P can come from any aperture."""
    c = np.linalg.solve(P, W)
    t = np.linalg.solve(P, target_xyz())
    if np.any(c <= 0) or np.any(t <= 0): raise MeterError('the readings do not add up to white. Was the meter covered or moved? Check where it is, then start again.')
    top = 256 + np.array(tops, float)
    k = np.minimum(256 + np.array(g, float), top) * (t / c) ** (1 / p)
    return [int(x) for x in np.clip(np.round(k * (top / k).min() - 256), GAIN_MIN, GAIN_MAX)]

def find_tops(look, P, W0):
    """the highest gain of each channel that still does something. On an NZ500 red gave the same light from 0 down to about -16:
    full white looks right anywhere in there, but darker grays, where red is not maxed out, would not. look(gains): white at
    those gains. The channels are searched side by side, since each one's light can be told apart."""
    c0 = np.linalg.solve(P, W0); lo, hi = [-40] * 3, [0] * 3       # at lo it has dropped, at hi it has not
    while any(h - l > 1 for l, h in zip(lo, hi)):
        g = [(l + h) // 2 for l, h in zip(lo, hi)]; c = np.linalg.solve(P, look(g))
        for i in range(3):
            if hi[i] - lo[i] > 1:
                if c[i] > .993 * c0[i]: hi[i] = g[i]
                else: lo[i] = g[i]
    return [h if h <= -4 else 0 for h in hi]                      # a few steps are within what a reading can tell

def learn_p(S, P, W1, g1, W2, g2):
    """light vs gain, from two whites at one aperture"""
    c1, c2 = np.linalg.solve(P, W1), np.linalg.solve(P, W2)
    for i in range(3):
        a, b = 256 + g1[i], 256 + g2[i]
        if abs(b - a) >= 4 and c1[i] > 0 and c2[i] > 0:
            p = math.log(c2[i] / c1[i]) / math.log(b / a)
            if .3 < p < 4: S['p_samples'].append(round(p, 4))
def p_now(S): return float(np.median(S['p_samples'])) if len(S['p_samples']) >= 2 else P_START

# ---------------------------------------------------------------- commands
def cmd_check(a):
    print('projector %s:%d' % (JVC_HOST, JVC_PORT), '(simulated)' if SIM else '')
    prog('connect', detail=JVC_HOST)
    j = Jvc()
    try:
        st = projector_state(j)
        print('  %s (model code %s)' % (st['model'], st['model_code']))
        if not CFG['model_name'] and st['model_code'] not in MODELS:
            print('  NOTE: this model code is new to the tool. Put its name in config.json as "model_name" for the reports.')
        print('  on; signal %s; picture mode %s; color profile %s; gamma %s; Dynamic Control %s; laser current %s'
              % (st['signal'], st['picture_mode'], st['color_profile'], st['gamma'], st['dynamic_control'], st['laser_current']))
        print('  aperture %d; color temperature %s; gains %s' % (st['aperture'], TEMP_NAMES.get(st['temp'], st['temp']), gstr(st['gains'])))
        if st['dynamic_control'] not in ('0', None): print('  WARNING: Dynamic Control is on. Turn it off before measuring.')
        if st['signal'] == '0': print('  WARNING: no signal. Is the PGenerator\'s picture showing on the projector?')
    finally: j.close()
    ver, meters = argyll_info(SPOTREAD)
    print('ArgyllCMS %s: %s' % (ver or 'MISSING', SPOTREAD or ARGYLL_URL)); print('meters: %s' % (', '.join(m['name'] for m in meters) or 'none connected'))
    print('correction file: %s' % (CCSS + ('' if SIM or os.path.exists(CCSS) else '  (MISSING)') if CCSS else ccss_name() or 'NOT CHOSEN'))
    if not PGEN_HOST: raise PgenError('its address is not set')
    if not SIM: pgen_ask(PGEN_HOST, 'CMD:GET_PGENERATOR_VERSION')       # only asks: a check changes nothing, not even the picture
    print('pattern generator %s: answered' % PGEN_HOST)
    if a.meter:
        show('W'); m = Meter(a.meter)
        try: nap(2.5); v = m.read()
        finally: m.close(); show('K')
        x, y = xy(v); print('white (%s): Y %.2f  x %.4f  y %.4f' % (a.meter, v[1], x, y))

def cmd_new(a):
    if os.path.exists(sess_path(a.name)): sys.exit('session %s exists already' % a.name)
    prog('connect', detail=JVC_HOST)
    j = Jvc()
    try: st = projector_state(j)
    finally: j.close()
    os.makedirs(os.path.join(SESS_DIR, a.name), exist_ok=True)
    S = dict(name=a.name, created=now(), sim=SIM, spotread=SPOTREAD, ccss=ccss_name(),
             model=st['model'], model_code=st['model_code'], filter=filter_for(st['model_code']), apertures=APERTURES,
             projector=JVC_HOST, start_state=st, laser_current=st['laser_current'],
             readings=[], baseline={}, sweep={}, p_samples=[])
    save(S); open(os.path.join(SESS_DIR, 'current.txt'), 'w').write(a.name)
    print('%s, model code %s' % (st['model'], st['model_code']))
    print('session %s started. The projector now: aperture %d, color temperature %s' % (a.name, st['aperture'], TEMP_NAMES.get(st['temp'], st['temp'])))
    if st['dynamic_control'] not in ('0', None): print('WARNING: Dynamic Control is on. Turn it off before measuring.')
    print('Next, meter on the screen: baseline --pos screen')

def cmd_baseline(a):
    S = load(); _sim['pos'] = a.pos; same_ccss(S); temp = MODES[a.mode]; first = S['baseline'].get('screen')
    if a.pos == 'beam' and first and not first.get('color_profile'): sys.exit('The screen reading was made the old way, not in BT.2020. Start with the screen again.')
    pgen_signal()
    prog('connect', detail=JVC_HOST)
    j = Jvc()
    try:
        st = signal_back(j, projector_state(j)); check_picture(st)
        prog('setup')
        st = prepare(j, S, st, temp, 'baseline ' + a.pos, a.correction_ready)
        if a.pos == 'beam' and first and first['color_profile'] != st['color_profile']: raise JvcError('the screen was read in Color Profile %s, and this is %s. Read the screen again.' % tuple(PROFILES.get(c, c) for c in (first['color_profile'], st['color_profile'])))
        moved = j.aperture() != 0
        j.set_aperture(0)
        g = [0, 0, 0]
        nap(APERTURE_WAIT if moved else 2)
        m = Meter(a.pos); S['meter_' + a.pos] = m.name
        ctx = dict(step='baseline', pos=a.pos, ap=0, temp=temp, gains=g)
        try:
            if a.aim: aim(S, m, j, ctx)
            r = measure(S, m, ctx, ['W', 'R', 'G', 'B'] * 2, stage='read')   # twice, averaged
        finally: m.close(); blank(); save(S); log_csv(S)
    finally:
        try: put_back(j, a.keep)
        finally: j.close()
    W1, W2 = r['W']
    if a.pos == 'screen': S['baseline'].pop('beam', None)     # the pair is read back to back
    S.pop('fit', None)
    if S['sweep']: S.setdefault('earlier_sweeps', []).append(S['sweep']); S['sweep'] = {}
    S['baseline'][a.pos] = dict(t=now(), gains=g, temp=temp, color_profile=st['color_profile'], drift_pct=round(abs(W2[1] / W1[1] - 1) * 100, 2),
                                **{n: np.mean(r[n], 0).tolist() for n in 'WRGB'})
    save(S)
    b = S['baseline'][a.pos]
    print('baseline, %s, aperture 0, %s based on High Bright, gains 0, Color Profile %s' % (a.pos, TEMP_NAMES[temp], PROFILES.get(st['color_profile'], st['color_profile'])))
    for n in 'WRGB':
        v = b[n]; x, y = xy(v); print('  %s  x %.4f  y %.4f  Y %.3f' % (n, x, y, v[1]))
    print('  white moved %.2f%% between the first and last reading' % b['drift_pct'])
    if b['drift_pct'] > 1: print('  NOTE: more than 1%: the light is still changing. Repeat this baseline before going on.')
    print('Next: ' + ('move the meter into the beam, diffuser on, then: baseline --pos beam' if a.pos == 'screen' else 'fit'))

def four_color(L, Sc):
    """matrix that maps beam readings of R, G, B, W onto screen readings: white exact, primaries' colors exact"""
    Lp, Sp = np.array(L[:3]).T, np.array(Sc[:3]).T
    kl, ks = np.linalg.solve(Lp, L[3]), np.linalg.solve(Sp, Sc[3])
    return (Sp * ks) @ np.linalg.inv(Lp * kl)

def cmd_fit(a):
    S = load(); B = S['baseline']
    prog('fit')
    if not ('screen' in B and 'beam' in B): sys.exit('Both baselines are needed first (screen, then beam).')
    gap = (dt.datetime.strptime(B['beam']['t'], '%Y-%m-%d %H:%M:%S') - dt.datetime.strptime(B['screen']['t'], '%Y-%m-%d %H:%M:%S')).total_seconds() / 60
    L = [np.array(B['beam'][n]) for n in 'RGBW']; Sc = [np.array(B['screen'][n]) for n in 'RGBW']
    M = four_color(L, Sc)
    Y = Sc[3][1]; sc = Y / L[3][1]
    rows = []
    for i, n in enumerate(('red', 'green', 'blue', 'white')):
        rows.append(dict(color=n, screen_xy=[round(c, 4) for c in xy(Sc[i])], beam_xy=[round(c, 4) for c in xy(L[i])],
                         diffuser_shift_dE=round(dE_scaled(L[i] * sc, Sc[i], Y), 2), after_correction_dE=round(dE_scaled(M @ L[i], Sc[i], Y), 2)))
    if S.get('meter_screen') != S.get('meter_beam'): sys.exit('The two baselines were read with different meters: do them again with one.')
    C = dict(made=now(), filter=S.get('filter'), session=S['name'], ccss=S['ccss'], meter=S.get('meter_beam'), meter_flags_beam=POS_FLAGS['beam'], meter_flags_screen=POS_FLAGS['screen'],
             note='Multiply XYZ read with the CCSS named here through the diffuser (spotread -a) by this matrix to get XYZ as read off the screen. '
                  'Colors hold anywhere in the beam and at any aperture; brightness only with the meter where it was for the beam baseline.',
             lux=round(float(L[3][1]), 3), nits=round(float(Y), 3), lux_per_nit=round(float(L[3][1] / Y), 5),
             matrix=M.round(6).tolist(), minutes_between_baselines=round(gap, 1), check=rows)
    for f in (os.path.join(SESS_DIR, S['name'], 'diffuser_correction.json'), os.path.join(SESS_DIR, 'diffuser_correction.json')):
        json.dump(C, open(f, 'w', encoding='utf8'), indent=1)
    S['fit'] = C; save(S)
    print('Diffuser correction made. How far the diffuser moves each color (dE ITP, brightness matched):')
    for r in rows: print('  %-5s screen x %.4f y %.4f | beam x %.4f y %.4f | shift %.2f -> %.2f after correction'
                         % (r['color'], *r['screen_xy'], *r['beam_xy'], r['diffuser_shift_dE'], r['after_correction_dE']))
    print('White at aperture 0: %s lux at the meter = %.1f nits on the screen, so 1 nit = %.2f lux.' % ('{:,.0f}'.format(L[3][1]), Y, L[3][1] / Y))
    off = check_linear(B)
    if abs(off) > .04: print('NOTE: in the beam, red, green and blue do not add up to white the way they do on the screen (%.1f%% off). The meter may be too close to its limit: move it back a little and do step 2 again.' % (100 * abs(off)))
    print('Baselines taken %.0f min apart.%s' % (gap, '  NOTE: over 15 min; the light may have changed in between.' if gap > 15 else ''))
    print('Saved: %s\nNext, meter left where it is: sweep' % os.path.join(SESS_DIR, 'diffuser_correction.json'))

def same_ccss(S):
    if S['ccss'] != ccss_name(): sys.exit('The correction file is now %s; this session used %s. Start a new session.' % (ccss_name(), S['ccss']))
    if S.get('filter') != filter_for(S.get('model_code')): sys.exit('This session was measured with the color filter %s. Start a new session.' % S.get('filter'))
def shared_fit():
    """the last diffuser correction, if it was made with the correction file in use now"""
    try:
        with open(os.path.join(SESS_DIR, 'diffuser_correction.json'), encoding='utf8') as f: C = json.load(f)
    except (OSError, ValueError): return None
    return C if C.get('ccss') == ccss_name() and C.get('filter') in (None, FILTER) else None

def sweep_set(S):
    """target, mode and correction of the latest sweep"""
    if S.get('sweep_set'): return S['sweep_set']
    last = max(S['sweep'].values(), key=lambda f: f['t'], default=None)
    return dict(target=last.get('target', list(D65)), temp=last.get('temp'), fit=last.get('fit')) if last else None
def matching(S):
    """the apertures done the way the latest sweep does them"""
    w = sweep_set(S) if S.get('sweep') else None
    if not w: return {}
    return {k: f for k, f in S['sweep'].items() if f.get('temp') == w['temp'] and f.get('fit') == w['fit'] and all(abs(u - v) < 5e-5 for u, v in zip(f.get('target', D65), w['target']))}

def load_matrix(S):
    if S.get('fit'): return np.array(S['fit']['matrix']), 'this session', S['fit']
    if S['baseline']: sys.exit('The screen and beam readings of this session are not finished: do both, then fit.')
    C = shared_fit()
    if not C: sys.exit('No diffuser correction made with %s yet: run both baselines, then fit.' % ccss_name())
    return np.array(C['matrix']), 'session %s (%s)' % (C['session'], C['made']), C

def cmd_sweep(a):
    S = load(); same_ccss(S); M, src, fit = load_matrix(S); _sim['pos'] = 'beam'
    temp = MODES[a.mode]
    if a.white:
        try: TARGET[:] = [float(v) for v in a.white.split(',')]; assert len(TARGET) == 2 and 0 < TARGET[0] < .8 and 0 < TARGET[1] < .9
        except (ValueError, AssertionError): sys.exit('--white is the target white as x,y, like 0.3127,0.3290')
    aps = [int(x) for x in a.apertures.split(',')] if a.apertures else APERTURES
    if any(ap not in APERTURES for ap in aps): sys.exit('apertures run from 0 to %d (set "aperture_min" in config.json for another range)' % APERTURES[-1])
    fit_id = '%s %s' % (fit['session'], fit['made'])
    S['sweep_set'] = dict(target=list(TARGET), temp=temp, fit=fit_id); S['fit_used'] = dict(source=src, made=fit['made'], session=fit['session'])
    have = matching(S); todo = [ap for ap in aps if a.redo or str(ap) not in have]     # another target, mode or correction: measure again
    if not todo: sys.exit('Every aperture asked for is done already (use --redo to measure again).')
    tn = target_name()
    print('sweep in %s from High Bright to %s, diffuser correction from %s, %d apertures: %s' % (TEMP_NAMES[temp], tn, src, len(todo), gstr(todo)))
    S['target'] = list(TARGET)
    pgen_signal()
    prog('connect', detail=JVC_HOST)
    j = Jvc(); m = None
    try:
        st = signal_back(j, projector_state(j)); check_picture(st)
        st = prepare(j, S, st, temp, 'sweep', a.correction_ready, target=list(TARGET), correction=fit_id)
        m = Meter('beam')
        if fit.get('meter') and fit['meter'] != m.name:
            raise MeterError('the diffuser correction was made with another meter (%s). Do the screen and beam readings again with this one (%s).' % (fit['meter'], m.name))
        S['meter'] = m.name
        P = None; tops = [0, 0, 0]
        for k, ap in enumerate(todo):
            _count[:] = [k, len(todo)]; here = 'aperture %d' % ap
            prog('aperture', k, len(todo), '%s · moving the aperture' % here)
            j.still(); moved = j.aperture() != ap
            j.set_aperture(ap); nap(APERTURE_WAIT if moved else 2)
            rounds = []; g = j.gains(); status = None
            ctx = lambda: dict(step='sweep', pos='beam', ap=ap, temp=temp, gains=list(g))
            if P is None or 'primaries' not in S:
                prog('primaries', detail='at %s' % here)
                r = measure(S, m, ctx(), ['W', 'R', 'G', 'B'], M, stage='read')
                S['primaries'] = dict(ap=ap, temp=temp, gains=list(g), **{n: r[n][0].tolist() for n in 'RGB'})
                W = r['W'][0]
            else:
                W = measure(S, m, ctx(), ['W'], M, stage='aperture', detail=here)['W'][0]
            P = np.array([S['primaries'][n] for n in 'RGB']).T
            if k == 0:                              # gains 0: this should be High Bright's own white
                hb = next(r for r in fit['check'] if r['color'] == 'white')['screen_xy']; off = white_dE(W, hb)
                S['start_vs_high_bright_dE'] = round(off, 2)
                if fit.get('nits') and fit['session'] == S['name'] and ap == 0:      # and its light, if the meter has not moved
                    S['start_vs_high_bright_light'] = lr = round(float(W[1] / fit['nits']), 4)
                    if abs(lr - 1) > .05: print('  NOTE: aperture 0 reads %.0f%% of the light it had in the beam reading. If the meter was moved since, the nits on screen are off: do step 2 again.' % (100 * lr))
                if off > 2: print('  NOTE: %s at gains 0 is %.1f dE from High Bright as measured on the screen. Check its Correction is High Bright.' % (TEMP_NAMES[temp], off))
                def look(x):
                    nonlocal g
                    j.set_gains(x); g = x
                    return measure(S, m, ctx(), ['W'], M, stage='aperture', detail='finding where the gains start to work')['W'][0]
                tops = S['gain_tops'] = find_tops(look, P, W)
                for n, v in zip(('red', 'green', 'blue'), tops):
                    if v: print('  NOTE: gain %s does nothing from 0 down to %d, so %d is used as its highest.' % (n, v, v))
                g = list(tops); j.set_gains(g)
            while True:
                e = white_dE(W); rounds.append(dict(gains=list(g), W=W.tolist(), dE=round(e, 3)))
                prog('aperture', k, len(todo), '%s · round %d · white error %.2f' % (here, len(rounds), e))
                x, y = xy(W)
                print('  aperture %3d  gains %-12s white x %.4f y %.4f  Y %8.2f  error %.2f' % (ap, gstr(g), x, y, W[1], e))
                if e < DE_OK: status = 'calibrated'; break
                nxt = next_gains(P, W, g, p_now(S), tops)
                if nxt == g: status = 'best the gain steps allow'; break
                if len(rounds) >= MAX_ROUNDS: status = 'not calibrated after %d rounds' % MAX_ROUNDS; break
                j.set_gains(nxt); W_old, g_old = W, g; g = nxt
                W = measure(S, m, ctx(), ['W'], M, stage='aperture', detail='%s · gains %s' % (here, gstr(g)))['W'][0]
                learn_p(S, P, W_old, g_old, W, g)
            r = measure(S, m, ctx(), ['K', 'K', 'W', 'R', 'G', 'B'], M, stage='aperture', detail='%s · contrast and gamut' % here)
            stuck = len({tuple(x['xyz']) for x in S['readings'][-6:-4]}) == 1      # the same to the last digit: counting single pulses, so in coarse steps
            K = np.mean(r['K'], 0); W2 = r['W'][0]; Wm = (W + W2) / 2
            con = Wm[1] / K[1] if K[1] > 0 else None
            nits = round(float(Wm[1]), 3) if fit['session'] == S['name'] else None      # only with the meter where it was for the beam reading
            S['sweep'][str(ap)] = dict(t=now(), black_at_meter_limit=stuck, nits=nits, black_nits=round(float(K[1]), 6) if nits else None,
                                       lux=round(float((np.linalg.inv(M) @ Wm)[1]), 3), primaries={n: r[n][0].tolist() for n in 'RGB'}, color_profile=st['color_profile'], ap=ap, temp=temp, gains=list(g), status=status, rounds=rounds,
                                       W=Wm.tolist(), K=K.tolist(), Ks=[v.tolist() for v in r['K']], contrast=round(con) if con else None,
                                       white_dE=round(white_dE(Wm), 3), dE_start=rounds[0]['dE'], drift_pct=round(abs(W2[1] / W[1] - 1) * 100, 2),
                                       target=list(TARGET), fit=fit_id)
            save(S)
            print('  aperture %3d  DONE (%s): gains %s, contrast %s:1, %s, white moved %.1f%% during contrast'
                  % (ap, status, gstr(g), '{:,}'.format(round(con)) if con else 'n/a', '%.1f nits on screen' % nits if nits else 'nits unknown (correction from another session)', S['sweep'][str(ap)]['drift_pct']))
            if stuck: print('  NOTE: black is at the limit of what the meter can read here, so this contrast is approximate. More light on the meter helps: place it closer to the lens.')
            if not con: print('  NOTE: black read 0 or less: below what the meter can read here.')
        prog('aperture', len(todo), len(todo), 'all %d done' % len(todo))
    finally:
        if m: m.close()
        blank()
        try: put_back(j, a.keep)
        finally: j.close(); save(S); log_csv(S)
    print('Next: report')

def try_password(pw, host=None, style=None):
    """for the app: log in with this password; if the projector takes it, save it. 'saved', 'not saved' or None"""
    if SIM: return 'saved'
    j = _jvc_at(host or JVC_HOST)
    try:
        if not j._try(pw, style or _style()): return None
    finally: j.close()
    return 'saved' if save_password(pw, host) else 'not saved'

def cmd_password(a):
    if a.forget:
        print('Saved password for %s removed from %s.' % (JVC_HOST, keystore_name()) if forget_password() else 'No saved password for %s.' % JVC_HOST)
        return
    if SIM: print('(simulated projector: no password)'); return
    j = Jvc.__new__(Jvc); j.s = None; j.last = 0
    try: j._connect(ask=True)
    finally: j.close()

def cmd_window(a):
    show('K' if a.off else 'W'); print('White window %s.' % ('off' if a.off else 'on the screen'))

def cmd_dynamic_off(a):
    """noted first, with its picture mode, so `restore` can turn it back on whatever happens next"""
    no_moved(); pgen_signal(); j = Jvc()          # under the test signal, so the mode it is noted for can be chosen again when it goes back
    try:
        known(signal_back(j, projector_state(j))); mode, was = steady_mode(j), must(j, 'PMDC', 'Dynamic Control')
        if was != '0':
            f = found_pending() or dict(t=now()); _found_save(dict(f, dynamic=dict({mode: was}, **(f.get('dynamic') or {})))); j.set_dynamic('0')
        print('Dynamic Control is off.')
    finally: j.close()

def cmd_restore(a):
    prog('restore')
    if a.forget: found_forget(); print('The settings stay as they are now. The note of how they were is kept next to it in the sessions folder.'); return
    if a.not_from:
        print('Noted: %s is another projector.' % a.not_from if found_settle(a.not_from, False) else 'There is no note for %s.' % a.not_from); return
    if a.source and not found_settle(a.source, True): sys.exit('There is no note for %s.' % a.source)
    mv = found_moved()
    if mv: print('NOTE: a run on the projector at %s was cut off. If this is the same one at a new address: restore --from %s' % (mv[0], mv[0]))
    if 'pgen' not in (found_pending() or {}): blank()
    try: restore()
    finally: blank()

# ---------------------------------------------------------------- report
BG, INK, SUB, DIM, GR = '#0e1116', '#f4f6f9', '#a3acb9', '#7f8a99', '#242a33'
BLUE, ORANGE, RED, GREEN, BLUE2 = '#3987e5', '#f0a03c', '#eb6263', '#0aac23', '#338ced'
def _t(x, y, s, sz=17, c=SUB, an='middle', w=400): return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{sz}" fill="{c}" text-anchor="{an}" font-weight="{w}">{s}</text>'
def chart(w, h, xs, series, lo, hi, step, fmt='{:,.0f}', labels=None):
    L, R, T, Bm = 78, 24, 16, 44
    X = lambda i: L + 20 + i * (w - L - R - 20) / max(1, len(xs) - 1); Y = lambda v: T + (hi - v) / (hi - lo) * (h - T - Bm); o = []
    for v in np.arange(lo, hi + 1e-9, step):
        o.append(f'<path d="M{L} {Y(v):.1f}H{w}" stroke="{GR if v > lo + 1e-9 else "#3a424e"}"/>' + _t(L - 10, Y(v) + 6, fmt.format(v), 15, DIM, 'end'))
    for vals, c in series:
        p = [(X(i), Y(v)) for i, v in enumerate(vals) if v is not None]
        if not p: continue
        o.append('<path d="M' + 'L'.join('%.1f %.1f' % q for q in p) + f'" fill="none" stroke="{c}" stroke-width="3" stroke-linejoin="round"/>')
        o += [f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4.5" fill="{c}" stroke="{BG}" stroke-width="2"/>' for a, b in p]
    for lab in labels or []:
        i, v, c = lab[:3]; dy = lab[3] if len(lab) > 3 else -12
        if v is not None: o.append(_t(X(i), Y(v) + dy, fmt.format(v), 14, c, w=600))
    for i, x in enumerate(xs): o.append(_t(X(i), h - 14, x, 15))
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{"".join(o)}</svg>'
def span(v, n):
    """(low, high, step) of an axis that fits these values, not starting at 0: for dots, where the distances matter"""
    lo, hi = min(v), max(v); d = max(hi - lo, abs(hi) * .02, 1e-6) * 1.15; e = 10 ** math.floor(math.log10(d)) / 10
    s = next(m * e for m in (1, 2, 2.5, 5, 10, 20, 25, 50, 100) if d / (m * e) <= n - .5)
    a, b = s * math.floor(lo / s), s * math.ceil(hi / s); return (a, b, s) if b > a else (a - s, b + s, s)      # a single value: room on both sides
def spread(labels, dx, dy):
    """the labels (text, x, y) that fit without touching: the ends first, then the rest"""
    order = [labels[0], labels[-1], *labels[1:-1]] if len(labels) > 2 else labels; kept = []
    for l in order:
        if all(abs(l[1] - o[1]) > dx or abs(l[2] - o[2]) > dy for o in kept): kept.append(l)
    return kept
def trade_chart(w, h, pts, unit):
    """contrast against brightness"""
    if not pts: return ''
    L, R, T, Bm = 78, 40, 28, 44; y0, y1, sy = span([p[2] for p in pts], 5); x0, x1, sx = span([p[1] for p in pts], 9)
    X = lambda v: L + (v - x0) / (x1 - x0) * (w - L - R); Y = lambda v: T + (y1 - v) / (y1 - y0) * (h - T - Bm); o = []
    for k in range(round((y1 - y0) / sy) + 1): v = y0 + k * sy; o.append(f'<path d="M{L} {Y(v):.1f}H{w - R}" stroke="{GR if k else "#3a424e"}"/>' + _t(L - 10, Y(v) + 6, '{:,.0f}'.format(v), 15, DIM, 'end'))
    for k in range(round((x1 - x0) / sx) + 1): v = x0 + k * sx; o.append(_t(X(v), h - 14, '{:,g} nits'.format(v) if unit == 'nits' else '%g%%' % v, 15))
    o.append('<path d="M' + 'L'.join('%.1f %.1f' % (X(b), Y(c)) for _, b, c in pts) + f'" fill="none" stroke="{BLUE}" stroke-width="3" stroke-linejoin="round"/>')
    for a, b, c in pts: o.append(f'<circle cx="{X(b):.1f}" cy="{Y(c):.1f}" r="5" fill="{BLUE}" stroke="{BG}" stroke-width="2"/>')
    for a, x, y in spread([(a, X(b) + 12, Y(c) - 12) for a, b, c in pts], 28, 16): o.append(_t(x, y, a, 14, INK, w=600))
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{"".join(o)}</svg>'
def nice(hi):
    e = 10 ** math.floor(math.log10(hi)); s = next(m * e for m in (1, 2, 2.5, 5, 10) if hi / (m * e) <= 6)
    return s * math.ceil(hi / s), s

def cmd_report(a):
    S = load(); F = matching(S); W = sweep_set(S); d = os.path.join(SESS_DIR, S['name'])
    prog('report')
    aps = sorted((int(k) for k in F), reverse=True)
    if not aps: sys.exit('Nothing swept yet.')
    other = sorted((int(k) for k in S['sweep'] if k not in F), reverse=True)
    if other: print('NOTE: left out, measured with another target, mode or correction: aperture %s' % gstr(other))
    W0 = F['0']['W'][1] if '0' in F else None
    rows = []
    for ap in aps:
        f = F[str(ap)]
        rows.append(dict(aperture=ap, color_filter=S.get('filter'), contrast=f['contrast'], nits_on_screen=f.get('nits'), black_nits=f.get('black_nits'), lux_at_meter=f.get('lux'), contrast_approximate=f.get('black_at_meter_limit'), white_Y=round(f['W'][1], 3), black_Y=round(f['K'][1], 6),
                         light_pct_of_ap0=round(100 * f['W'][1] / W0, 1) if W0 else None, gain_red=f['gains'][0], gain_green=f['gains'][1],
                         gain_blue=f['gains'][2], white_dE_start=f['dE_start'], white_dE_end=f['white_dE'], rounds=len(f['rounds']),
                         **{'%s_%s' % (n, c): round(v, 4) for n, p in (('red', 'R'), ('green', 'G'), ('blue', 'B')) for c, v in zip('xy', xy(f['primaries'][p]) if f.get('primaries') else ())},
                         mode=TEMP_NAMES.get(f['temp'], f['temp']), target_x=W['target'][0], target_y=W['target'][1], status=f['status']))
    with open(os.path.join(d, 'results.csv'), 'w', encoding='utf8') as fo:
        fo.write(','.join(rows[0]) + '\n')
        for r in rows: fo.write(','.join('' if v is None else str(v) for v in r.values()) + '\n')
    xs = [str(ap) for ap in aps]
    cs = [r['contrast'] for r in rows]
    clo, chi, cst = span([v for v in cs if v] or [0, 1], 5)          # the scales fit what was measured, dim or bright
    con = chart(720, 300, xs, [(cs, BLUE)], clo, chi, cst, labels=[(i, v, INK) for i, v in enumerate(cs) if i % 3 == 0])
    lp = [r['light_pct_of_ap0'] for r in rows]
    light = chart(720, 300, xs, [(lp, BLUE)], 0, 100, 20, '{:.0f}%', labels=[(i, v, INK) for i, v in enumerate(lp) if i % 3 == 0 and i])
    nt = [r['nits_on_screen'] for r in rows]; has_nits = all(nt)
    lname = 'Brightness on screen, nits (estimated)' if has_nits else 'Light, % of aperture 0'
    if has_nits: nlo, nhi, ns = span(nt, 5); light = chart(720, 300, xs, [(nt, BLUE)], nlo, nhi, ns, '{:,.0f}', labels=[(i, v, INK) for i, v in enumerate(nt) if i % 3 == 0])
    trade = trade_chart(1480, 400, [(r['aperture'], n, r['contrast']) for r, n in zip(rows, nt if has_nits else lp) if n and r['contrast']], 'nits' if has_nits else '%')
    gr = [[r['gain_' + c] for r in rows] for c in ('red', 'green', 'blue')]
    lo = min([v for s in gr for v in s if v is not None] or [-10]); lo, gs = -nice(max(10, -lo) * 1.1)[0], nice(max(10, -lo) * 1.1)[1]
    gains = chart(720, 300, xs, [(gr[0], RED), (gr[1], GREEN), (gr[2], BLUE2)], lo, 0, gs, '{:.0f}')
    ea = [r['white_dE_end'] for r in rows]; etop, es = nice(max([v for v in ea if v] + [DE_OK]) * 1.15)
    err = chart(720, 300, xs, [(ea, BLUE)], 0, etop, es, '{:.1f}')
    table = ('<table><tr><th>Aperture</th><th>%s</th><th>Contrast</th><th>White dE</th><th>Gains R / G / B</th></tr>' % ('Nits' if has_nits else 'Light') +
             ''.join('<tr><td>%d</td><td>%s</td><td>%s%s</td><td>%.2f</td><td>%d / %d / %d</td></tr>' % (r['aperture'], '%.1f' % r['nits_on_screen'] if has_nits else '%s%%' % (r['light_pct_of_ap0'] or '-'),
                     '\u2248 ' if r['contrast_approximate'] else '', '{:,}:1'.format(r['contrast']) if r['contrast'] else '-', r['white_dE_end'], r['gain_red'], r['gain_green'], r['gain_blue']) for r in rows) + '</table>')
    filt = {'in': ' with the color filter in the light', 'out': ' with the color filter out of the light'}.get(S.get('filter'), '')
    esc = lambda t: html_.escape(str(t))
    leg = lambda items: '<div class="leg">' + ''.join(f'<span><b class="k" style="background:{c}"></b>{n}</span>' for c, n in items) + '</div>'
    css = f'''*{{box-sizing:border-box}}body{{margin:0;background:{BG};color:{INK};font-family:"Segoe UI",sans-serif;padding:48px 60px;width:1600px}}h1{{font-size:44px;margin:0 0 8px;font-weight:700}}p{{margin:0;color:{SUB};font-size:20px;line-height:1.45}}h2{{font-size:25px;margin:34px 0 4px;font-weight:600}}.leg{{display:flex;gap:30px;margin:10px 0 8px;font-size:18px;color:{INK}}}.leg span{{display:flex;align-items:center;gap:10px}}b.k{{width:26px;height:6px;border-radius:3px;display:inline-block}}.r{{display:flex;justify-content:space-between}}svg{{display:block;font-family:"Segoe UI",sans-serif}}table{{border-collapse:collapse;font-size:17px;margin-top:8px;font-variant-numeric:tabular-nums}}td,th{{padding:8px 14px;text-align:right;color:{SUB};font-weight:400;border-bottom:1px solid {GR}}}td:first-child,th:first-child{{text-align:left;color:{INK}}}td{{color:{INK}}}.r table{{width:100%}}.f{{font-size:16px;margin-top:10px}}'''
    temp = TEMP_NAMES.get(W['temp'], ''); prof = F[str(aps[0])].get('color_profile')
    html = f'''<meta charset="utf-8"><style>{css}</style><h1>JVC {esc(S.get('model', ''))} at every lens aperture</h1>
<p>LD Power 100, Color Profile {PROFILES.get(prof, prof)}{filt}. White calibrated to {target_name(W['target'])} at each aperture with the gains of {temp}, based on High Bright. Contrast is a 10% white window against full black, measured in the beam.{' Nits are estimates for this screen and image size.' if has_nits else ''}{' SIMULATED DATA.' if S.get('sim') else ''}</p>
<h2>Contrast vs. brightness</h2>{trade}
<div class="r"><div style="width:700px"><h2>Results by aperture</h2>{table}{'<p class="f">\u2248: black was at the limit of what the meter can read, so the contrast is approximate.</p>' if any(r['contrast_approximate'] for r in rows) else ''}</div>
<div><h2>Contrast</h2>{con}<h2>{lname}</h2>{light}</div></div>
<div class="r"><div><h2>Gains for {target_name(W['target'])}</h2>{leg([(RED, 'Red'), (GREEN, 'Green'), (BLUE2, 'Blue')])}{gains}</div>
<div><h2>White dE after calibration</h2><div class="leg"><span style="color:{SUB}">dE ITP, target under {DE_OK}</span></div>{err}</div></div>
<p class="f" style="margin-top:28px">{esc(S.get('meter', 'meter'))}, {'no correction file' if S['ccss'] == 'none' else 'correction file ' + esc(S['ccss'])}{'' if S.get('fit') else ', diffuser correction from ' + esc(S.get('fit_used', {}).get('source', 'an earlier session'))}. Measured {max(f['t'] for f in F.values())[:10]} with JVC NZ Aperture Sweeper.</p>'''
    hp = os.path.join(d, 'report.html'); open(hp, 'w', encoding='utf8').write(html)
    png = os.path.join(d, 'report.png')
    if os.path.exists(png): os.remove(png)
    if EDGE:
        prof = os.path.join(d, '.edge-profile')
        try:
            subprocess.run([EDGE, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--force-device-scale-factor=1.25',
                            '--user-data-dir=' + prof, '--window-size=1600,1890', '--screenshot=' + png, 'file:///' + hp.replace('\\', '/')],
                           timeout=40, capture_output=True)
        except subprocess.TimeoutExpired: pass
        for _ in range(40):                   # Edge hands off and writes the file a moment later
            if os.path.exists(png) and os.path.getsize(png) > 0: break
            time.sleep(.5)
        time.sleep(1.5); shutil.rmtree(prof, ignore_errors=True)
    print('Saved: %s\n       %s%s' % (os.path.join(d, 'results.csv'), hp, ('\n       ' + png) if os.path.exists(png) else '  (no PNG: Edge did not make one)'))
    print('aperture | contrast | nits   | light % | gains R,G,B | white dE start -> end | rounds | status')
    for r in rows:
        print('%8d | %8s | %6s | %7s | %-11s | %5.2f -> %4.2f | %6d | %s' % (r['aperture'], '{:,}'.format(r['contrast']) if r['contrast'] else '-', '%.1f' % r['nits_on_screen'] if r['nits_on_screen'] else '-', r['light_pct_of_ap0'] or '-',
              gstr([r['gain_red'], r['gain_green'], r['gain_blue']]), r['white_dE_start'], r['white_dE_end'], r['rounds'], r['status']))

_lock = None
def only_one():
    """one copy at a time may change or restore anything"""
    global _lock
    os.makedirs(SESS_DIR, exist_ok=True); _lock = open(os.path.join(SESS_DIR, 'in-use.lock'), 'a+'); end = time.time() + 6
    while True:
        try:
            _lock.seek(0)
            if os.name == 'nt': import msvcrt; msvcrt.locking(_lock.fileno(), msvcrt.LK_NBLCK, 1)
            else: import fcntl; fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.time() > end: raise JvcError('another copy of this app is measuring or restoring. Let it finish first.')
            time.sleep(.3)
def stay_awake():
    """the computer must not go to sleep in the middle of a step; Windows forgets this when the step ends"""
    try:
        if os.name == 'nt': import ctypes; ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    except Exception: pass
class Out:
    """the app may be gone while a step still runs. Writing to it must not fail then, or the settings would not go back"""
    gone = False
    def __init__(self, o): self.o = o
    def write(self, t):
        try: return self.o.write(t)
        except (OSError, ValueError): Out.gone = True; return len(t)
    def flush(self):
        try: self.o.flush()
        except (OSError, ValueError): Out.gone = True
    def __getattr__(self, k): return getattr(self.o, k)

def main():
    for o in (sys.stdout, sys.stderr):
        if hasattr(o, 'reconfigure'): o.reconfigure(errors='replace', **({} if o.isatty() else {'encoding': 'utf-8'}))
    if sys.stdout: sys.stdout = Out(sys.stdout)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('check'); p.add_argument('--meter', choices=POS_FLAGS)
    p = sub.add_parser('new'); p.add_argument('name')
    p = sub.add_parser('baseline'); p.add_argument('--pos', choices=POS_FLAGS, required=True)
    p.add_argument('--mode', choices=tuple(MODES), default='custom1', help='the custom color temperature to read High Bright in')
    p.add_argument('--correction-ready', action='store_true', help="that mode's Correction is already High Bright (when the projector will not say)")
    p.add_argument('--keep', action='store_true', help='leave aperture 0 and the rest set afterwards')
    p.add_argument('--aim', action='store_true', help='show live lux first, to place the meter; Enter goes on')
    p = sub.add_parser('sweep'); p.add_argument('--mode', choices=tuple(MODES), default='custom1',
                                                       help='the one color temperature whose gains are changed, based on High Bright')
    p.add_argument('--correction-ready', action='store_true', help="that mode's Correction is already High Bright (when the projector will not say)")
    p.add_argument('--white', help='target white as x,y (default D65: 0.3127,0.3290)')
    p.add_argument('--apertures'); p.add_argument('--redo', action='store_true')
    p.add_argument('--keep', action='store_true', help='leave the last aperture and gains set instead of putting the settings back')
    for n in ('fit', 'report'): sub.add_parser(n)
    p = sub.add_parser('restore'); p.add_argument('--from', dest='source', metavar='ADDRESS', help='the projector had this address when the run was cut off')
    p.add_argument('--not-from', metavar='ADDRESS', help='the run cut off at this address was on another projector')
    p.add_argument('--forget', action='store_true', help='keep the settings as they are now, and set the note aside')
    p = sub.add_parser('window', help='put the white window up, to aim the meter'); p.add_argument('--off', action='store_true')
    sub.add_parser('dynamic-off', help='turn Dynamic Control off until `restore`')
    p = sub.add_parser('password'); p.add_argument('--forget', action='store_true', help='remove the saved password')
    argv = sys.argv[1:]                       # "--apertures -8,-9" would read as an option: glue it on
    for i in range(len(argv) - 1):
        if argv[i] == '--apertures': argv[i:i + 2] = ['--apertures=' + argv[i + 1], '']
    a = ap.parse_args([x for x in argv if x != ''])
    try:
        if a.cmd in ('baseline', 'sweep', 'restore', 'dynamic-off'): only_one()
        if a.cmd in ('baseline', 'sweep'): stay_awake()
        globals()['cmd_' + a.cmd.replace('-', '_')](a)
    except Cancelled: print('Cancelled.'); sys.exit(5)
    except JvcError as e: sys.exit('PROJECTOR: %s' % e)
    except MeterError as e: sys.exit('METER: %s' % e)
    except OSError as e: sys.exit('FILES: %s' % e)
    except PgenError as e: sys.exit('PATTERN GENERATOR %s did not answer: %s. Is it on, and on the same network?' % (e.host or PGEN_HOST, e))
    except Exception as e:
        import traceback; traceback.print_exc(); sys.exit('Something went wrong in the app itself: %s: %s' % (type(e).__name__, e))

if __name__ == '__main__':
    main()
