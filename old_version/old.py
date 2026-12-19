#!/usr/bin/env python3
"""
================================================================================
  N E O N   R I F T  -  a neon twin-stick roguelite arena shooter
================================================================================
  One file. Python 3.8+ and pygame 2.x only. Every graphic and every sound is
  generated procedurally at runtime - no external assets.

  DEFAULT CONTROLS  (everything is rebindable in SETTINGS > CONTROLS)
    W A S D / arrows .... move            Mouse ............ aim, hold LMB to fire
    SPACE ............... dash (i-frames) RMB / SHIFT ....... bomb
    ESC / P ............. pause           M ................ mute
    F11 ................. fullscreen      F3 ............... FPS / debug
    F ................... toggle all post effects
    Gamepad: left stick move, right stick aim+fire, A / RT dash, B / LB bomb,
             Start pause.

  SETTINGS (title screen or pause menu)
    Graphics presets POTATO / LOW / MEDIUM / HIGH / ULTRA plus per-effect
    options (bloom, particles, grid resolution, grain, scanlines, shake ...),
    optional auto-performance, audio mixer, difficulty, accessibility options
    and full key / mouse rebinding.  Settings are stored in
    neon_rift_settings.json next to this script (switch "SAVE SETTINGS TO DISK"
    off for a file-free session).

  Survive escalating waves, collect shards, level up, build a monster.
  A boss arrives every 5 waves (five different bosses).  Chain kills for a
  score multiplier.
================================================================================
"""
import math
import random
import sys
import os
import array
import threading
import time
import textwrap
import json

import pygame

# ------------------------------------------------------------------------------
# 1. CONFIG & HELPERS
# ------------------------------------------------------------------------------
W, H = 1280, 720
FPS = 60
DT = 1.0 / FPS
TAU = math.tau
PI = math.pi
ARENA = pygame.Rect(30, 30, W - 60, H - 60)
CELL = 64                      # spatial-hash cell size
WHITE = (255, 255, 255)

C_PLAYER = (140, 255, 255)
C_BULLET = (255, 245, 170)
C_EBULLET = (255, 70, 120)
C_SHARD = (110, 255, 200)
C_DRIFTER = (255, 70, 200)
C_SEEKER = (255, 90, 60)
C_SPLITTER = (120, 255, 90)
C_TURRET = (255, 220, 60)
C_SHIELDER = (90, 170, 255)
C_SNAKE = (60, 255, 190)
C_BOMBER = (255, 150, 30)
C_RAMMER = (255, 100, 70)
C_SNIPER = (215, 235, 255)
C_CARRIER = (190, 110, 255)
C_MITE = (225, 175, 255)
C_PHANTOM = (160, 165, 255)
C_LINKER = (255, 175, 225)
C_GRAV = (95, 135, 255)

KIND_COLOR = {'drifter': C_DRIFTER, 'seeker': C_SEEKER, 'splitter': C_SPLITTER,
              'turret': C_TURRET, 'shielder': C_SHIELDER, 'snake': C_SNAKE,
              'bomber': C_BOMBER, 'rammer': C_RAMMER, 'sniper': C_SNIPER, 'carrier': C_CARRIER,
              'phantom': C_PHANTOM, 'linker': C_LINKER, 'gravitron': C_GRAV}

PALETTES = [
    dict(grid=(40, 110, 230), accent=(0, 240, 255), neb1=(110, 40, 220), neb2=(0, 110, 210)),
    dict(grid=(170, 50, 220), accent=(255, 70, 210), neb1=(230, 40, 160), neb2=(110, 40, 230)),
    dict(grid=(40, 190, 120), accent=(90, 255, 150), neb1=(20, 190, 150), neb2=(40, 120, 230)),
    dict(grid=(230, 110, 40), accent=(255, 170, 50), neb1=(240, 80, 40), neb2=(210, 40, 110)),
    dict(grid=(110, 160, 240), accent=(200, 230, 255), neb1=(80, 110, 240), neb2=(150, 70, 220)),
]

hyp = math.hypot
cos = math.cos
sin = math.sin
atan2 = math.atan2


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mulc(c, k):
    if k < 0:
        k = 0
    return (min(255, int(c[0] * k)), min(255, int(c[1] * k)), min(255, int(c[2] * k)))


def mixc(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def ci(c):
    return (int(c[0]), int(c[1]), int(c[2]))


def ang_diff(a, b):
    return (b - a + PI) % TAU - PI


def ease_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 1 - (1 - t) ** 3


def ease_out_back(t):
    t = clamp(t, 0.0, 1.0)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def poly_pts(cx, cy, r, n, rot=0.0):
    step = TAU / n
    return [(cx + cos(rot + i * step) * r, cy + sin(rot + i * step) * r) for i in range(n)]


def seg_dist(px, py, ax, ay, bx, by):
    """Distance from point to line segment."""
    abx, aby = bx - ax, by - ay
    l2 = abx * abx + aby * aby
    if l2 <= 1e-9:
        return hyp(px - ax, py - ay)
    t = clamp(((px - ax) * abx + (py - ay) * aby) / l2, 0.0, 1.0)
    return hyp(px - (ax + abx * t), py - (ay + aby * t))


# ------------------------------------------------------------------------------
# 2. PROCEDURAL AUDIO
# ------------------------------------------------------------------------------
SR = 22050


def _sweep(dur, f0, f1, wave='sine', vol=0.6, decay=2.5, noise=0.0, attack=0.003):
    n = int(SR * dur)
    out = [0.0] * n
    ph = 0.0
    ratio = f1 / f0
    ai = 1.0 / max(1, int(SR * attack))
    rnd = random.random
    for i in range(n):
        p = i / n
        ph += TAU * f0 * (ratio ** p) / SR
        if wave == 'sine':
            s = sin(ph)
        elif wave == 'square':
            s = 1.0 if (ph % TAU) < PI else -1.0
        elif wave == 'saw':
            s = ((ph / TAU) % 1.0) * 2.0 - 1.0
        else:
            s = abs(((ph / TAU) % 1.0) - 0.5) * 4.0 - 1.0
        if noise:
            s = s * (1.0 - noise) + (rnd() * 2.0 - 1.0) * noise
        a = i * ai
        if a > 1.0:
            a = 1.0
        out[i] = s * ((1.0 - p) ** decay) * a * vol
    return out


def _noise(dur, vol=0.6, f0=0.6, f1=0.05, decay=2.0):
    n = int(SR * dur)
    out = [0.0] * n
    y = 0.0
    rnd = random.random
    for i in range(n):
        p = i / n
        a = f0 + (f1 - f0) * p
        y += a * ((rnd() * 2.0 - 1.0) - y)
        out[i] = y * ((1.0 - p) ** decay) * vol
    return out


def _hat(dur, vol):
    n = int(SR * dur)
    out = [0.0] * n
    prev = 0.0
    for i in range(n):
        x = random.random() * 2.0 - 1.0
        out[i] = (x - prev) * 0.5 * ((1.0 - i / n) ** 3) * vol
        prev = x
    return out


def _mix(*parts):
    n = max(len(p) for p in parts)
    out = [0.0] * n
    for p in parts:
        for i, v in enumerate(p):
            out[i] += v
    return out


def _cat(*parts):
    out = []
    for p in parts:
        out.extend(p)
    return out


def _siren(dur, vol=0.5):
    n = int(SR * dur)
    out = [0.0] * n
    ph = 0.0
    for i in range(n):
        t = i / SR
        f = 560 + 340 * (0.5 + 0.5 * sin(t * TAU * 1.6))
        ph += TAU * f / SR
        s = ((ph / TAU) % 1.0) * 2 - 1
        env = min(1.0, i / 800) * min(1.0, (n - i) / 3000)
        out[i] = s * 0.6 * env * vol
    return out


def _hz(semi, base=110.0):
    return base * (2.0 ** (semi / 12.0))


def _render_note(buf, start, freq, dur, vol, wave='saw', decay=6.0, lp=1.0, attack=0.004):
    n = int(dur * SR)
    if start >= len(buf):
        return
    end = min(len(buf), start + n)
    total = end - start
    inc = freq / SR
    ph = 0.0
    e = 1.0
    dm = math.exp(-decay / SR)
    y = 0.0
    ai = 1.0 / max(1, int(attack * SR))
    rel = int(0.02 * SR)
    for k in range(total):
        ph += inc
        if ph >= 1.0:
            ph -= 1.0
        if wave == 'saw':
            s = ph * 2.0 - 1.0
        elif wave == 'square':
            s = 1.0 if ph < 0.5 else -1.0
        elif wave == 'tri':
            s = abs(ph * 2.0 - 1.0) * 2.0 - 1.0
        else:
            s = sin(ph * TAU)
        if lp < 1.0:
            y += lp * (s - y)
            s = y
        a = k * ai
        if a > 1.0:
            a = 1.0
        r = total - k
        if r < rel:
            a *= r / rel
        buf[start + k] += s * e * a * vol
        e *= dm


def _add_at(buf, start, samples, gain):
    end = min(len(buf), start + len(samples))
    for i in range(start, end):
        buf[i] += samples[i - start] * gain


def _compose_music():
    """Builds 4 layers (bass+pad, drums, arp, lead) of a 4-bar synthwave loop."""
    step = 0.125
    nsteps = 64
    sps = int(SR * step)
    total = sps * nsteps
    bass = [0.0] * total
    drums = [0.0] * total
    arp = [0.0] * total
    lead = [0.0] * total
    chords = [(0, (0, 3, 7)), (-4, (0, 4, 7)), (3, (0, 4, 7)), (-2, (0, 4, 7))]
    kick = _mix(_sweep(0.2, 165, 42, 'sine', 0.95, 3.0), _noise(0.012, 0.35, 0.9, 0.5, 1.0))
    snare = _mix(_noise(0.17, 0.55, 0.7, 0.35, 2.0), _sweep(0.09, 210, 150, 'tri', 0.3, 3.0))
    hat = _hat(0.045, 0.5)
    ohat = _hat(0.16, 0.4)
    for bar in range(4):
        root, tri = chords[bar]
        b0 = bar * 16
        for s in (0, 3, 6, 8, 11, 14):
            f = _hz(root + (12 if s == 14 else 0))
            _render_note(bass, (b0 + s) * sps, f, 0.17, 0.5, 'saw', 5.0, 0.22)
        _render_note(bass, b0 * sps, _hz(root + 12), 1.95, 0.13, 'sine', 0.4, 1.0, 0.3)
        _render_note(bass, b0 * sps, _hz(root + 19), 1.95, 0.10, 'sine', 0.4, 1.0, 0.3)
        tones = [tri[0], tri[1], tri[2], 12]
        seq = (0, 1, 2, 3, 2, 1, 2, 3)
        for s in range(16):
            f = _hz(root + 24 + tones[seq[s % 8]])
            _render_note(arp, (b0 + s) * sps, f, 0.12, 0.13, 'square', 12.0, 0.45)
        for s in (0, 4, 8, 12):
            _add_at(drums, (b0 + s) * sps, kick, 0.9)
        for s in (4, 12):
            _add_at(drums, (b0 + s) * sps, snare, 0.6)
        for s in range(16):
            if s % 4 == 2:
                _add_at(drums, (b0 + s) * sps, ohat, 0.22)
            elif s % 2 == 0:
                _add_at(drums, (b0 + s) * sps, hat, 0.24)
            else:
                _add_at(drums, (b0 + s) * sps, hat, 0.09)
    mel = [
        [(0, 7, 3), (3, 5, 1), (4, 3, 4), (8, 0, 2), (10, 3, 2), (12, 7, 4)],
        [(0, 5, 3), (3, 3, 1), (4, 0, 4), (8, -4, 2), (10, 0, 2), (12, 5, 4)],
        [(0, 7, 3), (3, 3, 1), (4, 7, 4), (8, 10, 2), (10, 7, 2), (12, 3, 4)],
        [(0, 2, 3), (3, 5, 1), (4, 2, 4), (8, -2, 2), (10, 2, 2), (12, 10, 4)],
    ]
    for bar in range(4):
        for s, semi, ln in mel[bar]:
            _render_note(lead, (bar * 16 + s) * sps, _hz(semi, 440.0), ln * step * 0.95,
                         0.2, 'saw', 1.6, 0.3, 0.01)
    out = []
    for layer in (bass, drums, arp, lead):
        peak = max(0.001, max(max(layer), -min(layer)))
        sc = 0.85 / peak
        out.append(array.array('h', [int(v * sc * 32767) for v in layer]))
    return out


class Audio:
    """All sound is synthesized at start-up.  Degrades to silence if no mixer."""

    def __init__(self):
        self.ok = False
        self.muted = False
        self.sfx = {}
        self.last = {}
        self.layers = []
        self.vol = [0.0] * 4
        self._mdata = None
        self.music_vol = 0.55
        self.sfx_vol = 0.8
        self.duck = 1.0
        self.channels = 1
        try:
            if not pygame.mixer.get_init():
                try:
                    pygame.mixer.init(SR, -16, 1, 512, allowedchanges=0)
                except Exception:                     # noqa
                    pygame.mixer.init(SR, -16, 1, 512)
            init = pygame.mixer.get_init()
            if not init or abs(init[1]) != 16:
                raise RuntimeError('unsupported mixer format')
            self.channels = init[2]
            pygame.mixer.set_num_channels(32)
            pygame.mixer.set_reserved(4)
            self._build_sfx()
            self.ok = True
            threading.Thread(target=self._music_job, daemon=True).start()
        except Exception as ex:                       # noqa
            print('[audio disabled]', ex)
            self.ok = False

    def _snd(self, samples):
        pk = max(0.001, max(max(samples), -min(samples)))
        sc = min(1.0, 0.95 / pk)
        ints = [int(clamp(v * sc, -1, 1) * 32767) for v in samples]
        if self.channels == 2:
            ints = [x for v in ints for x in (v, v)]
        return pygame.mixer.Sound(buffer=array.array('h', ints).tobytes())

    def _build_sfx(self):
        S = self._snd
        sh = lambda f0, f1: S(_mix(_sweep(0.085, f0, f1, 'square', 0.35, 2.5),
                                   _noise(0.03, 0.15, 0.8, 0.3, 1.5)))
        self.sfx['shoot'] = [sh(1000, 380), sh(880, 340), sh(1150, 420)]
        self.sfx['hit'] = S(_mix(_noise(0.04, 0.5, 0.8, 0.3, 2.0), _sweep(0.035, 320, 160, 'square', 0.25, 2)))
        self.sfx['boom'] = [S(_mix(_noise(0.32, 0.8, 0.4, 0.03, 2.0), _sweep(0.32, 150, 38, 'sine', 0.8, 2.0)))
                            for _ in range(2)]
        self.sfx['boom_big'] = S(_mix(_noise(0.7, 0.9, 0.35, 0.02, 1.8), _sweep(0.7, 120, 28, 'sine', 0.9, 1.6)))
        self.sfx['boom_boss'] = S(_mix(_noise(1.8, 0.9, 0.3, 0.012, 1.4), _sweep(1.8, 100, 20, 'saw', 0.6, 1.4)))
        self.sfx['dash'] = S(_noise(0.26, 0.6, 0.04, 0.55, 1.1))
        scale = (0, 2, 4, 7, 9, 12, 14, 16)
        self.sfx['pickup'] = [S(_sweep(0.09, 700 * 2 ** (n / 12), 1050 * 2 ** (n / 12), 'tri', 0.45, 2.0))
                              for n in scale]
        arp = [_sweep(0.11, 523 * 2 ** (n / 12), 523 * 2 ** (n / 12), 'square', 0.3, 1.5) for n in (0, 4, 7, 12, 16)]
        self.sfx['levelup'] = S(_cat(*arp))
        self.sfx['bomb'] = S(_mix(_noise(1.2, 0.85, 0.4, 0.015, 1.5), _sweep(1.2, 220, 24, 'saw', 0.5, 1.5)))
        self.sfx['hurt'] = S(_mix(_sweep(0.5, 190, 55, 'saw', 0.6, 1.5), _noise(0.35, 0.5, 0.3, 0.05, 2.0)))
        self.sfx['shield'] = S(_mix(_sweep(0.3, 900, 300, 'sine', 0.5, 2.0), _sweep(0.3, 1350, 450, 'tri', 0.3, 2.0)))
        self.sfx['warning'] = S(_siren(1.8))
        self.sfx['click'] = S(_sweep(0.05, 900, 1500, 'square', 0.25, 2))
        self.sfx['select'] = S(_cat(_sweep(0.07, 660, 660, 'square', 0.3, 1.5), _sweep(0.12, 990, 990, 'square', 0.3, 1.5)))
        self.sfx['spawn'] = S(_sweep(0.12, 300, 700, 'sine', 0.3, 2.0))
        self.sfx['ebullet'] = S(_sweep(0.05, 500, 300, 'tri', 0.18, 2.0))
        self.sfx['lightning'] = S(_mix(_noise(0.12, 0.6, 0.9, 0.5, 1.2), _sweep(0.12, 1800, 400, 'saw', 0.25, 2)))
        self.sfx['rail'] = S(_mix(_sweep(0.4, 2400, 200, 'saw', 0.5, 1.5), _noise(0.3, 0.4, 0.8, 0.1, 2)))
        self.sfx['clear'] = S(_cat(*[_sweep(0.1, 440 * 2 ** (n / 12), 440 * 2 ** (n / 12), 'tri', 0.4, 1.0)
                                     for n in (0, 4, 7, 12, 7, 12, 16)]))
        self.sfx['gameover'] = S(_cat(*[_sweep(0.28, 330 * 2 ** (n / 12), 300 * 2 ** (n / 12), 'saw', 0.4, 1.2)
                                        for n in (0, -2, -5, -9, -14)]))

    def _music_job(self):
        try:
            self._mdata = _compose_music()
        except Exception as ex:                       # noqa
            print('[music failed]', ex)

    def play(self, name, vol=1.0, gap=0.0):
        if not self.ok or self.muted:
            return
        s = self.sfx.get(name)
        if s is None:
            return
        now = time.perf_counter()
        if gap and now - self.last.get(name, 0.0) < gap:
            return
        self.last[name] = now
        if isinstance(s, list):
            s = random.choice(s)
        ch = s.play()
        if ch is not None:
            ch.set_volume(clamp(vol * self.sfx_vol * self.duck, 0, 1))

    def play_idx(self, name, idx, vol=1.0):
        if not self.ok or self.muted:
            return
        lst = self.sfx.get(name)
        if not lst:
            return
        ch = lst[int(clamp(idx, 0, len(lst) - 1))].play()
        if ch is not None:
            ch.set_volume(clamp(vol * self.sfx_vol * self.duck, 0, 1))

    def update(self, dt, targets):
        if not self.ok:
            return
        if self._mdata is not None and not self.layers:
            try:
                for i, arr in enumerate(self._mdata):
                    raw = arr
                    if self.channels == 2:
                        raw = array.array('h', [x for v in arr for x in (v, v)])
                    snd = pygame.mixer.Sound(buffer=raw.tobytes())
                    ch = pygame.mixer.Channel(i)
                    ch.set_volume(0.0)
                    ch.play(snd, loops=-1)
                    ch.pause()
                    self.layers.append((snd, ch))
                pygame.mixer.unpause()          # start every layer on the same sample
            except Exception as ex:               # noqa
                print('[music start failed]', ex)
                self.layers = [None]
            self._mdata = None
        k = min(1.0, dt * 1.8)
        for i, item in enumerate(self.layers):
            if item is None:
                continue
            t = 0.0 if self.muted else targets[i]
            self.vol[i] += (t - self.vol[i]) * k
            item[1].set_volume(clamp(self.vol[i] * self.music_vol, 0, 1))

    def set_levels(self, master, music, sfx):
        self.music_vol = master / 100.0 * music / 100.0 * 0.8
        self.sfx_vol = master / 100.0 * sfx / 100.0

    def set_mute(self, m):
        if m != self.muted:
            self.muted = m
            if m:
                self.vol = [0.0] * 4
                for i in range(4):
                    try:
                        pygame.mixer.Channel(i).set_volume(0.0)
                    except Exception:                 # noqa
                        pass

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted and self.ok:
            for i in range(4):
                try:
                    pygame.mixer.Channel(i).set_volume(0.0)
                except Exception:                     # noqa
                    pass
            self.vol = [0.0] * 4


# ------------------------------------------------------------------------------
# 2b. SETTINGS: schema, graphics presets, key bindings, persistence
# ------------------------------------------------------------------------------
CFG = {}                         # live settings; shared with module-level helpers (glow, text ...)

PARTICLE_CAPS = (120, 400, 800, 1300, 2400)
PARTICLE_DENS = (0.25, 0.5, 0.8, 1.0, 1.4)
GRID_SPACING = (0, 80, 40, 40, 20)
BLOOM_SIZES = {1: (128, 72), 2: (192, 108), 3: (320, 180), 4: (640, 360)}
STAR_COUNTS = (0, 60, 150, 280)
LEVELS5 = ['OFF', 'LOW', 'MEDIUM', 'HIGH', 'ULTRA']
PRESET_NAMES = ['POTATO', 'LOW', 'MEDIUM', 'HIGH', 'ULTRA', 'CUSTOM']
PRESET_KEYS = ('bloom', 'bloom_amt', 'aberration', 'grain', 'scanlines', 'vignette', 'glow', 'particles',
               'grid', 'nebula', 'stars', 'trails', 'zoom')
GFX_PRESETS = {
    'POTATO': dict(bloom=0, bloom_amt=100, aberration=0, grain=False, scanlines=False, vignette=False, glow=0,
                   particles=0, grid=1, nebula=False, stars=1, trails=False, zoom=False),
    'LOW': dict(bloom=1, bloom_amt=100, aberration=0, grain=False, scanlines=False, vignette=True, glow=1,
                particles=1, grid=2, nebula=False, stars=2, trails=True, zoom=False),
    'MEDIUM': dict(bloom=2, bloom_amt=100, aberration=1, grain=False, scanlines=True, vignette=True, glow=1,
                   particles=2, grid=2, nebula=True, stars=2, trails=True, zoom=True),
    'HIGH': dict(bloom=3, bloom_amt=100, aberration=2, grain=True, scanlines=True, vignette=True, glow=1,
                 particles=3, grid=3, nebula=True, stars=2, trails=True, zoom=True),
    'ULTRA': dict(bloom=4, bloom_amt=120, aberration=2, grain=True, scanlines=True, vignette=True, glow=2,
                  particles=4, grid=4, nebula=True, stars=3, trails=True, zoom=True),
}
# order in which auto-performance trims effects (first still-reducible entry wins)
LADDER = [('grain', False), ('aberration', 0), ('bloom', 2), ('grid', 2), ('particles', 2), ('glow', 1),
          ('scanlines', False), ('bloom', 1), ('grid', 1), ('particles', 1), ('nebula', False),
          ('zoom', False), ('trails', False), ('vignette', False), ('bloom', 0), ('particles', 0), ('glow', 0)]

TABS = ['GRAPHICS', 'AUDIO', 'GAMEPLAY', 'CONTROLS']
ACTIONS = ['up', 'down', 'left', 'right', 'fire', 'dash', 'bomb', 'pause']
ACTION_LABEL = {'up': 'MOVE UP', 'down': 'MOVE DOWN', 'left': 'MOVE LEFT', 'right': 'MOVE RIGHT',
                'fire': 'FIRE', 'dash': 'DASH', 'bomb': 'BOMB', 'pause': 'PAUSE'}
BIND_DEFAULTS = {'up': [pygame.K_w, pygame.K_UP], 'down': [pygame.K_s, pygame.K_DOWN],
                 'left': [pygame.K_a, pygame.K_LEFT], 'right': [pygame.K_d, pygame.K_RIGHT],
                 'fire': [-1, None], 'dash': [pygame.K_SPACE, None], 'bomb': [-3, pygame.K_LSHIFT],
                 'pause': [pygame.K_ESCAPE, pygame.K_p]}
RESERVED_KEYS = (pygame.K_F11, pygame.K_F3, pygame.K_m, pygame.K_f)
CROSSHAIRS = ['RING', 'CROSS', 'DOT', 'BRACKETS']
CROSS_COLORS = ['AUTO', 'WHITE', 'RED', 'GREEN', 'YELLOW']
CROSS_RGB = {1: (255, 255, 255), 2: (255, 80, 90), 3: (90, 255, 140), 4: (255, 230, 90)}
DIFFICULTY = [('EASY', 0.8, 0.8, 1), ('NORMAL', 1.0, 1.0, 0), ('HARD', 1.25, 1.3, 0)]   # name, spawn budget, boss hp, bonus hull


def key_label(code):
    if code is None:
        return '---'
    if code < 0:
        return {-1: 'MOUSE LEFT', -2: 'MOUSE MIDDLE', -3: 'MOUSE RIGHT'}.get(code, 'MOUSE %d' % -code)
    try:
        n = pygame.key.name(code).upper()
    except Exception:                                     # noqa
        n = ''
    return n or 'KEY %d' % code


ROWS = []


def _row(tab, key, label, kind, spec=None, default=None, desc=''):
    ROWS.append(dict(tab=tab, key=key, label=label, kind=kind, spec=spec, default=default, desc=desc))


def _hdr(tab, text):
    _row(tab, None, text, 'header')


G = 'GRAPHICS'
_row(G, 'preset', 'QUALITY PRESET', 'choice', PRESET_NAMES, 3,
     'One-click quality. POTATO runs on almost anything, ULTRA is for strong GPUs. Changing any option below switches to CUSTOM.')
_row(G, 'auto_perf', 'AUTO PERFORMANCE', 'toggle', None, True,
     'When ON the game trims effects by itself if the frame rate stays below your target. Turn OFF to keep your settings fixed.')
_row(G, 'auto_fps', 'AUTO-LOWER BELOW FPS', 'slider', (24, 58, 2, ''), 44,
     'Frame rate that triggers automatic quality reduction (only used when AUTO PERFORMANCE is ON).')
_row(G, 'fps_cap', 'FRAME RATE CAP', 'choice', ['30 FPS', '60 FPS'], 1,
     'Caps rendering speed. 30 FPS halves the drawing work on slow machines; game speed is unchanged.')
_hdr(G, 'POST-PROCESSING')
_row(G, 'bloom', 'BLOOM / GLOW', 'choice', LEVELS5, 3, 'Soft light bleed around bright objects. The single biggest visual (and performance) setting.')
_row(G, 'bloom_amt', 'BLOOM INTENSITY', 'slider', (40, 200, 10, '%'), 100, 'How strong the bloom glow is.')
_row(G, 'aberration', 'CHROMATIC ABERRATION', 'choice', ['OFF', 'LOW', 'NORMAL', 'HIGH'], 2, 'Colour-fringe flash when you are hit or bombs go off.')
_row(G, 'grain', 'FILM GRAIN PULSES', 'toggle', None, True, 'Static burst on big impacts.')
_row(G, 'scanlines', 'CRT SCANLINES', 'toggle', None, True, 'Retro scanline overlay.')
_row(G, 'vignette', 'VIGNETTE', 'toggle', None, True, 'Darkens the screen edges.')
_hdr(G, 'WORLD')
_row(G, 'glow', 'SPRITE GLOW', 'choice', ['OFF', 'NORMAL', 'STRONG'], 1, 'Halo sprites around bullets, pickups and your ship. OFF is a big saving on weak CPUs.')
_row(G, 'particles', 'PARTICLES', 'choice', ['MINIMAL', 'LOW', 'MEDIUM', 'HIGH', 'ULTRA'], 3, 'Amount of sparks and debris (also caps the maximum alive at once).')
_row(G, 'grid', 'WARPING GRID', 'choice', LEVELS5, 3, 'Background grid. LOW is sparse and cheap, ULTRA doubles the resolution with extra glow lines.')
_row(G, 'nebula', 'NEBULA BACKDROP', 'toggle', None, True, 'Soft coloured fog behind the grid.')
_row(G, 'stars', 'STARFIELD', 'choice', ['OFF', 'FEW', 'NORMAL', 'MANY'], 2, 'Parallax star density.')
_row(G, 'trails', 'TRAILS AND AFTERIMAGES', 'toggle', None, True, 'Bullet streaks and dash afterimages.')
_hdr(G, 'CAMERA')
_row(G, 'shake', 'SCREEN SHAKE', 'slider', (0, 100, 10, '%'), 100, 'Strength of camera shake.')
_row(G, 'zoom', 'CAMERA PUNCH', 'toggle', None, True, 'Quick zoom on bombs and boss kills.')
_row(G, 'hitstop', 'HIT-STOP', 'toggle', None, True, 'Brief freeze-frames on big hits and kills.')
_row(G, 'flash', 'SCREEN FLASH', 'slider', (0, 100, 10, '%'), 100, 'Brightness of full-screen white flashes.')
_row(G, None, 'RESET GRAPHICS', 'button', 'reset_gfx', None, 'Restore every graphics option to the HIGH preset.')
A = 'AUDIO'
_row(A, 'master', 'MASTER VOLUME', 'slider', (0, 100, 5, '%'), 100, 'Overall volume.')
_row(A, 'music', 'MUSIC VOLUME', 'slider', (0, 100, 5, '%'), 70, 'Volume of the adaptive soundtrack.')
_row(A, 'sfx', 'EFFECTS VOLUME', 'slider', (0, 100, 5, '%'), 80, 'Volume of weapons, explosions and UI sounds.')
_row(A, 'mute', 'MUTE ALL', 'toggle', None, False, 'Silences everything (hotkey: M).')
_row(A, None, 'RESET AUDIO', 'button', 'reset_audio', None, 'Restore default volumes.')
P = 'GAMEPLAY'
_row(P, 'difficulty', 'DIFFICULTY', 'choice', [d[0] for d in DIFFICULTY], 1, 'EASY: fewer enemies, weaker bosses, +1 hull. HARD: more enemies, tougher bosses. Applies to the next run.')
_row(P, 'autofire', 'AUTO-FIRE', 'toggle', None, False, 'Fire continuously without holding the fire button.')
_row(P, 'aim_line', 'LASER SIGHT', 'toggle', None, False, 'Draws a faint aiming line from your ship.')
_row(P, 'crosshair', 'CROSSHAIR STYLE', 'choice', CROSSHAIRS, 0, 'Shape of the aiming cursor.')
_row(P, 'cross_col', 'CROSSHAIR COLOUR', 'choice', CROSS_COLORS, 0, 'AUTO uses white in battle and the theme colour in menus.')
_row(P, 'dmg_numbers', 'SCORE / CRIT POP-UPS', 'toggle', None, True, 'Floating numbers when enemies die or you crit.')
_row(P, 'hints', 'TUTORIAL HINTS', 'toggle', None, True, 'Control reminders during the first wave.')
_row(P, 'show_fps', 'SHOW FPS COUNTER', 'toggle', None, False, 'Frame rate in the bottom-right corner.')
_hdr(P, 'ACCESSIBILITY')
_row(P, 'bullet_outline', 'ENEMY BULLET OUTLINES', 'toggle', None, False, 'White rings around hostile projectiles so they stand out against bright backgrounds.')
_row(P, 'reduce_flash', 'REDUCE FLASHING', 'toggle', None, False, 'Heavily tones down full-screen flashes, colour fringing and grain pulses.')
_hdr(P, 'SYSTEM')
_row(P, 'save', 'SAVE SETTINGS TO DISK', 'toggle', None, True, 'Stores settings, key bindings and your best score in neon_rift_settings.json next to the game. Turn OFF for a fully file-free session.')
_row(P, None, 'RESET GAMEPLAY OPTIONS', 'button', 'reset_game', None, 'Restore defaults for this page.')
_row(P, None, 'RESET EVERYTHING', 'button', 'reset_all', None, 'Restore all settings and controls to their defaults.')
C = 'CONTROLS'
_hdr(C, 'KEYBOARD AND MOUSE  -  ENTER TO REBIND, DEL TO CLEAR, LEFT/RIGHT FOR SLOT')
for _a in ACTIONS:
    _row(C, _a, ACTION_LABEL[_a], 'bind', _a, None, 'Press ENTER (or click a slot), then press the key or mouse button you want. Each action has two slots.')
_row(C, None, 'RESET CONTROLS', 'button', 'reset_controls', None, 'Restore the default key bindings.')
_hdr(C, 'GAMEPAD  (AUTO-DETECTED)')
_row(C, None, 'LEFT STICK MOVE    RIGHT STICK AIM + FIRE    A / RIGHT TRIGGER DASH    B / BUMPERS BOMB    START PAUSE', 'info')

DEFAULTS = {r['key']: r['default'] for r in ROWS if r['key'] and r['kind'] in ('choice', 'toggle', 'slider')}


def sanitize_cfg(raw):
    out = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return out
    for r in ROWS:
        k = r['key']
        if k not in DEFAULTS or k not in raw:
            continue
        v = raw[k]
        try:
            if r['kind'] == 'toggle':
                out[k] = bool(v)
            elif r['kind'] == 'choice':
                out[k] = int(clamp(int(v), 0, len(r['spec']) - 1))
            else:
                out[k] = int(clamp(int(v), r['spec'][0], r['spec'][1]))
        except Exception:                                 # noqa
            pass
    return out


def sanitize_binds(raw):
    out = {a: list(BIND_DEFAULTS[a]) for a in ACTIONS}
    if isinstance(raw, dict):
        for a in ACTIONS:
            v = raw.get(a)
            if isinstance(v, list) and len(v) == 2 and all(x is None or isinstance(x, int) for x in v):
                out[a] = list(v)
    return out


def detect_preset(cfg):
    for i, n in enumerate(PRESET_NAMES[:5]):
        if all(cfg[k] == v for k, v in GFX_PRESETS[n].items()):
            return i
    return 5


def apply_preset(cfg, name):
    for k, v in GFX_PRESETS[name].items():
        cfg[k] = v
    cfg['preset'] = PRESET_NAMES.index(name)


def settings_path():
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        base = os.getcwd()
    return os.path.join(base, 'neon_rift_settings.json')


def load_settings():
    try:
        with open(settings_path(), 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:                                     # noqa
        return {}


def save_settings(cfg, binds, hi):
    try:
        data = {'cfg': {k: cfg[k] for k in DEFAULTS}, 'binds': binds, 'hi': int(hi)}
        with open(settings_path(), 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=1)
        return True
    except Exception:                                     # noqa
        return False


# ------------------------------------------------------------------------------
# 3. RENDERING TOOLKIT (glow sprites, text, grid, backdrop, post-processing)
# ------------------------------------------------------------------------------
BLEND_ADD = pygame.BLEND_RGB_ADD
BLEND_MULT = pygame.BLEND_RGB_MULT
BLEND_SUB = pygame.BLEND_RGB_SUB

_glow_cache = {}


def _glow_surface(radius, color):
    d = radius * 2
    s = pygame.Surface((d, d))
    s.fill((0, 0, 0))
    for i in range(radius, 0, -1):
        t = 1.0 - i / radius
        k = t * t
        pygame.draw.circle(s, (int(color[0] * k), int(color[1] * k), int(color[2] * k)), (radius, radius), i)
    return s.convert()


def blit_glow(surf, x, y, radius, color, k=1.0):
    """Additive radial glow. radius/k are quantised so the cache stays small."""
    g = CFG.get('glow', 1)
    if g == 0:
        return
    if g == 2:
        radius = radius * 1.3
    radius = max(4, int(radius) // 2 * 2)
    q = int(clamp(k, 0.0, 1.0) * 8)
    if q <= 0:
        return
    key = (radius, color, q)
    s = _glow_cache.get(key)
    if s is None:
        s = _glow_surface(radius, mulc(color, q / 8.0))
        _glow_cache[key] = s
    surf.blit(s, (int(x) - radius, int(y) - radius), special_flags=BLEND_ADD)


_const_cache = {}


def fill_blend(dst, color, flag):
    """Surface.fill(special_flags=...) is slow in pygame; blitting a cached constant surface uses the fast SIMD path."""
    key = (dst.get_size(), color)
    s = _const_cache.get(key)
    if s is None:
        if len(_const_cache) > 48:
            _const_cache.clear()
        s = pygame.Surface(dst.get_size())
        s.fill(color)
        s = s.convert()
        _const_cache[key] = s
    dst.blit(s, (0, 0), special_flags=flag)


_fonts = {}
_text_cache = {}


def get_font(size):
    f = _fonts.get(size)
    if f is None:
        f = _fonts[size] = pygame.font.Font(None, size)
    return f


def glow_text(txt, size, color, glow=1.0):
    key = (txt, size, color, glow > 0)
    s = _text_cache.get(key)
    if s is None:
        if len(_text_cache) > 700:
            _text_cache.clear()
        base = get_font(size).render(txt, True, color)
        w, h = base.get_size()
        pad = max(10, size // 2) if glow > 0 else 0
        s = pygame.Surface((w + pad * 2, h + pad * 2))
        s.blit(base, (pad, pad))
        if glow > 0:
            gw, gh = s.get_size()
            div = 4 if size >= 70 else (3 if size >= 40 else 2)
            small = pygame.transform.smoothscale(s, (max(1, gw // div), max(1, gh // div)))
            bl = pygame.transform.smoothscale(small, (gw, gh))
            if size >= 40:
                tmp = bl.copy()
                bl.blit(tmp, (0, 0), special_flags=BLEND_ADD)
            s.blit(bl, (0, 0), special_flags=BLEND_ADD)
        s = s.convert()
        _text_cache[key] = s
    return s


def draw_text(surf, txt, size, color, x, y, anchor='center', k=1.0, glow=1.0):
    s = glow_text(txt, size, color, glow)
    if k < 0.98:
        t = s.copy()
        v = int(255 * clamp(k, 0.0, 1.0))
        t.fill((v, v, v), special_flags=BLEND_MULT)
        s = t
    r = s.get_rect()
    setattr(r, anchor, (int(x), int(y)))
    surf.blit(s, r, special_flags=BLEND_ADD)
    return r


def neon_poly(surf, pts, color, flash=False, fill=0.22, w=2):
    if flash:
        pygame.draw.polygon(surf, mixc(color, WHITE, 0.55), pts)
        pygame.draw.polygon(surf, WHITE, pts, w)
        return
    pygame.draw.polygon(surf, mulc(color, fill), pts)
    pygame.draw.polygon(surf, color, pts, w)


class Grid:
    """Spring-mass warping background grid (Geometry-Wars style). Resolution depends on the graphics setting."""

    def __init__(self, spacing=40):
        self.spacing = spacing
        self.cols = W // spacing + 1
        self.rows = H // spacing + 1
        self.sx = self.sy = float(spacing)
        n = self.cols * self.rows
        self.dx = [0.0] * n
        self.dy = [0.0] * n
        self.vx = [0.0] * n
        self.vy = [0.0] * n
        self.active = 0
        self.skip = False
        self.enabled = True
        self._f = 0
        self.sub = 2 if spacing <= 20 else 1            # sub-steps keep the wave speed constant at high resolution
        sc = 40.0 / spacing
        self.C = 0.13 * sc * sc / (self.sub * self.sub)
        self.K = 0.02 / (self.sub * self.sub)
        self.D = 0.955 ** (1.0 / self.sub)
        self.lim = spacing * 0.6
        self.ik = 0.6 / self.sub

    def impulse(self, x, y, radius, strength):
        """Radial push (strength>0) or pull (<0)."""
        if not self.enabled:
            return
        sx, sy, cols = self.sx, self.sy, self.cols
        c0 = max(1, int((x - radius) / sx))
        c1 = min(cols - 2, int((x + radius) / sx) + 1)
        r0 = max(1, int((y - radius) / sy))
        r1 = min(self.rows - 2, int((y + radius) / sy) + 1)
        r2 = radius * radius
        vx, vy = self.vx, self.vy
        st = strength * self.ik
        for r in range(r0, r1 + 1):
            py = r * sy - y
            base = r * cols
            for c in range(c0, c1 + 1):
                px = c * sx - x
                d2 = px * px + py * py
                if 0 < d2 < r2:
                    d = math.sqrt(d2)
                    f = st * (1.0 - d / radius) ** 2 / d
                    i = base + c
                    vx[i] += px * f
                    vy[i] += py * f
        self.active = 200

    def push(self, x, y, fx, fy, radius):
        if not self.enabled:
            return
        sx, sy, cols = self.sx, self.sy, self.cols
        c0 = max(1, int((x - radius) / sx))
        c1 = min(cols - 2, int((x + radius) / sx) + 1)
        r0 = max(1, int((y - radius) / sy))
        r1 = min(self.rows - 2, int((y + radius) / sy) + 1)
        vx, vy = self.vx, self.vy
        k = self.ik * 1.17
        for r in range(r0, r1 + 1):
            py = r * sy - y
            base = r * cols
            for c in range(c0, c1 + 1):
                px = c * sx - x
                d = hyp(px, py)
                if d < radius:
                    f = k * (1.0 - d / radius) ** 2
                    i = base + c
                    vx[i] += fx * f
                    vy[i] += fy * f
        if self.active < 120:
            self.active = 120

    def nudge(self, x, y, fx, fy):
        if not self.enabled:
            return
        c = int(x / self.sx + 0.5)
        r = int(y / self.sy + 0.5)
        if 1 <= c < self.cols - 1 and 1 <= r < self.rows - 1:
            i = r * self.cols + c
            k = 1.0 / self.sub
            self.vx[i] += fx * k
            self.vy[i] += fy * k
            if self.active < 90:
                self.active = 90

    def _step(self):
        cols, rows = self.cols, self.rows
        dx, dy, vx, vy = self.dx, self.dy, self.vx, self.vy
        K, C, D = self.K, self.C, self.D
        for r in range(1, rows - 1):
            b = r * cols
            for i in range(b + 1, b + cols - 1):
                vx[i] = (vx[i] + (dx[i - 1] + dx[i + 1] + dx[i - cols] + dx[i + cols] - 4.0 * dx[i]) * C
                         - K * dx[i]) * D
                vy[i] = (vy[i] + (dy[i - 1] + dy[i + 1] + dy[i - cols] + dy[i + cols] - 4.0 * dy[i]) * C
                         - K * dy[i]) * D
        lim = self.lim
        self.dx = [(s if -lim < (s := a + b) < lim else (lim if s > 0 else -lim)) for a, b in zip(dx, vx)]
        self.dy = [(s if -lim < (s := a + b) < lim else (lim if s > 0 else -lim)) for a, b in zip(dy, vy)]

    def update(self):
        if not self.enabled or self.active <= 0:
            return
        self.active -= 1
        if self.skip:
            self._f ^= 1
            if self._f:
                return
        for _ in range(self.sub):
            self._step()

    def draw(self, surf, color, hi_color, highlight=True, glow=False):
        cols, rows, sx, sy = self.cols, self.rows, self.sx, self.sy
        dx, dy = self.dx, self.dy
        every = max(1, 160 // self.spacing)
        dense = self.spacing <= 20
        minor = mulc(color, 0.2 if dense else 0.24)
        major = mulc(color, 0.58)
        halo = mulc(color, 0.2)
        rowpts = []
        i = 0
        for r in range(rows):
            y0 = r * sy
            rowpts.append([(c * sx + dx[i + c], y0 + dy[i + c]) for c in range(cols)])
            i += cols
        lines = pygame.draw.lines
        for r in range(rows):
            mj = (r % every == 0)
            if glow and mj:
                lines(surf, halo, False, rowpts[r], 5)
            lines(surf, major if mj else minor, False, rowpts[r], 2 if mj else 1)
        for c, col in enumerate(zip(*rowpts)):
            mj = (c % every == 0)
            if glow and mj:
                lines(surf, halo, False, col, 5)
            lines(surf, major if mj else minor, False, col, 2 if mj else 1)
        if highlight and self.active > 0:           # bright highlight where the grid is stressed
            n = 0
            cap = 420 if dense else 240
            for r in range(1, rows - 1):
                b = r * cols
                row, nxt = rowpts[r], rowpts[r + 1]
                for c in range(1, cols - 1):
                    i = b + c
                    m = abs(dx[i]) + abs(dy[i])
                    if m > 2.0 * self.spacing / 40.0:
                        f = clamp(m / (30.0 * self.spacing / 40.0), 0.0, 1.0)
                        col = mixc(minor, mixc(color, hi_color, f * 0.5), f)
                        col = mulc(col, 1.0 + 0.5 * f)
                        lines(surf, col, False, (row[c + 1], row[c], nxt[c]), 2)
                        n += 1
                if n > cap:
                    break


class Stars:
    def __init__(self):
        rnd = random.Random(7)
        self.s = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.choice((0.02, 0.05, 0.1)),
                   rnd.uniform(0, TAU), rnd.choice((1, 1, 2))) for _ in range(280)]

    def draw(self, surf, t, cx, cy, count=150):
        fill = surf.fill
        for x, y, f, ph, sz in self.s[:count]:
            px = (x - cx * f) % W
            py = (y - cy * f) % H
            b = 0.55 + 0.45 * sin(t * 1.7 + ph)
            v = min(255, int((70 + f * 1100) * b))
            fill((v, v, min(255, v + 40)), (px, py, sz, sz))


class Nebula:
    """Two soft procedural fog layers, pre-tinted. Palette changes cross-fade (no per-frame cost)."""
    NW, NH = W + 120, H + 80

    def __init__(self):
        self.a = self._layer(3, 72, 41, 0.55)
        self.b = self._layer(11, 110, 62, 0.45)
        self.cache = {}
        for pal in PALETTES:                      # pre-tint every palette once so tier changes are hitch-free
            self._get(pal['neb1'], pal['neb2'])
        self.surf = self._get(PALETTES[0]['neb1'], PALETTES[0]['neb2'])
        self.new = None
        self.fade = 0.0

    def _layer(self, seed, lw, lh, gain):
        rnd = random.Random(seed)
        waves = []
        for _ in range(7):
            a = rnd.uniform(0, TAU)
            k = rnd.uniform(0.07, 0.28) * 72.0 / lw
            waves.append((cos(a) * k, sin(a) * k, rnd.uniform(0, TAU), rnd.uniform(0.5, 1.0)))
        tot = sum(w[3] for w in waves)
        s = pygame.Surface((lw, lh))
        for y in range(lh):
            for x in range(lw):
                xx = x + 3.0 * sin(y * 0.21 + seed)
                yy = y + 3.0 * sin(x * 0.17 - seed)
                v = sum(a * sin(kx * xx + ky * yy + ph) for kx, ky, ph, a in waves) / tot
                t = clamp((v - 0.05) / 0.85, 0.0, 1.0)
                g = int(255 * gain * t ** 1.7)
                s.set_at((x, y), (g, g, g))
        return pygame.transform.smoothscale(s, (self.NW, self.NH)).convert()

    def _make(self, c1, c2):
        t = self.a.copy()
        t.fill(ci(c1), special_flags=BLEND_MULT)
        u = self.b.copy()
        u.fill(ci(c2), special_flags=BLEND_MULT)
        t.blit(u, (0, 0), special_flags=BLEND_ADD)
        t.fill((4, 5, 11), special_flags=BLEND_ADD)          # bake the background colour in
        return t

    def _get(self, c1, c2):
        key = (ci(c1), ci(c2))
        s = self.cache.get(key)
        if s is None:
            s = self.cache[key] = self._make(c1, c2)
        return s

    def start_fade(self, c1, c2):
        if self.new is not None:
            self.surf = self.new
        self.new = self._get(c1, c2)
        self.fade = 0.0

    def update(self, dt):
        if self.new is not None:
            self.fade += dt / 1.6
            if self.fade >= 1.0:
                self.surf, self.new = self.new, None

    def draw(self, surf, t, cx, cy):
        ox = clamp(-60 - (cx * 0.035) + sin(t * 0.07) * 24, -120, 0)
        oy = clamp(-40 - (cy * 0.035) + cos(t * 0.05) * 16, -80, 0)
        surf.blit(self.surf, (int(ox), int(oy)))
        if self.new is not None:
            self.new.set_alpha(int(255 * clamp(self.fade, 0.0, 1.0)))
            surf.blit(self.new, (int(ox), int(oy)))


class Renderer:
    """Scene surface -> bloom -> overlays -> chromatic aberration -> shake/zoom -> screen."""

    def __init__(self, screen):
        self.screen = screen
        self.scene = pygame.Surface((W, H)).convert()
        self.out = pygame.Surface((W, H)).convert()
        self.tmp = pygame.Surface((W, H)).convert()
        self.blooms = {}
        self.vig, self.scan, self.both = self._overlays()
        self.grains = self._grains()
        self.gi = 0

    def _overlays(self):
        lw, lh = 96, 54
        small = pygame.Surface((lw, lh))
        for y in range(lh):
            for x in range(lw):
                dx = (x + 0.5) / lw * 2 - 1
                dy = (y + 0.5) / lh * 2 - 1
                d = math.sqrt(dx * dx * 0.8 + dy * dy * 1.05)
                t = clamp((d - 0.55) / 0.75, 0.0, 1.0)
                v = 1.0 - 0.62 * t * t * (3 - 2 * t)
                g = int(255 * v)
                small.set_at((x, y), (g, g, g))
        vig = pygame.transform.smoothscale(small, (W, H)).convert()
        scan = pygame.Surface((W, H))
        scan.fill((255, 255, 255))
        for y in range(1, H, 3):
            pygame.draw.line(scan, (210, 212, 224), (0, y), (W, y))
        scan = scan.convert()
        both = vig.copy()
        both.blit(scan, (0, 0), special_flags=BLEND_MULT)
        return vig, scan, both

    def _grains(self):
        out = []
        gw, gh = 320, 180
        for _ in range(3):
            raw = os.urandom(gw * gh)
            rgb = b''.join(bytes((v, v, v)) for v in raw)
            s = pygame.image.frombuffer(rgb, (gw, gh), 'RGB').copy()
            s.fill((20, 20, 20), special_flags=BLEND_MULT)
            out.append(pygame.transform.scale(s, (W, H)).convert())
        return out

    def _bloom_bufs(self, lvl):
        b = self.blooms.get(lvl)
        if b is None:
            sw, sh = BLOOM_SIZES[lvl]
            mk = lambda sz: pygame.Surface(sz).convert()
            b = (mk((sw, sh)), mk((sw // 2, sh // 2)), mk((sw // 4, sh // 4)),
                 mk((sw, sh)), mk((sw // 2, sh // 2)), mk((W, H)), mk((W // 2, H // 2)))
            self.blooms[lvl] = b
        return b

    def bloom(self, lvl, amt=100, boost=1.0):
        a, b, c, ta, tb, full, mid = self._bloom_bufs(lvl)
        s = self.scene
        sm = pygame.transform.smoothscale
        if a.get_size() == mid.get_size():                  # ULTRA: work at half resolution, no extra shrink
            pygame.transform.scale(s, a.get_size(), a)
        else:
            pygame.transform.scale(s, mid.get_size(), mid)  # cheap 2:1 decimation ...
            sm(mid, a.get_size(), a)                        # ... then a proper filtered shrink
        fill_blend(a, (58, 58, 58), BLEND_SUB)
        ta.blit(a, (0, 0))
        a.blit(ta, (0, 0), special_flags=BLEND_ADD)
        if amt < 100:
            v = int(255 * amt / 100.0) // 8 * 8
            fill_blend(a, (v, v, v), BLEND_MULT)
        sm(a, b.get_size(), b)
        sm(b, c.get_size(), c)
        sm(c, tb.get_size(), tb)
        b.blit(tb, (0, 0), special_flags=BLEND_ADD)
        sm(b, ta.get_size(), ta)
        a.blit(ta, (0, 0), special_flags=BLEND_ADD)
        sm(a, mid.get_size(), mid)                          # blur is soft, so a 2x nearest upscale is invisible
        pygame.transform.scale(mid, (W, H), full)
        s.blit(full, (0, 0), special_flags=BLEND_ADD)
        extra = max(0.0, (amt - 100) / 100.0) + (boost - 1.0) * 1.5
        if extra > 0.05:
            v = int(255 * min(1.0, extra)) // 16 * 16
            fill_blend(full, (v, v, v), BLEND_MULT)
            s.blit(full, (0, 0), special_flags=BLEND_ADD)

    def present(self, game):
        s = self.scene
        c = game.cfg
        on = game.effects_on
        fk = game.fx_k
        if on and c['bloom'] > 0:
            self.bloom(c['bloom'], c['bloom_amt'], 1.0 + game.flash * 0.6 * fk)
        if on and c['grain'] and game.grain * fk > 0.3:
            self.gi = (self.gi + 1) % 3
            s.blit(self.grains[self.gi], (0, 0), special_flags=BLEND_ADD)
        vg, sc = c['vignette'] and on, c['scanlines'] and on
        if vg and sc:
            s.blit(self.both, (0, 0), special_flags=BLEND_MULT)
        elif vg:
            s.blit(self.vig, (0, 0), special_flags=BLEND_MULT)
        elif sc:
            s.blit(self.scan, (0, 0), special_flags=BLEND_MULT)
        src = s
        ab = game.aberr * (0.0, 0.5, 1.0, 1.5)[c['aberration']] * fk if on else 0.0
        if ab >= 1.0:
            off = int(ab)
            self.tmp.blit(s, (0, 0))
            fill_blend(self.tmp, (255, 0, 0), BLEND_MULT)
            self.out.blit(s, (0, 0))
            fill_blend(self.out, (0, 255, 255), BLEND_MULT)
            self.out.blit(self.tmp, (off, 0), special_flags=BLEND_ADD)
            src = self.out
        scr = self.screen
        ox, oy = game.shake_off
        z = game.zoom if (c['zoom'] and on) else 0.0
        if z > 0.003:
            sz = (int(W * (1 + z)), int(H * (1 + z)))
            zs = pygame.transform.scale(src, sz)
            scr.fill((0, 0, 0))
            scr.blit(zs, (-(sz[0] - W) // 2 + ox, -(sz[1] - H) // 2 + oy))
        elif ox or oy:
            scr.fill((0, 0, 0))
            scr.blit(src, (ox, oy))
        else:
            scr.blit(src, (0, 0))

# ------------------------------------------------------------------------------
# 4. EFFECTS (particles, rings, lightning, floating text) & SIMPLE ENTITIES
# ------------------------------------------------------------------------------
SHIP_PTS = ((19, 0), (-12, 12.5), (-5, 0), (-12, -12.5))


def ship_poly(x, y, ang, scale=1.0):
    c, s = cos(ang), sin(ang)
    return [(x + (px * c - py * s) * scale, y + (px * s + py * c) * scale) for px, py in SHIP_PTS]


class FX:
    def __init__(self):
        self.parts = []
        self.rings = []
        self.bolts = []
        self.floats = []
        self.ghosts = []
        self.flashes = []
        self.rails = []
        self.cap = 1300
        self.density = 1.0

    def clear(self):
        for l in (self.parts, self.rings, self.bolts, self.floats, self.ghosts, self.flashes, self.rails):
            del l[:]

    # ---- spawners -----------------------------------------------------------
    def add(self, x, y, vx, vy, life, size, col, drag=0.95, kind=0):
        if len(self.parts) < self.cap:
            self.parts.append([x, y, vx, vy, life, life, size, col[0], col[1], col[2], drag, kind])

    def burst(self, x, y, col, n, speed, life=0.6, size=2.0, kind=0, drag=0.94, ang=0.0, arc=TAU):
        n = min(int(n * self.density + 0.5), self.cap - len(self.parts))
        if n <= 0:
            return
        rnd = random.random
        parts = self.parts
        for _ in range(n):
            a = ang + (rnd() - 0.5) * arc
            sp = speed * (0.25 + rnd() * 0.75)
            l = life * (0.5 + rnd() * 0.7)
            parts.append([x, y, cos(a) * sp, sin(a) * sp, l, l, size, col[0], col[1], col[2], drag, kind])

    def ring(self, x, y, maxr, life, col, width=3, r0=4):
        self.rings.append([x, y, r0, maxr, life, life, col, width])

    def flash(self, x, y, radius, col, life=0.25):
        self.flashes.append([x, y, radius, life, life, col])

    def explosion(self, x, y, col, power=1.0):
        self.burst(x, y, col, int(14 + 22 * power), 250 * power ** 0.5 + 110, life=0.7, size=2.5)
        self.burst(x, y, WHITE, int(5 * power) + 3, 210, life=0.35, size=2)
        self.burst(x, y, col, int(4 * power) + 2, 90, life=0.9, size=4, kind=1, drag=0.92)
        self.ring(x, y, 55 + 50 * power, 0.45, col, 3)
        self.flash(x, y, int(38 + 46 * power), col, 0.28)

    def bolt(self, x0, y0, x1, y1, col, life=0.2, jag=13):
        d = hyp(x1 - x0, y1 - y0)
        n = max(3, int(d / 20))
        nx, ny = (-(y1 - y0) / (d + 1e-6), (x1 - x0) / (d + 1e-6))
        pts = [(x0, y0)]
        for i in range(1, n):
            t = i / n
            o = random.uniform(-jag, jag)
            pts.append((x0 + (x1 - x0) * t + nx * o, y0 + (y1 - y0) * t + ny * o))
        pts.append((x1, y1))
        self.bolts.append([pts, life, life, col])

    def rail(self, x0, y0, x1, y1, col):
        self.rails.append([x0, y0, x1, y1, 0.3, 0.3, col])

    def text(self, x, y, txt, col, size=26, life=0.9):
        if len(self.floats) < 26:
            self.floats.append([x, y, txt, col, life, life, size])

    def ghost(self, x, y, ang, life=0.3):
        self.ghosts.append([x, y, ang, life, life])

    # ---- update / draw ------------------------------------------------------
    def update(self, dt):
        p = self.parts
        i = 0
        n = len(p)
        while i < n:
            q = p[i]
            q[4] -= dt
            if q[4] <= 0:
                n -= 1
                p[i] = p[n]
                p.pop()
                continue
            d = q[10]
            q[2] *= d
            q[3] *= d
            q[0] += q[2] * dt
            q[1] += q[3] * dt
            i += 1
        for lst, idx in ((self.rings, 4), (self.bolts, 1), (self.ghosts, 3), (self.flashes, 3), (self.rails, 4)):
            if lst:
                for r in lst:
                    r[idx] -= dt
                lst[:] = [r for r in lst if r[idx] > 0]
        if self.floats:
            for f in self.floats:
                f[4] -= dt
                f[1] -= 42 * dt
            self.floats[:] = [f for f in self.floats if f[4] > 0]

    def draw(self, surf):
        for fl in self.flashes:
            blit_glow(surf, fl[0], fl[1], fl[2], fl[5], fl[3] / fl[4])
        line = pygame.draw.line
        circle = pygame.draw.circle
        for q in self.parts:
            f = q[4] / q[5]
            col = (int(q[7] * f), int(q[8] * f), int(q[9] * f))
            if q[11] == 0:
                x, y = q[0], q[1]
                line(surf, col, (x, y), (x - q[2] * 0.034, y - q[3] * 0.034), 2 if q[6] > 1.8 else 1)
            else:
                circle(surf, col, (q[0], q[1]), max(1, q[6] * (0.4 + 0.6 * f)))
        for r in self.rings:
            t = 1.0 - r[4] / r[5]
            rad = r[2] + (r[3] - r[2]) * ease_out_cubic(t)
            w = max(1, int(r[7] * (1.0 - t)))
            circle(surf, mulc(r[6], 1.0 - t * 0.75), (r[0], r[1]), max(2, rad), w)
        for b in self.bolts:
            f = b[1] / b[2]
            pygame.draw.lines(surf, mulc(b[3], 0.55 * f), False, b[0], 5)
            pygame.draw.lines(surf, mixc(b[3], WHITE, 0.6 * f), False, b[0], 2)
        for r in self.rails:
            f = r[4] / r[5]
            p0, p1 = (r[0], r[1]), (r[2], r[3])
            line(surf, mulc(r[6], 0.35 * f), p0, p1, int(26 * f) + 2)
            line(surf, mulc(r[6], 0.8 * f), p0, p1, int(12 * f) + 1)
            line(surf, mulc(WHITE, f), p0, p1, int(5 * f) + 1)
        for g in self.ghosts:
            f = g[3] / g[4]
            pts = ship_poly(g[0], g[1], g[2])
            pygame.draw.polygon(surf, mulc(C_PLAYER, 0.5 * f), pts, 2)

    def draw_floats(self, scr, ox=0, oy=0):
        for f in self.floats:
            k = clamp(f[4] / f[5] * 1.6, 0, 1)
            draw_text(scr, f[2], f[6], f[3], f[0] + ox, f[1] + oy, 'center', k, glow=0)


class Bullet:
    __slots__ = ('x', 'y', 'vx', 'vy', 'dmg', 'pierce', 'bounce', 'life', 'homing', 'hit', 'r', 'tgt', 'split')

    def __init__(self, x, y, vx, vy, dmg, pierce, bounce, homing, split=False):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.dmg = dmg
        self.pierce = pierce
        self.bounce = bounce
        self.homing = homing
        self.life = 1.6
        self.hit = set() if pierce > 0 else None
        self.r = 5
        self.tgt = None
        self.split = split


class EBullet:
    __slots__ = ('x', 'y', 'vx', 'vy', 'r', 'color', 'acc', 'turn')

    def __init__(self, x, y, vx, vy, r, color, acc=0.0, turn=0.0):
        self.x, self.y, self.vx, self.vy, self.r, self.color, self.acc, self.turn = x, y, vx, vy, r, color, acc, turn


class Shard:
    __slots__ = ('x', 'y', 'vx', 'vy', 'val', 'age', 'rot')

    def __init__(self, x, y, vx, vy, val=1):
        self.x, self.y, self.vx, self.vy, self.val = x, y, vx, vy, val
        self.age = 0.0
        self.rot = random.uniform(0, TAU)


class Shock:
    """Expanding shockwave.  dmg=None kills non-bosses outright (bomb)."""

    def __init__(self, x, y, speed, maxr, dmg=None, knock=0.0, clear=False, color=WHITE, boss_frac=0.0):
        self.x, self.y, self.r, self.speed, self.maxr = x, y, 10.0, speed, maxr
        self.dmg, self.knock, self.clear, self.color, self.boss_frac = dmg, knock, clear, color, boss_frac
        self.hit = set()


class Beam:
    """Telegraphed laser.  Warns for `warn` seconds, then burns for `dur`."""

    def __init__(self, x, y, ang, warn, dur, width=28, color=(255, 80, 120), omega=0.0):
        self.x, self.y, self.ang = x, y, ang
        self.warn, self.dur, self.width, self.color, self.omega = warn, dur, width, color, omega
        self.t = 0.0
        self.fired = False

    @property
    def active(self):
        return self.warn <= self.t < self.warn + self.dur

    @property
    def done(self):
        return self.t >= self.warn + self.dur

    def ends(self):
        return (self.x, self.y, self.x + cos(self.ang) * 1800, self.y + sin(self.ang) * 1800)

    def update(self, g, dt):
        self.t += dt
        self.ang += self.omega * dt
        if self.active:
            if not self.fired:
                self.fired = True
                g.shake_add(7)
                g.audio.play('rail', 0.5, 0.2)
            p = g.player
            if not p.dead:
                x0, y0, x1, y1 = self.ends()
                if seg_dist(p.x, p.y, x0, y0, x1, y1) < self.width * 0.5 + p.R * 0.6:
                    p.hurt(g, self.x, self.y)

    def draw(self, surf):
        x0, y0, x1, y1 = self.ends()
        if self.t < self.warn:
            k = self.t / self.warn
            flick = 0.5 + 0.5 * sin(self.t * 40)
            pygame.draw.line(surf, mulc(self.color, (0.25 + 0.5 * k) * (0.6 + 0.4 * flick)), (x0, y0), (x1, y1), 1 + int(2 * k))
        elif self.active:
            f = 1.0 - (self.t - self.warn) / self.dur
            w = int(self.width * (0.5 + 0.5 * f))
            pygame.draw.line(surf, mulc(self.color, 0.4), (x0, y0), (x1, y1), w + 14)
            pygame.draw.line(surf, self.color, (x0, y0), (x1, y1), w)
            pygame.draw.line(surf, WHITE, (x0, y0), (x1, y1), max(2, w // 3))
        else:
            return


class Mine:
    """Proximity mine dropped by the Rift Mines upgrade."""

    def __init__(self, x, y, dmg):
        self.x, self.y, self.dmg = x, y, dmg
        self.age = 0.0
        self.life = 14.0


class Spawn:
    """Warning marker that becomes an enemy."""

    def __init__(self, kind, x, y, delay, kw):
        self.kind, self.x, self.y, self.t, self.delay, self.kw = kind, x, y, delay, delay, kw


# ------------------------------------------------------------------------------
# 5. ENEMIES
# ------------------------------------------------------------------------------
class Enemy:
    kind = 'enemy'
    is_boss = False
    contact = True
    separate = True

    def __init__(self, x, y, r, hp, color, score, shards, speed):
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.r = r
        self.hp = self.maxhp = float(hp)
        self.color = color
        self.score = score
        self.shards = shards
        self.speed = speed
        self.age = 0.0
        self.flash = 0.0
        self.dead = False
        self.shielded = False
        self.invuln = False
        self.spawn_t = 0.3
        self.blade_cd = 0.0
        self.rot = random.uniform(0, TAU)
        self.spin = random.choice((-1, 1)) * random.uniform(0.8, 2.0)
        self.big = False
        self.slow = 0.0          # cryo: seconds left / speed factor
        self.slow_f = 1.0
        self.burn_t = 0.0        # burn: seconds left / damage per second
        self.burn_dps = 0.0
        self.dmg_mult = 1.0      # >1 while vulnerable (e.g. stunned rammer)
        self.ghost = False       # untargetable (phantom mid-blink)

    # ---- helpers ----
    def base(self, dt):
        self.age += dt
        if self.spawn_t > 0:
            self.spawn_t -= dt
        if self.flash > 0:
            self.flash -= dt
        if self.blade_cd > 0:
            self.blade_cd -= dt
        self.rot += self.spin * dt

    def sc(self):
        return ease_out_back(self.age / 0.32) if self.age < 0.32 else 1.0

    def move(self, dt):
        self.x += self.vx * dt
        self.y += self.vy * dt
        m = self.r * 0.4
        if self.x < ARENA.left + m:
            self.x = ARENA.left + m
            self.vx = abs(self.vx)
        elif self.x > ARENA.right - m:
            self.x = ARENA.right - m
            self.vx = -abs(self.vx)
        if self.y < ARENA.top + m:
            self.y = ARENA.top + m
            self.vy = abs(self.vy)
        elif self.y > ARENA.bottom - m:
            self.y = ARENA.bottom - m
            self.vy = -abs(self.vy)

    def steer(self, g, dt, tx, ty, speed, accel=3.0, wobble=0.0):
        a = atan2(ty - self.y, tx - self.x) + (sin(self.age * 2.1 + self.rot) * wobble if wobble else 0.0)
        k = min(1.0, accel * dt)
        self.vx += (cos(a) * speed - self.vx) * k
        self.vy += (sin(a) * speed - self.vy) * k

    def col(self):
        return WHITE if self.flash > 0 else self.color

    def update(self, g, dt):
        self.base(dt)

    def draw(self, surf, g):
        pass

    def on_death(self, g):
        pass

    def on_contact(self, g):
        pass


class Drifter(Enemy):
    kind = 'drifter'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 13, 1, C_DRIFTER, 10, 1, 95 + wave * 2.5)

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        self.steer(g, dt, g.player.x, g.player.y, self.speed, 2.5, 0.55)
        self.move(dt)

    def draw(self, surf, g):
        s = self.sc()
        pts = poly_pts(self.x, self.y, self.r * 1.15 * s, 4, self.rot)
        neon_poly(surf, pts, self.color, self.flash > 0)
        if self.flash <= 0:
            pygame.draw.polygon(surf, mulc(self.color, 0.7), poly_pts(self.x, self.y, self.r * 0.5 * s, 4, -self.rot * 1.5), 1)


class Seeker(Enemy):
    kind = 'seeker'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 12, 2, C_SEEKER, 25, 2, 215 + wave * 3)
        self.ang = random.uniform(0, TAU)
        self.turn = 2.4 + wave * 0.03

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        d = ang_diff(self.ang, atan2(p.y - self.y, p.x - self.x))
        self.ang += clamp(d, -self.turn * dt, self.turn * dt)
        sp = self.speed * min(1.0, 0.35 + self.age * 0.8)
        self.vx = cos(self.ang) * sp
        self.vy = sin(self.ang) * sp
        self.move(dt)
        if random.random() < 0.5:
            g.fx.add(self.x - cos(self.ang) * 9, self.y - sin(self.ang) * 9, random.uniform(-20, 20),
                     random.uniform(-20, 20), 0.28, 3, self.color, 0.9, 1)

    def draw(self, surf, g):
        s = self.sc()
        a = self.ang
        r = self.r * 1.35 * s
        pts = [(self.x + cos(a) * r, self.y + sin(a) * r),
               (self.x + cos(a + 2.5) * r * 0.9, self.y + sin(a + 2.5) * r * 0.9),
               (self.x + cos(a + PI) * r * 0.35, self.y + sin(a + PI) * r * 0.35),
               (self.x + cos(a - 2.5) * r * 0.9, self.y + sin(a - 2.5) * r * 0.9)]
        neon_poly(surf, pts, self.color, self.flash > 0)


class Splitter(Enemy):
    kind = 'splitter'
    SIZES = {2: (27, 6, 90, 40, 4), 1: (17, 2, 140, 18, 1), 0: (10, 1, 190, 8, 0)}

    def __init__(self, x, y, wave, gen=2):
        r, hp, sp, sc, sh = self.SIZES[gen]
        super().__init__(x, y, r, hp + (wave // 6 if gen == 2 else 0), C_SPLITTER, sc, sh, sp + wave * 1.5)
        self.gen = gen
        self.wave = wave
        self.big = gen == 2

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        self.steer(g, dt, g.player.x, g.player.y, self.speed, 1.8, 0.3)
        self.move(dt)

    def draw(self, surf, g):
        s = self.sc()
        pts = poly_pts(self.x, self.y, self.r * s, 6, self.rot)
        neon_poly(surf, pts, self.color, self.flash > 0, 0.18, 2 if self.gen < 2 else 3)
        if self.flash <= 0:
            pygame.draw.polygon(surf, mulc(self.color, 0.65), poly_pts(self.x, self.y, self.r * 0.55 * s, 3, -self.rot * 1.3), 1)

    def on_death(self, g):
        if self.gen > 0:
            for i in range(2):
                a = random.uniform(0, TAU)
                c = Splitter(self.x + cos(a) * self.r * 0.5, self.y + sin(a) * self.r * 0.5, self.wave, self.gen - 1)
                c.vx, c.vy = cos(a) * 300, sin(a) * 300
                c.spawn_t = 0.0
                c.age = 0.2
                g.new_enemies.append(c)


class Turret(Enemy):
    kind = 'turret'
    separate = False

    def __init__(self, x, y, wave):
        super().__init__(x, y, 21, 7 + wave * 0.6, C_TURRET, 60, 5, 0)
        self.wave = wave
        self.pat = random.choice(('aim', 'ring', 'spiral'))
        self.t = random.uniform(0.5, 1.5)
        self.phase_t = 0.0
        self.arm = random.uniform(0, TAU)
        self.resting = True
        self.aimang = 0.0
        self.charge = 0.0

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        self.aimang = atan2(p.y - self.y, p.x - self.x)
        self.t -= dt
        if self.resting:
            self.charge = clamp(1.0 - self.t / 1.0, 0, 1)
            if self.t <= 0:
                self.resting = False
                self.phase_t = 2.2 if self.pat == 'spiral' else 3.0
                self.t = 0.0
                self.pat = random.choice(('aim', 'ring', 'spiral') if self.wave >= 6 else ('aim', 'ring'))
        else:
            self.charge = 1.0
            self.phase_t -= dt
            sp = 245 + self.wave * 2
            if self.t <= 0:
                if self.pat == 'aim':
                    self.t = 0.85
                    for i in (-1, 0, 1):
                        g.ebullet(self.x, self.y, self.aimang + i * 0.2, sp + 40, 5, C_TURRET)
                elif self.pat == 'ring':
                    self.t = 1.2
                    n = 12 + min(8, self.wave // 3)
                    off = random.random() * TAU
                    for i in range(n):
                        g.ebullet(self.x, self.y, off + i * TAU / n, sp - 25, 5, C_TURRET)
                else:
                    self.t = 0.075
                    self.arm += 0.5
                    for k in (0, PI):
                        g.ebullet(self.x, self.y, self.arm + k, sp - 20, 5, C_TURRET)
                g.audio.play('ebullet', 0.35, 0.08)
            if self.phase_t <= 0:
                self.resting = True
                self.t = 1.4
        self.vx = self.vy = 0.0

    def draw(self, surf, g):
        s = self.sc()
        pts = poly_pts(self.x, self.y, self.r * s, 8, PI / 8)
        neon_poly(surf, pts, self.color, self.flash > 0, 0.16, 3)
        if self.flash <= 0:
            a = self.aimang
            pygame.draw.line(surf, mulc(self.color, 0.9), (self.x, self.y),
                             (self.x + cos(a) * self.r * 1.5, self.y + sin(a) * self.r * 1.5), 4)
            if self.charge > 0:
                pygame.draw.circle(surf, mulc(WHITE, self.charge), (self.x, self.y), max(2, self.r * 0.38 * self.charge))
            pygame.draw.circle(surf, self.color, (self.x, self.y), int(self.r * 0.45), 2)


class Shielder(Enemy):
    kind = 'shielder'
    AURA = 125

    def __init__(self, x, y, wave):
        super().__init__(x, y, 19, 7 + wave * 0.4, C_SHIELDER, 70, 4, 105)
        self.dirn = random.choice((-1, 1))

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        dx, dy = self.x - p.x, self.y - p.y
        d = hyp(dx, dy) + 1e-6
        want = 290
        tx, ty = -dy / d * self.dirn, dx / d * self.dirn
        rad = clamp((want - d) / 120.0, -1, 1)
        vx = (tx * 0.7 + dx / d * rad) * self.speed
        vy = (ty * 0.7 + dy / d * rad) * self.speed
        k = min(1.0, 2.0 * dt)
        self.vx += (vx - self.vx) * k
        self.vy += (vy - self.vy) * k
        self.move(dt)

    def draw(self, surf, g):
        s = self.sc()
        t = g.t
        pts = poly_pts(self.x, self.y, self.r * s, 6, self.rot * 0.5)
        neon_poly(surf, pts, self.color, self.flash > 0, 0.2, 3)
        if self.flash <= 0:
            pygame.draw.polygon(surf, mulc(self.color, 0.7), poly_pts(self.x, self.y, self.r * 0.5 * s, 3, -self.rot), 2)
        if self.spawn_t <= 0:
            rect = pygame.Rect(0, 0, self.AURA * 2, self.AURA * 2)
            rect.center = (self.x, self.y)
            col = mulc(self.color, 0.45 + 0.15 * sin(t * 4))
            for k in range(6):
                a0 = self.rot * 0.6 + k * PI / 3
                pygame.draw.arc(surf, col, rect, a0, a0 + 0.62, 2)


class SnakeSeg(Enemy):
    kind = 'snake'
    separate = False

    def __init__(self, x, y, wave, idx, head=False):
        super().__init__(x, y, 14 if head else 11, 5 if head else 2.2, C_SNAKE, 30 if head else 12, 3 if head else 1, 150 + wave * 3)
        self.prev = None
        self.next = None
        self.idx = idx
        self.ang = random.uniform(0, TAU)
        self.wave = wave
        self.turn = 1.7

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0 and self.prev is None and self.age < 0.01:
            pass
        if self.prev is None:                                  # head AI
            self.r = 14
            p = g.player
            tgt = atan2(p.y - self.y, p.x - self.x) + sin(self.age * 1.5) * 0.9
            self.ang += clamp(ang_diff(self.ang, tgt), -self.turn * dt, self.turn * dt)
            sp = self.speed * min(1.0, 0.3 + self.age)
            self.vx, self.vy = cos(self.ang) * sp, sin(self.ang) * sp
            self.x += self.vx * dt
            self.y += self.vy * dt
            if not ARENA.collidepoint(self.x, self.y) or self.x < ARENA.left + 12 or self.x > ARENA.right - 12 \
                    or self.y < ARENA.top + 12 or self.y > ARENA.bottom - 12:
                self.x = clamp(self.x, ARENA.left + 12, ARENA.right - 12)
                self.y = clamp(self.y, ARENA.top + 12, ARENA.bottom - 12)
                self.ang = atan2(H / 2 - self.y, W / 2 - self.x) + random.uniform(-0.6, 0.6)
        else:
            self.r = 11
            q = self.prev
            dx, dy = q.x - self.x, q.y - self.y
            d = hyp(dx, dy)
            gap = 20
            if d > gap:
                step = min(d - gap, 760 * dt)
                self.x += dx / d * step
                self.y += dy / d * step
                self.ang = atan2(dy, dx)

    def draw(self, surf, g):
        s = self.sc()
        head = self.prev is None
        k = clamp(1.0 - self.idx * 0.04, 0.35, 1.0)
        col = WHITE if self.flash > 0 else mulc(self.color, 0.5 + 0.5 * k)
        r = self.r * s
        pygame.draw.circle(surf, mulc(col, 0.22), (self.x, self.y), r)
        pygame.draw.circle(surf, col, (self.x, self.y), r, 2)
        if head and self.flash <= 0:
            for sgn in (-1, 1):
                ex = self.x + cos(self.ang + sgn * 0.7) * r * 0.55
                ey = self.y + sin(self.ang + sgn * 0.7) * r * 0.55
                pygame.draw.circle(surf, WHITE, (ex, ey), 3)

    def on_death(self, g):
        if self.next is not None:
            self.next.prev = self.prev
        if self.prev is not None:
            self.prev.next = self.next
        self.prev = self.next = None


def make_snake(x, y, wave):
    n = min(18, 7 + wave // 2)
    a = atan2(H / 2 - y, W / 2 - x)
    segs = []
    for i in range(n):
        s = SnakeSeg(x - cos(a) * i * 20, y - sin(a) * i * 20, wave, i, head=(i == 0))
        s.ang = a
        segs.append(s)
    for i in range(1, n):
        segs[i].prev = segs[i - 1]
        segs[i - 1].next = segs[i]
    return segs


class Bomber(Enemy):
    kind = 'bomber'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 15, 3, C_BOMBER, 35, 3, 125 + wave * 2)
        self.fuse = -1.0
        self.done = False

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        d = hyp(p.x - self.x, p.y - self.y)
        if self.fuse < 0:
            self.steer(g, dt, p.x, p.y, self.speed, 2.2, 0.2)
            if d < 175:
                self.fuse = 0.85
        else:
            self.fuse -= dt
            self.steer(g, dt, p.x, p.y, self.speed * 0.55, 2.0)
            if self.fuse <= 0:
                self.explode(g, 16, 205)
        self.move(dt)

    def explode(self, g, n, speed):
        if self.done:
            return
        self.done = True
        off = random.random() * TAU
        for i in range(n):
            g.ebullet(self.x, self.y, off + i * TAU / n, speed, 5, C_BOMBER)
        g.fx.ring(self.x, self.y, 170, 0.5, C_BOMBER, 4)
        g.kill_enemy(self, silent=True)

    def on_death(self, g):
        if not self.done:
            self.done = True
            off = random.random() * TAU
            for i in range(9):
                g.ebullet(self.x, self.y, off + i * TAU / 9, 170, 5, C_BOMBER)

    def on_contact(self, g):
        self.explode(g, 14, 190)

    def draw(self, surf, g):
        s = self.sc()
        fusing = self.fuse >= 0
        blink = fusing and int(g.t * (10 + (1 - self.fuse) * 14)) % 2 == 0
        pts = poly_pts(self.x, self.y, self.r * s, 8, self.rot)
        neon_poly(surf, pts, WHITE if blink else self.col(), self.flash > 0 and not blink, 0.2, 2)
        pygame.draw.circle(surf, mulc(C_BOMBER, 0.6 + 0.4 * sin(g.t * 8)), (self.x, self.y), max(2, self.r * 0.38 * s))
        if fusing:
            pygame.draw.circle(surf, mulc(C_BOMBER, 0.5), (self.x, self.y), int(170 * (self.fuse / 0.85)) + 10, 1)


class HydraSat(Enemy):
    kind = 'sat'
    separate = False

    def __init__(self, owner, slot, n, hp):
        super().__init__(owner.x, owner.y, 19, hp, owner.color, 150, 3, 0)
        self.owner, self.slot, self.n = owner, slot, n
        self.fire = random.uniform(0.6, 1.8)
        self.spawn_t = 0.0

    def update(self, g, dt):
        self.base(dt)
        o = self.owner
        if o.dead:
            return
        a = o.orb + self.slot * TAU / self.n
        rad = 150 + 12 * sin(g.t * 2 + self.slot)
        self.x, self.y = o.x + cos(a) * rad, o.y + sin(a) * rad
        if o.entr > 0:
            return
        self.fire -= dt
        if self.fire <= 0:
            self.fire = random.uniform(1.3, 2.0) - 0.15 * o.phase
            p = g.player
            base = atan2(p.y - self.y, p.x - self.x)
            for i in (-1, 0, 1) if o.phase > 0 else (0,):
                g.ebullet(self.x, self.y, base + i * 0.2, 285, 5, o.color)
            g.audio.play('ebullet', 0.35, 0.08)

    def draw(self, surf, g):
        o = self.owner
        pygame.draw.line(surf, mulc(self.color, 0.25), (o.x, o.y), (self.x, self.y), 1)
        neon_poly(surf, poly_pts(self.x, self.y, self.r, 6, g.t * 1.5), self.color, self.flash > 0, 0.25, 3)
        pygame.draw.circle(surf, mulc(WHITE, 0.6), (self.x, self.y), 4)


# ------------------------------------------------------------------------------
# 6. BOSSES
# ------------------------------------------------------------------------------
class Boss(Enemy):
    is_boss = True
    separate = False
    NAMES = {'warden': 'THE WARDEN', 'hydra': 'HYDRA CORE', 'archon': 'ARCHON PRISM',
             'singularity': 'THE SINGULARITY', 'leviathan': 'LEVIATHAN'}
    COLORS = {'warden': (255, 60, 90), 'hydra': (80, 255, 140), 'archon': (190, 110, 255),
              'singularity': (140, 100, 255), 'leviathan': (255, 140, 50)}
    ATK = {
        'warden': (('spiral', 'aimed', 'summon'), ('spiral', 'ring', 'aimed', 'summon'), ('spiral', 'ring', 'lunge', 'aimed')),
        'hydra': (('aimed', 'ring'), ('spiral', 'ring', 'seekers', 'aimed'), ('spiral', 'ring', 'seekers', 'aimed')),
        'archon': (('prism', 'burst', 'aimed'), ('prism', 'rain', 'burst', 'aimed'), ('sweep', 'rain', 'prism', 'burst')),
        'singularity': (('curve', 'debris', 'pull'), ('curve', 'debris', 'pull', 'lens'), ('curve', 'pull', 'lens', 'implode')),
        'leviathan': (('aimed', 'ring', 'spit'), ('aimed', 'ring', 'spit', 'dive'), ('aimed', 'spit', 'dive', 'ring')),
    }
    DUR = {'spiral': 3.2, 'aimed': 2.6, 'summon': 1.6, 'ring': 3.0, 'lunge': 2.3, 'seekers': 1.8,
           'prism': 2.8, 'burst': 2.4, 'rain': 3.6, 'sweep': 3.8, 'curve': 3.4, 'debris': 3.2, 'pull': 2.8,
           'lens': 3.8, 'implode': 3.4, 'spit': 2.6, 'dive': 2.4}

    def __init__(self, g, kind, wave):
        lvl = max(1, wave // 5)
        hp = 620 * (wave / 5.0) ** 1.25 * g.diff[1]
        r = {'hydra': 46, 'singularity': 52, 'leviathan': 42}.get(kind, 60)
        super().__init__(W / 2, -140, r, hp, self.COLORS[kind], 4000 * lvl, 0, 0)
        self.bkind = kind
        self.name = self.NAMES[kind]
        self.lvl = lvl
        self.wave = wave
        self.phase = 0
        self.entr = 2.8
        self.t = 0.0
        self.atk = None
        self.atk_t = 0.0
        self.rest = 1.0
        self.fire_t = 0.0
        self.arm = 0.0
        self.did = False
        self.last = None
        self.lt = 0.0
        self.ldir = 0.0
        self.orb = 0.0
        self.sats = []
        self.sats_spawned = False
        self.revived = False
        self.shield_up = False
        self.blink_t = 0.0
        self.bx = self.by = 0.0
        self.trans = 0.0
        self.big = True
        self.invuln = True
        self.spawn_t = 0.0
        self.spin = 0.6
        self.face = PI / 2
        self.px = self.py = 0.0
        self.segs = []
        if kind == 'leviathan':                       # armoured body that trails the head
            n = 15
            prev = self
            for i in range(n):
                sg = LevSeg(self, i + 1, n, W / 2, -140 - (i + 1) * 36)
                sg.prev = prev
                prev = sg
                self.segs.append(sg)
                g.new_enemies.append(sg)

    def enter_phase(self, g, ph):
        self.phase = ph
        self.atk = None
        self.rest = 1.6
        self.trans = 1.0
        g.ebullets_to_sparks()
        g.fx.ring(self.x, self.y, 420, 0.8, self.color, 5)
        g.fx.flash(self.x, self.y, 160, self.color, 0.5)
        g.grid.impulse(self.x, self.y, 380, 40)
        g.shake_add(16)
        g.audio.play('boom_big', 0.8)
        g.banner('PHASE %d' % (ph + 1), self.name, self.color, 1.6)

    def pick(self, g):
        opts = list(self.ATK[self.bkind][self.phase])
        if self.last in opts and len(opts) > 1:
            opts.remove(self.last)
        self.atk = random.choice(opts)
        self.last = self.atk
        self.atk_t = self.DUR[self.atk]
        self.fire_t = 0.3
        self.did = False
        self.lt = 0.0
        if self.bkind == 'archon' and random.random() < 0.65 and self.atk not in ('rain',):
            self.blink(g)

    def blink(self, g):
        g.fx.explosion(self.x, self.y, self.color, 1.2)
        self.blink_t = 0.55
        self.bx = random.uniform(ARENA.left + 160, ARENA.right - 160)
        self.by = random.uniform(ARENA.top + 120, ARENA.top + 300)
        g.audio.play('spawn', 0.6)

    def update(self, g, dt):
        self.base(dt)
        self.t += dt
        p = g.player
        if self.bkind == 'hydra':
            self.orb += dt * (0.9 + 0.35 * self.phase)
        if self.entr > 0:
            self.entr -= dt
            k = 1.0 - max(0.0, self.entr) / 2.8
            self.x = W / 2
            self.y = -140 + 340 * ease_out_cubic(k)
            self.invuln = True
            self.contact = False
            if self.entr <= 0:
                g.shake_add(14)
                g.fx.ring(self.x, self.y, 300, 0.7, self.color, 4)
            return
        self.contact = self.blink_t <= 0
        if self.bkind == 'hydra':
            if not self.sats_spawned:
                self.sats_spawned = True
                self.spawn_sats(g, 3, 0.17)
            self.sats = [s for s in self.sats if not s.dead]
            self.shield_up = bool(self.sats)
        self.invuln = self.shield_up or self.blink_t > 0 or self.trans > 0
        ratio = self.hp / self.maxhp
        ph = 0 if ratio > 0.66 else (1 if ratio > 0.33 else 2)
        if ph != self.phase:
            self.enter_phase(g, ph)
        if self.bkind == 'hydra' and not self.revived and ratio < 0.5:
            self.revived = True
            self.spawn_sats(g, 3, 0.1)
            self.shield_up = True
        if self.trans > 0:
            self.trans -= dt
        if self.blink_t > 0:
            self.blink_t -= dt
            if self.blink_t <= 0:
                self.x, self.y = self.bx, self.by
                g.fx.ring(self.x, self.y, 200, 0.5, self.color, 4)
                g.fx.flash(self.x, self.y, 100, self.color, 0.3)
            return
        # movement
        self.px, self.py = self.x, self.y
        if self.bkind == 'leviathan':
            self.lev_move(g, dt)
        elif not (self.atk == 'lunge' and self.lt > 0.85):
            if self.bkind == 'singularity':
                tx = W / 2 + sin(self.t * 0.3) * 230
                ty = 225 + cos(self.t * 0.25) * 45
            else:
                tx = W / 2 + sin(self.t * 0.42) * 330
                ty = 205 + cos(self.t * 0.31) * 60
            if self.bkind == 'archon' and self.atk is not None:
                tx, ty = self.x, self.y
            k = min(1.0, dt * 1.1)
            self.x += (tx - self.x) * k
            self.y += (ty - self.y) * k
        if self.bkind == 'singularity':
            self.gravity(g, dt, 2.3 if self.atk == 'pull' else (3.0 if (self.atk == 'implode' and self.lt < 1.6) else 1.0))
        if self.trans > 0:
            return
        if self.atk is None:
            self.rest -= dt
            if self.rest <= 0:
                self.pick(g)
        else:
            self.atk_t -= dt
            self.run(g, dt)
            if self.atk_t <= 0:
                self.atk = None
                self.rest = max(0.45, 1.0 - 0.22 * self.phase)

    def gravity(self, g, dt, mult):
        p = g.player
        if p.dead or p.dash_t > 0 or self.entr > 0:
            return
        dx, dy = self.x - p.x, self.y - p.y
        d = hyp(dx, dy) + 1e-6
        R = 580.0
        if d < R:
            f = (1.0 - d / R) * (1500 + 450 * self.phase) * mult * dt
            p.vx += dx / d * f
            p.vy += dy / d * f

    def lev_move(self, g, dt):
        sp = 190 + 55 * self.phase
        if self.atk == 'dive':
            if self.lt < 0.75:
                return                                  # coil up while telegraphing
            if self.lt < 1.85:
                self.x = clamp(self.x + cos(self.ldir) * 640 * dt, ARENA.left + 50, ARENA.right - 50)
                self.y = clamp(self.y + sin(self.ldir) * 640 * dt, ARENA.top + 50, ARENA.bottom - 50)
                g.fx.add(self.x, self.y, random.uniform(-60, 60), random.uniform(-60, 60), 0.4, 5, self.color, 0.9, 1)
                self.face = self.ldir
                return
        tx = W / 2 + sin(self.t * 0.5) * (W / 2 - 170)
        ty = H / 2 + sin(self.t * 0.83 + 1.3) * (H / 2 - 150)
        dx, dy = tx - self.x, ty - self.y
        d = hyp(dx, dy)
        if d > 1:
            st = min(d, sp * dt)
            self.x += dx / d * st
            self.y += dy / d * st
            a = atan2(dy, dx)
            self.face += clamp(ang_diff(self.face, a), -5 * dt, 5 * dt)

    def spawn_sats(self, g, n, hp_frac):
        for i in range(n):
            s = HydraSat(self, i, n, self.maxhp * hp_frac * 0.8)
            self.sats.append(s)
            g.new_enemies.append(s)

    def run(self, g, dt):
        a, ph, lvl, p = self.atk, self.phase, self.lvl, g.player
        self.fire_t -= dt
        col = self.color
        if a == 'spiral':
            if self.fire_t <= 0:
                self.fire_t = max(0.05, 0.088 - 0.009 * ph)
                arms = min(4, 2 + ph)
                self.arm += 0.33
                for i in range(arms):
                    g.ebullet(self.x, self.y, self.arm + i * TAU / arms, 205 + 12 * ph + 6 * lvl, 5, col)
                g.audio.play('ebullet', 0.3, 0.09)
        elif a == 'aimed':
            if self.fire_t <= 0:
                self.fire_t = 0.8 - 0.1 * ph
                n = 3 + 2 * ph
                base = atan2(p.y - self.y, p.x - self.x)
                for i in range(n):
                    g.ebullet(self.x, self.y, base + (i - (n - 1) / 2.0) * 0.16, 295 + 10 * lvl, 6, col)
                g.audio.play('ebullet', 0.5, 0.05)
        elif a == 'ring':
            if self.fire_t <= 0:
                self.fire_t = 1.0 - 0.1 * ph
                n = min(36, 16 + 4 * ph + 2 * lvl)
                off = random.random() * TAU
                for i in range(n):
                    g.ebullet(self.x, self.y, off + i * TAU / n, 185 + 8 * lvl, 5, col)
                g.fx.ring(self.x, self.y, 120, 0.4, col, 3)
                g.audio.play('ebullet', 0.5, 0.05)
        elif a == 'summon':
            if not self.did:
                self.did = True
                n = 4 + ph + lvl
                for i in range(n):
                    ang = i * TAU / n
                    g.add_spawn('seeker' if ph >= 1 and i % 2 else 'drifter', clamp(self.x + cos(ang) * 190, ARENA.left + 30, ARENA.right - 30),
                                clamp(self.y + sin(ang) * 190, ARENA.top + 30, ARENA.bottom - 30), 0.7)
        elif a == 'seekers':
            if not self.did:
                self.did = True
                for i in range(3 + lvl):
                    g.add_spawn('seeker', random.uniform(ARENA.left + 60, ARENA.right - 60), random.uniform(ARENA.top + 60, ARENA.bottom - 60), 0.8)
        elif a == 'lunge':
            self.lt += dt
            if self.lt < 0.85:
                self.ldir = atan2(p.y - self.y, p.x - self.x)
            elif self.lt < 1.4:
                self.x = clamp(self.x + cos(self.ldir) * 1000 * dt, ARENA.left + 60, ARENA.right - 60)
                self.y = clamp(self.y + sin(self.ldir) * 1000 * dt, ARENA.top + 60, ARENA.bottom - 60)
                g.fx.add(self.x, self.y, random.uniform(-60, 60), random.uniform(-60, 60), 0.4, 5, col, 0.9, 1)
            elif not self.did:
                self.did = True
                g.shake_add(14)
                for i in range(24):
                    g.ebullet(self.x, self.y, i * TAU / 24, 230, 5, col)
                g.fx.ring(self.x, self.y, 260, 0.5, col, 4)
                g.grid.impulse(self.x, self.y, 260, 30)
        elif a == 'prism':
            if not self.did:
                self.did = True
                base = atan2(p.y - self.y, p.x - self.x)
                n = 3 if ph == 0 else 5
                for i in range(n):
                    g.beams.append(Beam(self.x, self.y, base + (i - (n - 1) / 2.0) * 0.46, 1.1, 0.45, 26, col))
        elif a == 'sweep':
            if not self.did:
                self.did = True
                a0 = atan2(p.y - self.y, p.x - self.x)
                w = random.choice((-0.7, 0.7))
                g.beams.append(Beam(self.x, self.y, a0, 1.0, 2.5, 26, col, w))
                g.beams.append(Beam(self.x, self.y, a0 + PI, 1.0, 2.5, 26, col, w))
        elif a == 'burst':
            if self.fire_t <= 0:
                self.fire_t = 0.8
                n = 20 + 2 * lvl
                off = random.random() * TAU
                for i in range(n):
                    g.ebullet(self.x, self.y, off + i * TAU / n, 235, 5, col)
                g.fx.ring(self.x, self.y, 150, 0.4, col, 3)
                g.audio.play('ebullet', 0.5, 0.05)
        elif a == 'rain':
            if self.fire_t <= 0:
                self.fire_t = 0.95
                step = 62
                cols = int(ARENA.width // step)
                gap = random.randint(1, cols - 3)
                for c in range(cols + 1):
                    if gap <= c <= gap + 2:
                        continue
                    g.ebullet(ARENA.left + c * step + 10, ARENA.top + 6, 0, 150, 7, col, 85)
                g.audio.play('ebullet', 0.5, 0.05)

        elif a == 'curve':
            if self.fire_t <= 0:
                self.fire_t = max(0.06, 0.1 - 0.008 * ph)
                arms = 3 + ph
                self.arm += 0.37
                for i in range(arms):
                    g.ebullet(self.x, self.y, self.arm + i * TAU / arms, 185 + 8 * ph, 5, col, 0.0, 0.85 if i % 2 == 0 else -0.85)
                g.audio.play('ebullet', 0.3, 0.09)
        elif a == 'debris':
            if self.fire_t <= 0:
                self.fire_t = 0.95 - 0.08 * ph
                n = 12 + 2 * ph
                off = random.random() * TAU
                for i in range(n):
                    g.ebullet(self.x, self.y, off + i * TAU / n, 130, 8, col, 0.0, 0.55)
                g.fx.ring(self.x, self.y, 140, 0.5, col, 4)
                g.audio.play('ebullet', 0.5, 0.05)
        elif a == 'pull':
            if self.fire_t <= 0:
                self.fire_t = 0.7 - 0.08 * ph
                base = atan2(p.y - self.y, p.x - self.x)
                for i in (-1, 0, 1):
                    g.ebullet(self.x, self.y, base + i * 0.2, 280, 6, col)
                g.audio.play('ebullet', 0.5, 0.05)
            if random.random() < 0.7:
                ra = random.random() * TAU
                r0 = 330 + random.random() * 60
                g.fx.add(self.x + cos(ra) * r0, self.y + sin(ra) * r0, -cos(ra) * 250, -sin(ra) * 250, 1.2, 3, col, 0.99, 1)
        elif a == 'lens':
            if not self.did:
                self.did = True
                a0 = random.random() * TAU
                n = 2 if ph < 2 else 4
                w = random.choice((-0.55, 0.55))
                for i in range(n):
                    g.beams.append(Beam(self.x, self.y, a0 + i * TAU / n, 1.0, 2.5, 24, col, w))
        elif a == 'implode':
            self.lt += dt
            ra = random.random() * TAU
            r0 = 420 * max(0.1, 1.0 - self.lt / 1.6)
            g.fx.add(self.x + cos(ra) * r0, self.y + sin(ra) * r0, -cos(ra) * 200, -sin(ra) * 200, 0.5, 4, WHITE, 0.99, 1)
            if self.lt >= 1.6 and not self.did:
                self.did = True
                for k in range(2):
                    n = 40
                    off = k * PI / n
                    for i in range(n):
                        g.ebullet(self.x, self.y, off + i * TAU / n, 230 + 80 * k, 6, col)
                g.shake_add(22)
                g.fx.ring(self.x, self.y, 520, 0.8, col, 6)
                g.grid.impulse(self.x, self.y, 520, 60)
                g.audio.play('boom_big', 0.9)
        elif a == 'spit':
            if self.fire_t <= 0:
                self.fire_t = 0.55 - 0.06 * ph
                base = atan2(p.y - self.y, p.x - self.x)
                n = 5 + ph
                for i in range(n):
                    g.ebullet(self.x, self.y, base + (i - (n - 1) / 2.0) * 0.13, 250 + 15 * ph, 7, col)
                g.fx.burst(self.x, self.y, col, 6, 160, 0.3)
                g.audio.play('ebullet', 0.5, 0.05)
        elif a == 'dive':
            self.lt += dt
            if self.lt < 0.75:
                self.ldir = atan2(p.y - self.y, p.x - self.x)
            elif not self.did:
                self.did = True
                g.shake_add(6)
                g.audio.play('dash', 0.8)

    # ---- drawing ----
    def draw(self, surf, g):
        if self.blink_t > 0:
            k = self.blink_t / 0.55
            pygame.draw.circle(surf, mulc(self.color, 0.3 * (1 - k)), (self.bx, self.by), int(self.r * (1 - k)), 2)
            return
        x, y, r = self.x, self.y, self.r
        flash = self.flash > 0
        col = self.col()
        t = g.t
        if self.bkind == 'warden':
            for i in range(3):
                n = (8, 4, 6)[i]
                rr = r * (1 - 0.27 * i)
                rot = self.rot * (1 if i % 2 == 0 else -1.5) + i
                neon_poly(surf, poly_pts(x, y, rr, n, rot), col, flash, 0.14 + 0.05 * i, 3)
            pygame.draw.circle(surf, mulc(col, 0.6 + 0.4 * sin(t * 6)), (x, y), int(r * 0.17))
            if self.atk == 'lunge' and 0 < self.lt < 0.85:
                f = self.lt / 0.85
                pygame.draw.line(surf, mulc(self.color, 0.3 + 0.7 * f), (x, y),
                                 (x + cos(self.ldir) * 1400, y + sin(self.ldir) * 1400), 1 + int(3 * f))
        elif self.bkind == 'hydra':
            neon_poly(surf, poly_pts(x, y, r, 6, self.rot), col, flash, 0.15, 3)
            neon_poly(surf, poly_pts(x, y, r * 0.62, 3, -self.rot * 1.6), col, flash, 0.2, 3)
            pygame.draw.circle(surf, mulc(col, 0.6 + 0.4 * sin(t * 5)), (x, y), int(r * 0.2))
            if self.shield_up:
                pygame.draw.circle(surf, mulc((120, 255, 200), 0.35 + 0.15 * sin(t * 8)), (x, y), int(r * 1.45), 2)
                pygame.draw.circle(surf, mulc((120, 255, 200), 0.18), (x, y), int(r * 1.3), 1)
        elif self.bkind == 'archon':
            for i in range(3):
                rr = r * (1 - 0.26 * i)
                rot = self.rot * (1 if i % 2 == 0 else -1.3) - PI / 2
                neon_poly(surf, poly_pts(x, y, rr, 3, rot), col, flash, 0.12 + 0.05 * i, 3)
            pygame.draw.circle(surf, mulc(WHITE, 0.5 + 0.5 * sin(t * 3)), (x, y), int(r * 0.14))
            pygame.draw.circle(surf, col, (x, y), int(r * 0.24), 2)
        elif self.bkind == 'singularity':
            for i in range(3):
                rr = r * (1.35 + 0.38 * i)
                dirn = 1 if i % 2 == 0 else -1
                nseg = 5 + i
                for k in range(nseg):
                    a0 = t * (0.9 - 0.25 * i) * dirn + k * TAU / nseg
                    pygame.draw.arc(surf, mulc(col, 0.9 - 0.2 * i), (x - rr, y - rr, rr * 2, rr * 2), a0, a0 + 0.55, 3 if i < 2 else 2)
            pygame.draw.circle(surf, (0, 0, 0), (x, y), int(r * 0.82))
            pygame.draw.circle(surf, WHITE if flash else col, (x, y), int(r * 0.82), 4)
            pygame.draw.circle(surf, mulc(WHITE, 0.5 + 0.25 * sin(t * 4)), (x, y), int(r * 0.82) - 7, 1)
            for k in range(7):
                a0 = t * 1.7 + k * TAU / 7
                pygame.draw.circle(surf, WHITE, (x + cos(a0) * r * 1.02, y + sin(a0) * r * 1.02), 2)
            if self.atk in ('pull', 'implode'):
                f = (t * 1.3) % 1.0
                pygame.draw.circle(surf, mulc(col, 0.5 * (1 - f)), (x, y), int(420 * (1 - f)) + 30, 2)
        elif self.bkind == 'leviathan':
            a = self.face
            pts = [(x + cos(a) * r * 1.55, y + sin(a) * r * 1.55),
                   (x + cos(a + 2.3) * r * 1.15, y + sin(a + 2.3) * r * 1.15),
                   (x + cos(a + PI) * r * 0.55, y + sin(a + PI) * r * 0.55),
                   (x + cos(a - 2.3) * r * 1.15, y + sin(a - 2.3) * r * 1.15)]
            neon_poly(surf, pts, col, flash, 0.2, 3)
            neon_poly(surf, poly_pts(x, y, r * 0.6, 6, a), col, flash, 0.3, 2)
            for sgn in (-1, 1):
                pygame.draw.circle(surf, WHITE, (x + cos(a + sgn * 0.5) * r * 0.85, y + sin(a + sgn * 0.5) * r * 0.85), 4)
            if self.atk == 'dive' and 0 < self.lt < 0.75:
                f = self.lt / 0.75
                pygame.draw.line(surf, mulc(self.color, 0.3 + 0.7 * f), (x, y),
                                 (x + cos(self.ldir) * 1500, y + sin(self.ldir) * 1500), 1 + int(3 * f))
        if self.invuln and self.entr <= 0 and self.bkind != 'hydra':
            pygame.draw.circle(surf, mulc(WHITE, 0.4), (x, y), int(r * 1.25), 1)
        blit_glow(surf, x, y, int(r * 1.9), self.color, 0.5)


def make_enemy(kind, x, y, wave):
    if kind == 'drifter':
        return [Drifter(x, y, wave)]
    if kind == 'seeker':
        return [Seeker(x, y, wave)]
    if kind == 'splitter':
        return [Splitter(x, y, wave, 2)]
    if kind == 'turret':
        return [Turret(x, y, wave)]
    if kind == 'shielder':
        return [Shielder(x, y, wave)]
    if kind == 'bomber':
        return [Bomber(x, y, wave)]
    if kind == 'snake':
        return make_snake(x, y, wave)
    if kind == 'rammer':
        return [Rammer(x, y, wave)]
    if kind == 'sniper':
        return [Sniper(x, y, wave)]
    if kind == 'carrier':
        return [Carrier(x, y, wave)]
    if kind == 'phantom':
        return [Phantom(x, y, wave)]
    if kind == 'gravitron':
        return [Gravitron(x, y, wave)]
    if kind == 'linker':
        a = Linker(x - 55, y, wave)
        b = Linker(x + 55, y, wave)
        a.partner, b.partner = b, a
        return [a, b]
    raise ValueError(kind)



# ------------------------------------------------------------------------------
# 5b. EXTENDED ROSTER
# ------------------------------------------------------------------------------
class Rammer(Enemy):
    """Telegraphs a straight-line charge. Crashing into a wall stuns it and leaves it vulnerable."""
    kind = 'rammer'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 17, 5 + wave * 0.25, C_RAMMER, 45, 3, 85)
        self.wave = wave
        self.st = 'seek'
        self.t = random.uniform(0.9, 1.7)
        self.ang = 0.0
        self.face = random.uniform(0, TAU)

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        self.dmg_mult = 1.0
        st = self.st
        if st == 'seek':
            self.steer(g, dt, p.x, p.y, self.speed, 2.5, 0.2)
            self.move(dt)
            self.face = atan2(self.vy, self.vx)
            self.t -= dt
            if self.t <= 0:
                self.st, self.t = 'aim', 0.85
        elif st == 'aim':
            self.vx *= 0.85
            self.vy *= 0.85
            if self.t > 0.3:
                self.ang = atan2(p.y - self.y, p.x - self.x)
            self.face = self.ang
            self.t -= dt
            if self.t <= 0:
                self.st, self.t = 'charge', 1.4
                g.audio.play('dash', 0.4, 0.1)
        elif st == 'charge':
            sp = 700 + self.wave * 6
            self.vx, self.vy = cos(self.ang) * sp, sin(self.ang) * sp
            self.x += self.vx * dt
            self.y += self.vy * dt
            self.t -= dt
            g.fx.add(self.x, self.y, random.uniform(-40, 40), random.uniform(-40, 40), 0.3, 3, self.color, 0.9, 1)
            m = self.r
            hit = False
            if self.x < ARENA.left + m:
                self.x, hit = ARENA.left + m, True
            elif self.x > ARENA.right - m:
                self.x, hit = ARENA.right - m, True
            if self.y < ARENA.top + m:
                self.y, hit = ARENA.top + m, True
            elif self.y > ARENA.bottom - m:
                self.y, hit = ARENA.bottom - m, True
            if hit or self.t <= 0:
                self.st = 'stun'
                self.t = 1.2 if hit else 0.4
                self.vx = self.vy = 0.0
                if hit:
                    g.shake_add(6)
                    g.fx.burst(self.x, self.y, self.color, 14, 260, 0.5)
                    g.fx.ring(self.x, self.y, 110, 0.4, self.color, 3)
                    g.grid.impulse(self.x, self.y, 160, 14)
                    g.audio.play('boom', 0.4, 0.05)
        else:
            self.dmg_mult = 1.6
            self.t -= dt
            if random.random() < 0.3:
                g.fx.add(self.x, self.y, random.uniform(-80, 80), random.uniform(-80, 80), 0.3, 2, WHITE, 0.9, 0)
            if self.t <= 0:
                self.st, self.t = 'seek', random.uniform(1.0, 1.8)

    def draw(self, surf, g):
        s = self.sc()
        a = self.face
        r = self.r * 1.45 * s
        pts = [(self.x + cos(a) * r, self.y + sin(a) * r),
               (self.x + cos(a + 2.2) * r, self.y + sin(a + 2.2) * r),
               (self.x + cos(a + PI) * r * 0.45, self.y + sin(a + PI) * r * 0.45),
               (self.x + cos(a - 2.2) * r, self.y + sin(a - 2.2) * r)]
        col = (255, 255, 160) if self.st == 'stun' and int(g.t * 20) % 2 == 0 else self.col()
        neon_poly(surf, pts, col, self.flash > 0, 0.2, 3)
        if self.st == 'aim':
            f = 1.0 - self.t / 0.85
            pygame.draw.line(surf, mulc(self.color, 0.3 + 0.7 * f), (self.x, self.y),
                             (self.x + cos(self.ang) * 1500, self.y + sin(self.ang) * 1500), 1 + int(2 * f))


class Sniper(Enemy):
    """Keeps its distance, shows a laser sight, then fires one fast shot."""
    kind = 'sniper'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 15, 4 + wave * 0.2, C_SNIPER, 55, 3, 95)
        self.t = random.uniform(1.2, 2.4)
        self.charge = 0.0
        self.aimang = 0.0
        self.dirn = random.choice((-1, 1))

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        dx, dy = self.x - p.x, self.y - p.y
        d = hyp(dx, dy) + 1e-6
        tx, ty = -dy / d * self.dirn, dx / d * self.dirn
        rad = clamp((430 - d) / 150.0, -1, 1)
        sp = self.speed * (0.35 if self.charge > 0 else 1.0)
        k = min(1.0, 2.5 * dt)
        self.vx += ((tx * 0.6 + dx / d * rad) * sp - self.vx) * k
        self.vy += ((ty * 0.6 + dy / d * rad) * sp - self.vy) * k
        self.move(dt)
        if self.charge > 0:
            self.charge -= dt
            if self.charge > 0.25:
                self.aimang = atan2(p.y - self.y, p.x - self.x)
            if self.charge <= 0:
                g.ebullet(self.x, self.y, self.aimang, 790, 6, C_SNIPER)
                g.fx.burst(self.x, self.y, WHITE, 6, 220, 0.25, ang=self.aimang, arc=0.6)
                self.vx -= cos(self.aimang) * 140
                self.vy -= sin(self.aimang) * 140
                g.audio.play('rail', 0.35, 0.1)
                self.t = random.uniform(2.4, 3.4)
        else:
            self.t -= dt
            if self.t <= 0:
                self.charge = 1.1
                g.audio.play('click', 0.5, 0.2)

    def draw(self, surf, g):
        s = self.sc()
        a = self.aimang if self.charge > 0 else atan2(self.vy, self.vx)
        r = self.r * 1.3 * s
        pts = [(self.x + cos(a) * r * 1.2, self.y + sin(a) * r * 1.2),
               (self.x + cos(a + PI / 2) * r * 0.7, self.y + sin(a + PI / 2) * r * 0.7),
               (self.x + cos(a + PI) * r * 0.9, self.y + sin(a + PI) * r * 0.9),
               (self.x + cos(a - PI / 2) * r * 0.7, self.y + sin(a - PI / 2) * r * 0.7)]
        neon_poly(surf, pts, self.color, self.flash > 0, 0.2, 2)
        pygame.draw.line(surf, self.col(), (self.x, self.y), (self.x + cos(a) * r * 1.9, self.y + sin(a) * r * 1.9), 3)
        if self.charge > 0:
            f = 1.0 - self.charge / 1.1
            w = 1 + int(3 * f) if self.charge < 0.25 else 1
            pygame.draw.line(surf, mulc(WHITE if self.charge < 0.25 else self.color, 0.25 + 0.75 * f),
                             (self.x, self.y), (self.x + cos(self.aimang) * 1500, self.y + sin(self.aimang) * 1500), w)


class Mite(Enemy):
    kind = 'mite'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 7, 1, C_MITE, 5, 0, 235 + wave * 2)
        self.spawn_t = 0.0
        self.age = 0.15

    def update(self, g, dt):
        self.base(dt)
        self.steer(g, dt, g.player.x, g.player.y, self.speed, 4.0, 0.9)
        self.move(dt)

    def draw(self, surf, g):
        neon_poly(surf, poly_pts(self.x, self.y, self.r * 1.2, 3, self.rot * 2), self.color, self.flash > 0, 0.3, 2)


class Carrier(Enemy):
    """Slow mothership that keeps launching mites."""
    kind = 'carrier'
    separate = False

    def __init__(self, x, y, wave):
        super().__init__(x, y, 30, 16 + wave * 1.0, C_CARRIER, 140, 8, 48)
        self.t = 2.0
        self.wave = wave
        self.big = True

    def launch(self, g, n):
        if len(g.enemies) + len(g.new_enemies) > 140:
            return
        for i in range(n):
            a = random.uniform(0, TAU)
            m = Mite(self.x + cos(a) * 24, self.y + sin(a) * 24, self.wave)
            m.vx, m.vy = cos(a) * 320, sin(a) * 320
            g.new_enemies.append(m)
        g.fx.ring(self.x, self.y, 80, 0.35, self.color, 3)
        g.audio.play('spawn', 0.4, 0.1)

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        self.steer(g, dt, p.x, p.y, self.speed, 1.2, 0.0)
        self.move(dt)
        self.t -= dt
        if self.t <= 0:
            self.launch(g, 3 if self.wave >= 14 else 2)
            self.t = 3.6

    def on_death(self, g):
        self.launch(g, 3)

    def draw(self, surf, g):
        s = self.sc()
        pts = poly_pts(self.x, self.y, self.r * s, 8, self.rot * 0.3)
        neon_poly(surf, pts, self.color, self.flash > 0, 0.16, 3)
        if self.flash <= 0:
            for k in range(4):
                a = self.rot * 0.3 + k * PI / 2 + PI / 4
                pygame.draw.circle(surf, mulc(self.color, 0.8), (self.x + cos(a) * self.r * 0.62, self.y + sin(a) * self.r * 0.62), 4, 2)
            pul = 0.4 + 0.6 * (1.0 - clamp(self.t / 0.7, 0, 1))
            pygame.draw.circle(surf, mulc(WHITE, pul), (self.x, self.y), int(self.r * 0.28))


class Phantom(Enemy):
    """Blinks next to you (the arrival point is telegraphed) and lunges."""
    kind = 'phantom'

    def __init__(self, x, y, wave):
        super().__init__(x, y, 14, 3 + wave * 0.15, C_PHANTOM, 50, 3, 125 + wave * 2)
        self.t = random.uniform(1.5, 2.6)
        self.blink = 0.0
        self.bx = self.by = 0.0
        self.rush = 0.0
        self.ox = self.oy = 0.0

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        if self.blink > 0:
            self.blink -= dt
            if self.blink <= 0:
                self.x, self.y = self.bx, self.by
                self.ghost = self.invuln = False
                self.contact = True
                self.rush = 0.45
                a = atan2(p.y - self.y, p.x - self.x)
                self.vx, self.vy = cos(a) * 560, sin(a) * 560
                g.fx.ring(self.x, self.y, 70, 0.3, self.color, 3)
                g.fx.flash(self.x, self.y, 50, self.color, 0.2)
                self.t = random.uniform(2.0, 3.0)
            return
        if self.rush > 0:
            self.rush -= dt
            self.vx *= 0.97
            self.vy *= 0.97
            self.move(dt)
            return
        self.steer(g, dt, p.x, p.y, self.speed, 2.5, 0.3)
        self.move(dt)
        self.t -= dt
        if self.t <= 0:
            self.blink = 0.55
            self.ox, self.oy = self.x, self.y
            a = random.uniform(0, TAU)
            d = random.uniform(160, 240)
            self.bx = clamp(p.x + cos(a) * d, ARENA.left + 40, ARENA.right - 40)
            self.by = clamp(p.y + sin(a) * d, ARENA.top + 40, ARENA.bottom - 40)
            self.ghost = self.invuln = True
            self.contact = False
            g.fx.burst(self.x, self.y, self.color, 10, 180, 0.4)
            g.audio.play('spawn', 0.35, 0.1)

    def draw(self, surf, g):
        if self.blink > 0:
            f = 1.0 - self.blink / 0.55
            pygame.draw.circle(surf, mulc(self.color, 0.3 * (1 - f)), (self.ox, self.oy), int(self.r * (1 + f * 2)), 1)
            r = 8 + 28 * (1 - f)
            pygame.draw.circle(surf, mulc(self.color, 0.4 + 0.6 * f), (self.bx, self.by), int(r), 2)
            for k in range(3):
                a = k * TAU / 3 + g.t * 6
                pygame.draw.line(surf, self.color, (self.bx + cos(a) * r * 0.5, self.by + sin(a) * r * 0.5),
                                 (self.bx + cos(a) * r, self.by + sin(a) * r), 2)
            return
        s = self.sc()
        a = self.rot
        flick = 0.65 + 0.35 * sin(g.t * 18 + self.rot)
        pts = poly_pts(self.x, self.y, self.r * 1.1 * s, 5, a)
        if self.flash > 0:
            neon_poly(surf, pts, self.color, True)
        else:
            pygame.draw.polygon(surf, mulc(self.color, 0.12), pts)
            pygame.draw.polygon(surf, mulc(self.color, flick), pts, 2)
            pygame.draw.polygon(surf, mulc(self.color, 0.4), poly_pts(self.x - 6, self.y + 2, self.r * 1.1 * s, 5, a), 1)


class Linker(Enemy):
    """Two nodes joined by a damaging tether. Kill one and the other enrages."""
    kind = 'linker'
    separate = False

    def __init__(self, x, y, wave):
        super().__init__(x, y, 13, 3 + wave * 0.15, C_LINKER, 40, 3, 78)
        self.partner = None
        self.ph = random.uniform(0, TAU)

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        q = self.partner
        if q is not None and q.dead:
            q = self.partner = None
        sp = self.speed * (1.8 if q is None else 1.0)
        self.steer(g, dt, p.x + cos(self.ph + self.age * 0.8) * 150, p.y + sin(self.ph + self.age * 0.8) * 150, sp, 2.0)
        if q is not None:
            dx, dy = q.x - self.x, q.y - self.y
            d = hyp(dx, dy) + 1e-6
            if d > 430:
                self.vx += dx / d * 260 * dt
                self.vy += dy / d * 260 * dt
            elif d < 120:
                self.vx -= dx / d * 200 * dt
                self.vy -= dy / d * 200 * dt
            if id(self) < id(q) and not p.dead and q.spawn_t <= 0:
                if seg_dist(p.x, p.y, self.x, self.y, q.x, q.y) < 7 + p.R * 0.6:
                    p.hurt(g, p.x, p.y)
        self.move(dt)

    def on_death(self, g):
        if self.partner is not None:
            self.partner.partner = None
            g.fx.burst(self.partner.x, self.partner.y, self.color, 10, 200, 0.4)

    def draw(self, surf, g):
        s = self.sc()
        q = self.partner
        if q is not None and id(self) < id(q) and self.spawn_t <= 0 and q.spawn_t <= 0:
            n = 9
            pts = []
            for i in range(n + 1):
                t = i / n
                o = sin(g.t * 30 + i * 1.7) * 5 * sin(t * PI)
                nx, ny = -(q.y - self.y), (q.x - self.x)
                nl = hyp(nx, ny) + 1e-6
                pts.append((self.x + (q.x - self.x) * t + nx / nl * o, self.y + (q.y - self.y) * t + ny / nl * o))
            pygame.draw.lines(surf, mulc(self.color, 0.35), False, pts, 6)
            pygame.draw.lines(surf, self.color, False, pts, 2)
            pygame.draw.lines(surf, WHITE, False, pts, 1)
        neon_poly(surf, poly_pts(self.x, self.y, self.r * s, 4, self.rot), self.color if q is not None else (255, 90, 90),
                  self.flash > 0, 0.25, 3)
        pygame.draw.circle(surf, WHITE, (self.x, self.y), 3)


class Gravitron(Enemy):
    """Gravity well. Tugs on you and bends enemy bullets. Dashing breaks free."""
    kind = 'gravitron'
    separate = False
    RAD = 270

    def __init__(self, x, y, wave):
        super().__init__(x, y, 22, 9 + wave * 0.5, C_GRAV, 80, 5, 30)
        self.tick = 0

    def update(self, g, dt):
        self.base(dt)
        if self.spawn_t > 0:
            return
        p = g.player
        self.steer(g, dt, p.x, p.y, self.speed, 1.0, 0.0)
        self.move(dt)
        R = self.RAD
        dx, dy = self.x - p.x, self.y - p.y
        d = hyp(dx, dy) + 1e-6
        if d < R and not p.dead and p.dash_t <= 0:
            f = (1.0 - d / R) * 2000 * dt
            p.vx += dx / d * f
            p.vy += dy / d * f
        self.tick += 1
        if g.ebullets and self.tick % 2 == 0:
            R2 = (R * 0.85) ** 2
            for b in g.ebullets:
                bx, by = self.x - b.x, self.y - b.y
                d2 = bx * bx + by * by
                if 1 < d2 < R2:
                    dd = math.sqrt(d2)
                    b.vx += bx / dd * 300 * dt * 2
                    b.vy += by / dd * 300 * dt * 2
        if self.tick % 3 == 0:
            a = random.uniform(0, TAU)
            rr = R * random.uniform(0.7, 0.95)
            g.fx.add(self.x + cos(a) * rr, self.y + sin(a) * rr, -cos(a) * 190, -sin(a) * 190, 0.55, 3, self.color, 0.99, 1)

    def on_death(self, g):
        g.grid.impulse(self.x, self.y, 300, -35)
        g.fx.ring(self.x, self.y, 260, 0.6, self.color, 5)

    def draw(self, surf, g):
        s = self.sc()
        t = g.t
        neon_poly(surf, poly_pts(self.x, self.y, self.r * s, 6, t * 0.8), self.color, self.flash > 0, 0.16, 3)
        if self.flash <= 0:
            neon_poly(surf, poly_pts(self.x, self.y, self.r * 0.6 * s, 3, -t * 1.6), self.color, False, 0.3, 2)
            pygame.draw.circle(surf, (0, 0, 0), (self.x, self.y), int(self.r * 0.22))
        if self.spawn_t <= 0:
            f = (t * 0.9) % 1.0
            for k in range(2):
                ff = (f + k * 0.5) % 1.0
                pygame.draw.circle(surf, mulc(self.color, 0.35 * (1 - ff)), (self.x, self.y), int(self.RAD * (1 - ff)) + 8, 1)


class LevSeg(Enemy):
    """Armoured body segment of the Leviathan boss: blocks shots, hurts on touch."""
    kind = 'levseg'
    separate = False

    def __init__(self, owner, idx, n, x, y):
        super().__init__(x, y, 30 - 14 * idx / float(n), 99999, owner.color, 0, 0, 0)
        self.owner, self.idx, self.n = owner, idx, n
        self.prev = None
        self.invuln = True
        self.spawn_t = 0.0
        self.age = 1.0
        self.fire = random.uniform(1.5, 4.0)
        self.ang = PI / 2

    def update(self, g, dt):
        self.base(dt)
        o = self.owner
        if o.dead or self.prev is None:
            return
        q = self.prev
        dx, dy = q.x - self.x, q.y - self.y
        d = hyp(dx, dy)
        gap = (self.r + q.r) * 0.78
        if d > gap:
            st = min(d - gap, 1000 * dt)
            self.x += dx / d * st
            self.y += dy / d * st
            self.ang = atan2(dy, dx)
        if o.entr <= 0 and o.phase >= 1 and ARENA.collidepoint(self.x, self.y):
            self.fire -= dt
            if self.fire <= 0:
                self.fire = random.uniform(2.4, 4.2) - 0.4 * o.phase
                for sgn in (-1, 1):
                    g.ebullet(self.x, self.y, self.ang + sgn * PI / 2, 190, 5, self.color)

    def draw(self, surf, g):
        k = 1.0 - 0.45 * self.idx / self.n
        col = mulc(self.color, 0.5 + 0.4 * k)
        neon_poly(surf, poly_pts(self.x, self.y, self.r, 6, self.ang), col, False, 0.25, 3)
        pygame.draw.circle(surf, mulc(col, 0.6), (self.x, self.y), int(self.r * 0.38), 2)


# ------------------------------------------------------------------------------
# 7. UPGRADES
# ------------------------------------------------------------------------------
RARITY = {
    'common': dict(col=(150, 172, 210), weight=100, name='COMMON'),
    'rare': dict(col=(80, 175, 255), weight=42, name='RARE'),
    'epic': dict(col=(200, 105, 255), weight=15, name='EPIC'),
    'legend': dict(col=(255, 205, 80), weight=0, name='LEGENDARY'),
}


def _u(name, desc, mx, col, rar, cat):
    return dict(name=name, desc=desc, max=mx, col=col, rar=rar, cat=cat)


UPG = {
    'rapid':     _u('OVERCLOCK', '+16% fire rate', 6, (255, 230, 90), 'common', 'OFFENSE'),
    'dmg':       _u('HOT ROUNDS', '+25% bullet damage', 5, (255, 140, 60), 'common', 'OFFENSE'),
    'spread':    _u('SPREAD SHOT', '+1 projectile in a wider fan', 4, (120, 220, 255), 'rare', 'OFFENSE'),
    'pierce':    _u('PIERCING', 'Bullets pass through +1 enemy', 3, (255, 255, 255), 'common', 'OFFENSE'),
    'ricochet':  _u('RICOCHET', 'Bullets bounce off walls +1 time', 3, (140, 255, 140), 'common', 'OFFENSE'),
    'homing':    _u('HOMING', 'Bullets curve toward enemies', 3, (255, 120, 220), 'common', 'OFFENSE'),
    'chain':     _u('CHAIN LIGHTNING', 'Hits arc to nearby enemies', 4, (170, 140, 255), 'rare', 'OFFENSE'),
    'crit':      _u('CRITICAL STRIKES', '+8% chance for bullets to deal 2.5x damage', 5, (255, 220, 80), 'rare', 'OFFENSE'),
    'explosive': _u('VOLATILE ROUNDS', 'Bullets detonate on impact, hurting nearby enemies', 3, (255, 150, 70), 'rare', 'OFFENSE'),
    'cryo':      _u('CRYO ROUNDS', 'Hits chill enemies and slow them down', 3, (140, 220, 255), 'common', 'OFFENSE'),
    'burn':      _u('INCENDIARY ROUNDS', 'Hits set enemies on fire for damage over time', 3, (255, 120, 40), 'common', 'OFFENSE'),
    'orbit':     _u('ORBITAL BLADES', '+1 blade that shreds enemies and enemy shots', 4, (100, 255, 255), 'rare', 'OFFENSE'),
    'drone':     _u('WINGMAN DRONE', '+1 orbiting drone that fires at nearby enemies', 3, (110, 255, 190), 'rare', 'OFFENSE'),
    'overdrive': _u('OVERDRIVE', 'Every kill temporarily boosts your fire rate', 3, (255, 90, 60), 'epic', 'OFFENSE'),
    'shield':    _u('AEGIS', '+1 shield that absorbs a hit. Refills every wave', 3, (120, 170, 255), 'rare', 'DEFENSE'),
    'hull':      _u('HULL PLATING', '+1 max hull and repair 1', 3, (255, 100, 130), 'common', 'DEFENSE'),
    'vamp':      _u('VAMPIRIC COMBO', 'Long kill chains heal you', 2, (255, 60, 90), 'epic', 'DEFENSE'),
    'thorns':    _u('REACTIVE PLATING', 'Taking a hit unleashes a damaging shockwave', 3, (255, 170, 90), 'common', 'DEFENSE'),
    'phoenix':   _u('PHOENIX PROTOCOL', 'Cheat death: revive once with half hull and a huge blast', 1, (255, 190, 70), 'epic', 'DEFENSE'),
    'magnet':    _u('SHARD MAGNET', '+50% pickup range', 4, (120, 255, 200), 'common', 'UTILITY'),
    'scav':      _u('SALVAGE PROTOCOL', 'Shards are worth 35% more', 3, (150, 255, 160), 'common', 'UTILITY'),
    'dashc':     _u('RIFT CHARGES', '+1 dash charge and faster recharge', 3, (90, 200, 255), 'rare', 'UTILITY'),
    'cutter':    _u('RIFT CUTTER', 'Dashing slices through enemies', 2, (255, 90, 90), 'rare', 'UTILITY'),
    'mines':     _u('RIFT MINES', 'Dashing leaves proximity mines in your wake', 3, (255, 210, 90), 'rare', 'UTILITY'),
    'speed':     _u('THRUSTERS', '+9% move speed', 4, (200, 255, 120), 'common', 'UTILITY'),
    'bombup':    _u('BOMB CAPACITOR', 'Bombs charge 50% faster and hit harder', 3, (255, 170, 60), 'common', 'UTILITY'),
    'combo':     _u('COMBO CATALYST', 'Combo timer lasts longer', 3, (255, 220, 120), 'common', 'UTILITY'),
}
EVOS = {
    'rail':     dict(name='RAIL PRISM', desc='Every 5th shot fires a massive piercing rail beam', req={'pierce': 2, 'spread': 1}, col=(255, 255, 255)),
    'plasma':   dict(name='PLASMA STORM', desc='Ricochets split a bullet into two', req={'ricochet': 2, 'homing': 1}, col=(255, 120, 240)),
    'vortex':   dict(name='BLADE VORTEX', desc='Blades discharge lightning at nearby foes', req={'orbit': 2, 'chain': 1}, col=(120, 255, 255)),
    'nova':     dict(name='RIFT NOVA', desc='Dashes end with a damaging shockwave', req={'shield': 1, 'dashc': 1}, col=(255, 200, 80)),
    'inferno':  dict(name='INFERNO ROUNDS', desc='Explosions ignite every enemy they touch', req={'burn': 2, 'explosive': 1}, col=(255, 110, 40)),
    'tempest':  dict(name='STORM CALLER', desc='Critical hits call down chain lightning', req={'crit': 2, 'chain': 1}, col=(190, 160, 255)),
    'guardian': dict(name='GUARDIAN DRONES', desc='Drones also shoot down enemy bullets', req={'drone': 2, 'shield': 1}, col=(120, 255, 200)),
}
EXTRA = {
    'repair': dict(name='REPAIR', desc='Restore 2 hull', col=(255, 100, 130)),
    'bonus':  dict(name='DATA CACHE', desc='+2500 score and a full bomb charge', col=(255, 230, 120)),
}


def card_meta(cid):
    if cid in UPG:
        return UPG[cid]
    if cid in EVOS:
        e = EVOS[cid]
        return dict(name=e['name'], desc=e['desc'], max=0, col=e['col'], rar='legend', cat='EVOLUTION')
    e = EXTRA[cid]
    return dict(name=e['name'], desc=e['desc'], max=0, col=e['col'], rar='common', cat='SPECIAL')


def derive(up, hull_bonus=0):
    """Pure function: upgrade levels -> every derived player stat (also powers the card previews)."""
    g = up.get
    d = {}
    d['fire_rate'] = 6.5 * (1.16 ** g('rapid', 0))
    d['dmg'] = 1.0 + 0.25 * g('dmg', 0)
    d['n_shots'] = 1 + g('spread', 0)
    d['pierce'] = g('pierce', 0)
    d['bounces'] = g('ricochet', 0)
    d['homing'] = g('homing', 0)
    d['speed'] = 330 * (1 + 0.09 * g('speed', 0))
    d['maxhp'] = 4 + hull_bonus + g('hull', 0)
    d['magnet'] = 105 * (1 + 0.5 * g('magnet', 0))
    d['dash_max'] = 1 + g('dashc', 0)
    d['dash_cd'] = 2.4 / (1 + 0.22 * g('dashc', 0))
    d['blades'] = g('orbit', 0)
    d['chain_chance'] = 0.0 if not g('chain', 0) else 0.2 + 0.08 * g('chain', 0)
    d['chain_jumps'] = 1 + g('chain', 0)
    d['shield_max'] = g('shield', 0)
    d['combo_time'] = 2.6 + 0.7 * g('combo', 0)
    d['bomb_gain'] = 1.0 + 0.5 * g('bombup', 0)
    d['cutter'] = g('cutter', 0)
    d['cutter_dmg'] = 3 + 3 * g('cutter', 0)
    d['crit'] = 0.08 * g('crit', 0)
    d['boom_r'] = 0 if not g('explosive', 0) else 42 + 16 * g('explosive', 0)
    d['cryo'] = g('cryo', 0)
    d['cryo_t'] = 0.7 + 0.3 * g('cryo', 0)
    d['cryo_f'] = max(0.35, 0.72 - 0.12 * g('cryo', 0)) if g('cryo', 0) else 1.0
    d['burn_dps'] = 1.2 * g('burn', 0)
    d['drones'] = g('drone', 0)
    d['mines'] = g('mines', 0) + 1 if g('mines', 0) else 0
    d['thorns'] = g('thorns', 0)
    d['thorns_dmg'] = (2 + 2 * g('thorns', 0)) * d['dmg'] if g('thorns', 0) else 0.0
    d['scav'] = 1.0 + 0.35 * g('scav', 0)
    d['od_max'] = 0.35 * g('overdrive', 0)
    d['phoenix'] = g('phoenix', 0)
    d['vamp_n'] = 50 - 15 * g('vamp', 0) if g('vamp', 0) else 0
    return d


_pct = lambda v: '%d%%' % round(v * 100)
PREVIEW = {
    'rapid': ('FIRE RATE', 'fire_rate', lambda v: '%.1f/s' % v), 'dmg': ('DAMAGE', 'dmg', lambda v: '%.2fx' % v),
    'spread': ('PROJECTILES', 'n_shots', str), 'pierce': ('PIERCE', 'pierce', str), 'ricochet': ('BOUNCES', 'bounces', str),
    'homing': ('TRACKING', 'homing', str), 'orbit': ('BLADES', 'blades', str), 'chain': ('ARC CHANCE', 'chain_chance', _pct),
    'magnet': ('PICKUP RANGE', 'magnet', lambda v: '%d px' % v), 'dashc': ('DASH CHARGES', 'dash_max', str),
    'cutter': ('SLICE DAMAGE', 'cutter_dmg', lambda v: '%dx' % v), 'shield': ('SHIELDS', 'shield_max', str),
    'hull': ('MAX HULL', 'maxhp', str), 'vamp': ('HEAL EVERY', 'vamp_n', lambda v: '%d KILLS' % v),
    'speed': ('MOVE SPEED', 'speed', lambda v: '%d' % v), 'bombup': ('BOMB CHARGE', 'bomb_gain', lambda v: 'x%.1f' % v),
    'combo': ('COMBO TIMER', 'combo_time', lambda v: '%.1fs' % v), 'crit': ('CRIT CHANCE', 'crit', _pct),
    'explosive': ('BLAST RADIUS', 'boom_r', lambda v: '%d px' % v), 'cryo': ('SLOW', 'cryo_f', lambda v: '-%d%%' % round((1 - v) * 100)),
    'burn': ('BURN DAMAGE', 'burn_dps', lambda v: '%.1f/s' % v), 'drone': ('DRONES', 'drones', str),
    'mines': ('MINES PER DASH', 'mines', str), 'thorns': ('NOVA DAMAGE', 'thorns_dmg', lambda v: '%.1f' % v),
    'scav': ('SHARD VALUE', 'scav', lambda v: 'x%.2f' % v), 'overdrive': ('MAX BOOST', 'od_max', lambda v: '+%d%%' % round(v * 100)),
    'phoenix': ('REVIVES', 'phoenix', str),
}


def upgrade_preview(cid, p):
    pv = PREVIEW.get(cid)
    if not pv:
        return None
    up2 = dict(p.up)
    up2[cid] = up2.get(cid, 0) + 1
    a = derive(p.up, p.hull_bonus)[pv[1]]
    b = derive(up2, p.hull_bonus)[pv[1]]
    return pv[0], pv[2](a), pv[2](b)


def draw_icon(surf, cid, cx, cy, s, col, t=0.0):
    L, C, P = pygame.draw.line, pygame.draw.circle, pygame.draw.polygon
    w = 3
    if cid == 'rapid':
        for i in (-1, 0, 1):
            L(surf, col, (cx + i * s * 0.5, cy + s * 0.55), (cx + i * s * 0.5, cy - s * 0.55 + abs(i) * s * 0.3), w)
    elif cid == 'dmg':
        pts = [(cx + cos(i * PI / 8 + t) * (s if i % 2 == 0 else s * 0.45), cy + sin(i * PI / 8 + t) * (s if i % 2 == 0 else s * 0.45)) for i in range(16)]
        P(surf, col, pts, w)
    elif cid == 'spread':
        for a in (-0.6, 0, 0.6):
            L(surf, col, (cx, cy + s * 0.7), (cx + sin(a) * s * 1.3, cy + s * 0.7 - cos(a) * s * 1.5), w)
    elif cid == 'pierce':
        L(surf, col, (cx, cy + s), (cx, cy - s), w)
        P(surf, col, [(cx - s * 0.35, cy - s * 0.6), (cx, cy - s), (cx + s * 0.35, cy - s * 0.6)], w)
        for dy in (-0.1, 0.35):
            L(surf, col, (cx - s * 0.7, cy + s * dy), (cx + s * 0.7, cy + s * dy), 2)
    elif cid == 'ricochet':
        pygame.draw.lines(surf, col, False, [(cx - s, cy + s * 0.7), (cx - s * 0.2, cy - s * 0.4), (cx + s * 0.2, cy + s * 0.4), (cx + s, cy - s * 0.7)], w)
        L(surf, col, (cx - s, cy + s * 0.9), (cx + s, cy + s * 0.9), 2)
    elif cid == 'homing':
        pts = [(cx - s + s * 1.6 * k / 8.0, cy + s * 0.6 - s * 1.4 * sin(k / 8.0 * PI * 0.5)) for k in range(9)]
        pygame.draw.lines(surf, col, False, pts, w)
        P(surf, col, [(cx + s * 0.9, cy - s * 0.8), (cx + s * 0.3, cy - s * 0.75), (cx + s * 0.75, cy - s * 0.2)], w)
    elif cid in ('orbit', 'vortex'):
        C(surf, col, (cx, cy), int(s * 0.28), 2)
        C(surf, mulc(col, 0.5), (cx, cy), int(s * 0.9), 1)
        for k in range(3):
            a = t * 2 + k * TAU / 3
            C(surf, col, (cx + cos(a) * s * 0.9, cy + sin(a) * s * 0.9), int(s * 0.16))
    elif cid in ('chain', 'plasma', 'tempest'):
        P(surf, col, [(cx + s * 0.2, cy - s), (cx - s * 0.5, cy + s * 0.1), (cx + s * 0.05, cy + s * 0.1), (cx - s * 0.2, cy + s), (cx + s * 0.55, cy - s * 0.2), (cx, cy - s * 0.2)], w)
    elif cid == 'magnet':
        pygame.draw.arc(surf, col, (cx - s * 0.8, cy - s * 0.9, s * 1.6, s * 1.6), PI, TAU, w + 2)
        L(surf, col, (cx - s * 0.8, cy - s * 0.1), (cx - s * 0.8, cy + s * 0.8), w + 2)
        L(surf, col, (cx + s * 0.8, cy - s * 0.1), (cx + s * 0.8, cy + s * 0.8), w + 2)
    elif cid == 'dashc':
        for k in range(3):
            o = (k - 1) * s * 0.6
            pygame.draw.lines(surf, col, False, [(cx + o - s * 0.35, cy - s * 0.7), (cx + o + s * 0.25, cy), (cx + o - s * 0.35, cy + s * 0.7)], w)
    elif cid == 'cutter':
        L(surf, col, (cx - s, cy + s), (cx + s, cy - s), w + 2)
        L(surf, mulc(col, 0.6), (cx - s * 0.6, cy + s * 1.1), (cx + s * 1.1, cy - s * 0.6), 2)
    elif cid in ('shield', 'nova'):
        P(surf, col, poly_pts(cx, cy, s, 6, PI / 6), w)
        if cid == 'nova':
            C(surf, col, (cx, cy), int(s * 0.5), 2)
        else:
            P(surf, mulc(col, 0.5), poly_pts(cx, cy, s * 0.55, 6, PI / 6), 2)
    elif cid in ('hull', 'repair'):
        L(surf, col, (cx - s, cy), (cx + s, cy), w + 3)
        L(surf, col, (cx, cy - s), (cx, cy + s), w + 3)
    elif cid == 'vamp':
        C(surf, col, (cx, cy + s * 0.25), int(s * 0.7), w)
        P(surf, col, [(cx - s * 0.62, cy), (cx, cy - s * 1.05), (cx + s * 0.62, cy)], w)
    elif cid == 'speed':
        for o in (0.0, 0.6):
            pygame.draw.lines(surf, col, False, [(cx - s * 0.8, cy + s * (0.3 - o * 0.2) + s * 0.3), (cx, cy - s * 0.5 - o * s * 0.2 + s * 0.3), (cx + s * 0.8, cy + s * (0.3 - o * 0.2) + s * 0.3)], w)
    elif cid == 'bombup':
        C(surf, col, (cx, cy), int(s * 0.55), w)
        for k in range(8):
            a = k * TAU / 8 + t
            L(surf, col, (cx + cos(a) * s * 0.75, cy + sin(a) * s * 0.75), (cx + cos(a) * s * 1.1, cy + sin(a) * s * 1.1), 2)
    elif cid == 'combo':
        L(surf, col, (cx - s * 0.8, cy - s * 0.8), (cx + s * 0.8, cy + s * 0.8), w + 1)
        L(surf, col, (cx - s * 0.8, cy + s * 0.8), (cx + s * 0.8, cy - s * 0.8), w + 1)
        C(surf, col, (cx, cy), int(s * 1.0), 2)
    elif cid == 'rail':
        L(surf, col, (cx - s * 1.1, cy + s * 0.5), (cx + s * 1.1, cy - s * 0.5), w + 4)
        L(surf, mulc(col, 0.5), (cx - s * 1.1, cy + s * 0.5), (cx + s * 1.1, cy - s * 0.5), 12)
        C(surf, col, (cx + s * 1.1, cy - s * 0.5), 6)
    elif cid == 'crit':
        C(surf, col, (cx, cy), int(s * 0.8), 2)
        for dx_, dy_ in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            L(surf, col, (cx + dx_ * s * 1.15, cy + dy_ * s * 1.15), (cx + dx_ * s * 0.4, cy + dy_ * s * 0.4), w)
        C(surf, col, (cx, cy), 3)
    elif cid in ('explosive', 'inferno'):
        P(surf, col, [(cx + cos(i * PI / 6 + t * 0.5) * (s if i % 2 == 0 else s * 0.55),
                       cy + sin(i * PI / 6 + t * 0.5) * (s if i % 2 == 0 else s * 0.55)) for i in range(12)], w)
        C(surf, col, (cx, cy), int(s * 0.25))
    elif cid == 'cryo':
        for k in range(3):
            a = k * PI / 3 + t * 0.3
            L(surf, col, (cx + cos(a) * s, cy + sin(a) * s), (cx - cos(a) * s, cy - sin(a) * s), w)
            for sg in (-1, 1):
                b = a if sg > 0 else a + PI
                px, py = cx + cos(b) * s * 0.65, cy + sin(b) * s * 0.65
                L(surf, col, (px, py), (px + cos(b + 0.8) * s * 0.3, py + sin(b + 0.8) * s * 0.3), 2)
                L(surf, col, (px, py), (px + cos(b - 0.8) * s * 0.3, py + sin(b - 0.8) * s * 0.3), 2)
    elif cid == 'burn':
        P(surf, col, [(cx, cy - s * 1.1), (cx + s * 0.55, cy - s * 0.1), (cx + s * 0.42, cy + s * 0.8), (cx, cy + s * 0.5),
                      (cx - s * 0.42, cy + s * 0.8), (cx - s * 0.55, cy - s * 0.1)], w)
        P(surf, mulc(col, 0.6), [(cx, cy - s * 0.2), (cx + s * 0.22, cy + s * 0.3), (cx, cy + s * 0.55), (cx - s * 0.22, cy + s * 0.3)], 2)
    elif cid in ('drone', 'guardian'):
        P(surf, col, poly_pts(cx, cy, s * 0.5, 3, t * 2), w)
        C(surf, mulc(col, 0.5), (cx, cy), int(s * 1.0), 1)
        C(surf, col, (cx + cos(t * 2.4) * s, cy + sin(t * 2.4) * s), 4)
    elif cid == 'mines':
        C(surf, col, (cx, cy), int(s * 0.55), w)
        for k in range(8):
            a = k * TAU / 8
            L(surf, col, (cx + cos(a) * s * 0.55, cy + sin(a) * s * 0.55), (cx + cos(a) * s * 0.95, cy + sin(a) * s * 0.95), 3)
        C(surf, mulc(col, 0.5 + 0.5 * sin(t * 5)), (cx, cy), 4)
    elif cid == 'thorns':
        C(surf, col, (cx, cy), int(s * 0.6), 2)
        for k in range(8):
            a = k * TAU / 8 + t * 0.4
            P(surf, col, [(cx + cos(a - 0.2) * s * 0.65, cy + sin(a - 0.2) * s * 0.65), (cx + cos(a) * s * 1.1, cy + sin(a) * s * 1.1),
                          (cx + cos(a + 0.2) * s * 0.65, cy + sin(a + 0.2) * s * 0.65)], 2)
    elif cid == 'scav':
        P(surf, col, poly_pts(cx - s * 0.4, cy + s * 0.25, s * 0.55, 4, 0), w)
        P(surf, col, poly_pts(cx + s * 0.5, cy - s * 0.3, s * 0.4, 4, 0), w)
        P(surf, mulc(col, 0.6), poly_pts(cx + s * 0.35, cy + s * 0.6, s * 0.25, 4, 0), 2)
    elif cid == 'overdrive':
        pygame.draw.arc(surf, col, (cx - s, cy - s, s * 2, s * 2), PI * 0.8, TAU + PI * 0.2, w)
        a = PI * 0.8 + (0.5 + 0.5 * sin(t * 2)) * PI * 1.4
        L(surf, col, (cx, cy), (cx + cos(a) * s * 0.85, cy + sin(a) * s * 0.85), w)
        C(surf, col, (cx, cy), 5)
    elif cid == 'phoenix':
        for sg in (-1, 1):
            P(surf, col, [(cx + sg * s * 0.1, cy + s * 0.9), (cx + sg * s * 1.1, cy - s * 0.15), (cx + sg * s * 0.55, cy - s * 0.95), (cx + sg * s * 0.1, cy - s * 0.1)], 2)
        P(surf, mulc(col, 0.8), [(cx, cy - s * 0.5), (cx + s * 0.25, cy + s * 0.2), (cx, cy + s * 0.6), (cx - s * 0.25, cy + s * 0.2)], 2)
    elif cid == 'bonus':
        P(surf, col, poly_pts(cx, cy, s, 4, 0), w)
        P(surf, col, poly_pts(cx, cy, s * 0.5, 4, 0), 2)
    else:
        P(surf, col, poly_pts(cx, cy, s, 5, -PI / 2), w)


# ------------------------------------------------------------------------------
# 8. PLAYER
# ------------------------------------------------------------------------------
class Player:
    R = 10

    def __init__(self, g):
        self.x, self.y = W / 2, H / 2
        self.vx = self.vy = 0.0
        self.aim = 0.0
        self.up = {}
        self.evo = set()
        self.hp = 4
        self.shield = 0
        self.inv = 0.0
        self.cd = 0.0
        self.shot_n = 0
        self.dash_t = 0.0
        self.dash_dir = (1.0, 0.0)
        self.dash_hit = set()
        self.dash_charges = 1
        self.dash_rec = 2.4
        self.bomb_charges = 1
        self.bomb_energy = 0.0
        self.blade_ang = 0.0
        self.blade_xy = []
        self.vortex_t = 0.0
        self.od = 0.0
        self.drone_ang = 0.0
        self.drone_xy = []
        self.drone_cd = 0.5
        self.revived = 0
        self.hull_bonus = g.diff[2]
        self.xp = 0
        self.level = 1
        self.dead = False
        self.trail_t = 0.0
        self.recalc()
        self.hp = self.maxhp
        self.dash_charges = self.dash_max
        self.xp_need = self.need_for(1)

    @staticmethod
    def need_for(level):
        return int(10 + 5 * level ** 1.35)

    def lv(self, k):
        return self.up.get(k, 0)

    def recalc(self):
        for k, v in derive(self.up, self.hull_bonus).items():
            setattr(self, k, v)

    def apply(self, cid, g):
        if cid in EVOS:
            self.evo.add(cid)
        elif cid == 'repair':
            self.hp = min(self.maxhp, self.hp + 2)
        elif cid == 'bonus':
            g.score += 2500
            self.bomb_charges = min(3, self.bomb_charges + 1)
        else:
            self.up[cid] = self.lv(cid) + 1
            self.recalc()
            if cid == 'hull':
                self.hp = min(self.maxhp, self.hp + 1)
            elif cid == 'shield':
                self.shield += 1
            elif cid == 'dashc':
                self.dash_charges = min(self.dash_max, self.dash_charges + 1)
        self.recalc()

    # ---- actions ----
    def try_dash(self, g, mx, my):
        if self.dead or self.dash_t > 0 or self.dash_charges <= 0:
            return
        if mx == 0 and my == 0:
            dx, dy = cos(self.aim), sin(self.aim)
        else:
            d = hyp(mx, my)
            dx, dy = mx / d, my / d
        self.dash_dir = (dx, dy)
        self.dash_t = 0.17
        self.dash_charges -= 1
        self.dash_hit = set()
        self.inv = max(self.inv, 0.4)
        if self.mines:
            for i in range(self.mines):
                g.drop_mine(clamp(self.x + dx * (45 + i * 115), ARENA.left + 20, ARENA.right - 20),
                            clamp(self.y + dy * (45 + i * 115), ARENA.top + 20, ARENA.bottom - 20), self.dmg * (4 + 2 * self.mines))
        g.audio.play('dash', 0.8)
        g.fx.ring(self.x, self.y, 90, 0.35, C_PLAYER, 3)
        g.grid.impulse(self.x, self.y, 120, 10)
        g.shake_add(4)

    def try_bomb(self, g):
        if self.dead or self.bomb_charges <= 0:
            return
        self.bomb_charges -= 1
        self.inv = max(self.inv, 1.2)
        g.detonate_bomb(self)

    def shoot(self, g):
        n = self.n_shots
        spread = 0.0 if n == 1 else 0.16 * (n - 1)
        spd = 900
        c0, s0 = cos(self.aim), sin(self.aim)
        for i in range(n):
            if n > 1:
                a = self.aim + (i / (n - 1) - 0.5) * spread + random.uniform(-0.5, 0.5) * spread / (n - 1)
            else:
                a = self.aim + random.uniform(-0.018, 0.018)
            ca, sa = cos(a), sin(a)
            g.bullets.append(Bullet(self.x + ca * 18, self.y + sa * 18, ca * spd, sa * spd, self.dmg,
                                    self.pierce, self.bounces, self.homing))
        self.shot_n += 1
        g.fx.burst(self.x + c0 * 20, self.y + s0 * 20, C_BULLET, 2, 160, 0.15, 2, ang=self.aim, arc=0.7)
        g.fx.flash(self.x + c0 * 20, self.y + s0 * 20, 20, C_BULLET, 0.08)
        self.vx -= c0 * 9
        self.vy -= s0 * 9
        g.grid.nudge(self.x + c0 * 30, self.y + s0 * 30, c0 * 1.5, s0 * 1.5)
        g.audio.play('shoot', 0.32, 0.045)
        if 'rail' in self.evo and self.shot_n % 5 == 0:
            g.fire_rail(self.x, self.y, self.aim, self.dmg * 6 + 4)

    def hurt(self, g, sx, sy):
        if self.inv > 0 or self.dead:
            return False
        if self.shield > 0:
            self.shield -= 1
            self.inv = 1.0
            g.fx.ring(self.x, self.y, 120, 0.5, (120, 220, 255), 4)
            g.fx.burst(self.x, self.y, (120, 220, 255), 26, 300, 0.5)
            g.audio.play('shield', 0.9)
            g.shake_add(9)
            g.shocks.append(Shock(self.x, self.y, 900, 220, dmg=0, knock=420, clear=True, color=(120, 220, 255)))
            return True
        self.hp -= 1
        self.inv = 1.7
        g.on_player_hit(sx, sy)
        if self.hp <= 0:
            g.player_dies()
        return True

    # ---- update ----
    def blade_positions(self):
        n = self.blades
        out = []
        rad = 66 + 4 * n
        for k in range(n):
            a = self.blade_ang + k * TAU / n
            out.append((self.x + cos(a) * rad, self.y + sin(a) * rad, a))
        return out

    def update(self, g, dt):
        inp = g.inp
        if self.inv > 0:
            self.inv -= dt
        if self.dash_charges < self.dash_max:
            self.dash_rec -= dt
            if self.dash_rec <= 0:
                self.dash_charges += 1
                self.dash_rec = self.dash_cd
                g.fx.ring(self.x, self.y, 50, 0.3, (90, 200, 255), 2)
        else:
            self.dash_rec = self.dash_cd
        # movement
        if self.dash_t > 0:
            self.dash_t -= dt
            self.vx, self.vy = self.dash_dir[0] * 1500, self.dash_dir[1] * 1500
            if int(self.dash_t * 60) % 2 == 0 and CFG.get('trails', True):
                g.fx.ghost(self.x, self.y, self.aim, 0.28)
            if self.cutter:
                for e in g.enemies:
                    if not e.dead and e not in self.dash_hit and e.spawn_t <= 0 and \
                            (e.x - self.x) ** 2 + (e.y - self.y) ** 2 < (e.r + 26) ** 2:
                        self.dash_hit.add(e)
                        g.hit_enemy(e, self.dmg * (3 + 3 * self.cutter), e.x, e.y)
            if self.dash_t <= 0:
                self.vx *= 0.25
                self.vy *= 0.25
                if 'nova' in self.evo:
                    g.shocks.append(Shock(self.x, self.y, 800, 260, dmg=self.dmg * 6, knock=520, color=(255, 200, 80)))
                    g.fx.ring(self.x, self.y, 260, 0.45, (255, 200, 80), 5)
                    g.audio.play('boom', 0.6)
                    g.shake_add(7)
        else:
            mx, my = inp['mx'], inp['my']
            tx, ty = mx * self.speed, my * self.speed
            k = min(1.0, 13.0 * dt)
            self.vx += (tx - self.vx) * k
            self.vy += (ty - self.vy) * k
        self.x += self.vx * dt
        self.y += self.vy * dt
        m = self.R + 6
        if self.x < ARENA.left + m:
            self.x, self.vx = ARENA.left + m, 0.0
        elif self.x > ARENA.right - m:
            self.x, self.vx = ARENA.right - m, 0.0
        if self.y < ARENA.top + m:
            self.y, self.vy = ARENA.top + m, 0.0
        elif self.y > ARENA.bottom - m:
            self.y, self.vy = ARENA.bottom - m, 0.0
        self.aim = inp['aim']
        sp = hyp(self.vx, self.vy)
        # exhaust trail + grid wake
        if sp > 70:
            b = self.aim + PI
            if self.dash_t > 0 or random.random() < 0.8:
                g.fx.add(self.x + cos(b) * 10, self.y + sin(b) * 10, -self.vx * 0.12 + random.uniform(-30, 30),
                         -self.vy * 0.12 + random.uniform(-30, 30), 0.3, 3, C_PLAYER, 0.9, 1)
            g.grid.push(self.x, self.y, self.vx * 0.008, self.vy * 0.008, 60)
        if self.od > 0:
            self.od = max(0.0, self.od - 0.22 * dt)
        # shooting
        self.cd -= dt
        if inp['fire'] and self.cd <= 0 and self.dash_t <= 0:
            self.shoot(g)
            self.cd = max(self.cd, -dt) + 1.0 / (self.fire_rate * (1.0 + self.od))
        # orbit blades
        if self.blades:
            self.blade_ang += dt * (4.2 + 0.4 * self.blades)
            self.blade_xy = self.blade_positions()
            if 'vortex' in self.evo:
                self.vortex_t -= dt
                if self.vortex_t <= 0:
                    self.vortex_t = 0.55
                    for bx, by, _ in self.blade_xy:
                        best, bd = None, 230 * 230
                        for e in g.enemies:
                            if e.dead or e.spawn_t > 0:
                                continue
                            d2 = (e.x - bx) ** 2 + (e.y - by) ** 2
                            if d2 < bd:
                                best, bd = e, d2
                        if best is not None:
                            g.fx.bolt(bx, by, best.x, best.y, (120, 255, 255))
                            g.audio.play('lightning', 0.3, 0.05)
                            g.hit_enemy(best, self.dmg * 1.8, best.x, best.y)
        else:
            self.blade_xy = []
        if self.drones:
            self.drone_ang += dt * 1.7
            n = self.drones
            self.drone_xy = [(self.x + cos(self.drone_ang + k * TAU / n) * 96, self.y + sin(self.drone_ang + k * TAU / n) * 96,
                              self.drone_ang + k * TAU / n) for k in range(n)]
            self.drone_cd -= dt
            if self.drone_cd <= 0 and g.enemies:
                self.drone_cd = 0.8 / (1 + 0.12 * n)
                for ddx, ddy, _ in self.drone_xy:
                    best, bd = None, 480 * 480
                    for e in g.enemies:
                        if e.dead or e.spawn_t > 0 or e.ghost:
                            continue
                        d2 = (e.x - ddx) ** 2 + (e.y - ddy) ** 2
                        if d2 < bd:
                            best, bd = e, d2
                    if best is not None:
                        a = atan2(best.y - ddy, best.x - ddx)
                        g.bullets.append(Bullet(ddx, ddy, cos(a) * 820, sin(a) * 820, self.dmg * 0.8, 0, 0, 0))
                        g.fx.flash(ddx, ddy, 14, (120, 255, 200), 0.06)
        else:
            self.drone_xy = []

    # ---- drawing ----
    def draw(self, surf, g):
        if self.dead:
            return
        x, y, a = self.x, self.y, self.aim
        sp = hyp(self.vx, self.vy)
        blink = self.inv > 0 and self.dash_t <= 0 and int(g.t * 18) % 2 == 0 and not g.demo
        blit_glow(surf, x, y, 46 + int(34 * self.od), C_PLAYER if self.od < 0.2 else (255, 170, 90), 0.35 + 0.4 * self.od)
        if not blink:
            c, s = cos(a), sin(a)
            fl = (5 + min(22, sp * 0.045)) * (0.75 + 0.25 * random.random())
            loc = lambda px, py: (x + px * c - py * s, y + px * s + py * c)
            pygame.draw.polygon(surf, (255, 170, 60), [loc(-7, 5), loc(-7 - fl, 0), loc(-7, -5)])
            pygame.draw.polygon(surf, WHITE, [loc(-7, 2.5), loc(-7 - fl * 0.55, 0), loc(-7, -2.5)])
            neon_poly(surf, ship_poly(x, y, a), C_PLAYER, False, 0.16, 2)
            pygame.draw.polygon(surf, mulc(WHITE, 0.9), ship_poly(x, y, a, 0.4))
        if self.shield > 0:
            for k in range(self.shield):
                pygame.draw.circle(surf, mulc((120, 190, 255), 0.55 + 0.2 * sin(g.t * 6 + k)), (x, y), 24 + k * 4, 2)
        for bx, by, ba in self.blade_xy:
            pts = [(bx + cos(ba + PI / 2) * 11, by + sin(ba + PI / 2) * 11), (bx + cos(ba) * 5, by + sin(ba) * 5),
                   (bx + cos(ba - PI / 2) * 11, by + sin(ba - PI / 2) * 11), (bx - cos(ba) * 5, by - sin(ba) * 5)]
            neon_poly(surf, pts, (120, 255, 255), False, 0.35, 2)
            blit_glow(surf, bx, by, 24, (60, 200, 255), 0.6)
            ta = ba - 0.38
            pygame.draw.line(surf, (40, 120, 160), (bx, by), (x + cos(ta) * (66 + 4 * self.blades), y + sin(ta) * (66 + 4 * self.blades)), 1)
        for bx, by, ba in self.drone_xy:
            neon_poly(surf, poly_pts(bx, by, 8, 3, g.t * 3), (120, 255, 200), False, 0.3, 2)
            blit_glow(surf, bx, by, 18, (60, 220, 160), 0.6)
        if CFG.get('aim_line') and not g.demo:
            for i in range(1, 12):
                dd = 34 + i * 24
                pygame.draw.circle(surf, mulc(C_PLAYER, 0.55 * (1 - i / 12.0)), (x + cos(a) * dd, y + sin(a) * dd), 2)


# ------------------------------------------------------------------------------
# 9. WAVE DIRECTOR
# ------------------------------------------------------------------------------
class Director:
    COST = {'drifter': 1, 'seeker': 2, 'bomber': 3, 'splitter': 5, 'turret': 6, 'snake': 9, 'shielder': 7,
            'rammer': 4, 'phantom': 5, 'sniper': 6, 'linker': 8, 'carrier': 9, 'gravitron': 9}
    MINW = {'drifter': 1, 'seeker': 2, 'bomber': 3, 'splitter': 3, 'turret': 4, 'snake': 6, 'shielder': 7,
            'rammer': 4, 'phantom': 6, 'sniper': 7, 'linker': 8, 'carrier': 9, 'gravitron': 11}
    WEIGHT = {'drifter': 10, 'seeker': 6, 'bomber': 3.5, 'splitter': 4, 'turret': 3, 'snake': 2.5, 'shielder': 2.5,
              'rammer': 4, 'phantom': 3.5, 'sniper': 3, 'linker': 3, 'carrier': 2, 'gravitron': 2}
    NEW = {2: 'NEW THREAT: SEEKERS', 3: 'NEW THREAT: BOMBERS AND SPLITTERS', 4: 'NEW THREAT: TURRETS AND RAMMERS',
           6: 'NEW THREAT: SNAKES AND PHANTOMS', 7: 'NEW THREAT: SHIELDERS AND SNIPERS', 8: 'NEW THREAT: LINKED PAIRS',
           9: 'NEW THREAT: CARRIERS', 11: 'NEW THREAT: GRAVITRONS'}

    def __init__(self, g):
        self.g = g
        self.wave = 0
        self.state = 'intermission'
        self.timer = 2.2
        self.queue = []
        self.t = 0.0
        self.is_boss = False
        self.reinforce = 0.0
        self.boss_spawned = False
        self.lone_t = 0.0

    def remaining(self):
        n = len(self.g.enemies) + len(self.g.spawns) + len(self.g.new_enemies)
        for q in self.queue:
            n += q[2] if q[1] != 'boss' else 1
        return n

    def start_wave(self):
        g = self.g
        if g.demo and (self.wave + 1) % 5 == 0:         # the attract-mode demo never shows a boss
            self.wave += 1
        self.wave += 1
        w = self.wave
        g.wave = w
        self.is_boss = (w % 5 == 0)
        budget = (5 + w * 2.6 + w ** 1.35) * g.diff[0]
        if self.is_boss:
            budget *= 0.4
        kinds = [k for k in self.COST if self.MINW[k] <= w]
        items = []
        left = budget
        guard = 0
        while left >= 1 and guard < 150:
            guard += 1
            opts = [k for k in kinds if self.COST[k] <= left + 0.01]
            if not opts:
                break
            k = random.choices(opts, [self.WEIGHT[o] for o in opts])[0]
            if k == 'drifter':
                n = min(int(left), random.randint(3, 6 + w // 3))
            elif k == 'seeker':
                n = min(int(left // 2), random.randint(2, 4))
            elif k == 'bomber':
                n = 1 if random.random() < 0.6 else 2
                n = min(n, int(left // 3))
            else:
                n = 1
            n = max(1, n)
            items.append((k, n))
            left -= self.COST[k] * n
        span = min(26.0, 8 + w * 1.1)
        times = sorted(random.uniform(0.3, span) for _ in items)
        if times:
            times[0] = 0.3
        self.queue = [(t, k, n) for t, (k, n) in zip(times, items)]
        if self.is_boss:
            self.queue.insert(0, (0.6, 'boss', 1))
        self.t = 0.0
        self.lone_t = 0.0
        self.reinforce = 7.0
        self.state = 'wave'
        sub = self.NEW.get(w, '')
        if self.is_boss:
            g.banner('WAVE %d' % w, 'BOSS INCOMING', (255, 80, 100), 2.2)
        else:
            g.banner('WAVE %d' % w, sub, g.pal_accent(), 2.0)
        tier = (w - 1) // 3
        g.set_tier(tier)
        g.audio.play('click', 0.6)

    def update(self, dt):
        g = self.g
        if self.state == 'intermission':
            self.timer -= dt
            if self.timer <= 0:
                self.start_wave()
        elif self.state == 'wave':
            self.t += dt
            cap = 55 + self.wave * 2
            while self.queue and self.queue[0][0] <= self.t:
                if len(g.enemies) + len(g.spawns) > cap:
                    self.t -= dt
                    break
                _, k, n = self.queue.pop(0)
                if k == 'boss':
                    g.spawn_boss(self.wave)
                else:
                    g.spawn_group(k, n)
            if self.is_boss and g.boss is not None and not g.boss.dead:
                self.reinforce -= dt
                if self.reinforce <= 0 and len(g.enemies) < 16:
                    self.reinforce = max(4.5, 9.0 - self.wave * 0.12)
                    g.spawn_group(random.choice(('drifter', 'seeker')), random.randint(3, 5))
            if not self.queue and not g.enemies and not g.spawns and not g.new_enemies:
                self.finish_wave()
            elif not self.queue and not self.is_boss and 0 < len(g.enemies) <= 2 and not g.spawns:
                self.lone_t += dt                    # failsafe: stragglers overload after a while
                if self.lone_t > 75.0:
                    self.lone_t = 0.0
                    for e in list(g.enemies):
                        g.kill_enemy(e)
                    g.toast('STRAGGLERS OVERLOADED')
            else:
                self.lone_t = 0.0
        elif self.state == 'clear':
            self.timer -= dt
            if self.timer <= 0:
                self.state = 'intermission'
                self.timer = 0.4

    def finish_wave(self):
        g = self.g
        self.state = 'clear'
        self.timer = 2.4
        bonus = 300 * self.wave
        g.score += bonus
        g.banner('WAVE CLEARED', '+%d' % bonus, (150, 255, 200), 1.8)
        g.vacuum = True
        g.audio.play('clear', 0.8)
        p = g.player
        p.shield = p.shield_max
        p.bomb_energy = min(100.0, p.bomb_energy + 20)
        g.grid.impulse(p.x, p.y, 500, -14)
        g.fx.ring(p.x, p.y, 700, 0.9, g.pal_accent(), 3)



# ------------------------------------------------------------------------------
# 9b. GAME MIXINS: config, input & bindings, demo, cards, settings UI, views
# ------------------------------------------------------------------------------
class ConfigMixin:
    """Applies the live settings to every subsystem, handles persistence and auto-performance."""

    def apply_cfg(self):
        c = self.cfg
        self.fx.cap = PARTICLE_CAPS[c['particles']]
        self.fx.density = PARTICLE_DENS[c['particles']]
        lvl = c['grid']
        if lvl > 0 and self.grid.spacing != GRID_SPACING[lvl]:
            self.grid = Grid(GRID_SPACING[lvl])
        self.grid.enabled = lvl > 0
        self.grid.skip = (lvl == 1)
        self.grid_hl = lvl >= 3
        self.grid_glow = lvl >= 4
        self.audio.set_levels(c['master'], c['music'], c['sfx'])
        self.audio.set_mute(bool(c['mute']))
        self.fps_cap = 30 if c['fps_cap'] == 0 else 60
        self.diff = DIFFICULTY[c['difficulty']][1:]
        self.fx_k = 0.2 if c['reduce_flash'] else 1.0

    def save(self):
        if self.cfg.get('save'):
            save_settings(self.cfg, self.binds, self.hi)

    def lower_quality(self):
        c = self.cfg
        for key, val in LADDER:
            cur = c[key]
            if (isinstance(val, bool) and cur) or (not isinstance(val, bool) and cur > val):
                c[key] = val
                c['preset'] = detect_preset(c)
                self.apply_cfg()
                return key
        return None

    def adapt_quality(self, rdt):
        if self.state in ('pause', 'upgrade', 'settings'):
            return
        self.ft_acc += rdt
        self.ft_n += 1
        if self.ft_n >= 90:
            avg = self.ft_acc / self.ft_n
            self.fps_avg = 1.0 / max(avg, 1e-4)
            self.ft_acc = 0.0
            self.ft_n = 0
            thr = min(self.cfg['auto_fps'], self.fps_cap * 0.85)
            if self.cfg['auto_perf'] and self.fps_avg < thr and self.ui_t - self.last_adapt > 4.0:
                what = self.lower_quality()
                if what:
                    self.last_adapt = self.ui_t
                    self.toast('AUTO PERFORMANCE: LOWERED ' + what.upper().replace('_', ' '))


class InputMixin:
    def key_is(self, action, k):
        return k in self.binds[action]

    def bind_held(self, action):
        keys = self.keys
        mouse = pygame.mouse.get_pressed(3)
        for b in self.binds[action]:
            if b is None:
                continue
            if b > 0:
                try:
                    if keys[b]:
                        return True
                except Exception:                          # noqa
                    pass
            else:
                i = -b - 1
                if 0 <= i < 3 and mouse[i]:
                    return True
        return False

    def on_key(self, e):
        k = e.key
        st = self.state
        if st == 'settings' and self.listen:
            self.settings_key(e)
            return
        if k == pygame.K_F11:
            try:
                pygame.display.toggle_fullscreen()
            except Exception:                              # noqa
                pass
            return
        if k == pygame.K_F3:
            self.debug = not self.debug
            return
        if k == pygame.K_m:
            self.cfg['mute'] = not self.cfg['mute']
            self.apply_cfg()
            self.toast('SOUND ' + ('OFF' if self.cfg['mute'] else 'ON'))
            return
        if k == pygame.K_f:
            self.effects_on = not self.effects_on
            self.toast('POST EFFECTS ' + ('ON' if self.effects_on else 'OFF'))
            return
        if st == 'settings':
            self.settings_key(e)
        elif st == 'play':
            if self.key_is('pause', k):
                self.pause()
            elif self.key_is('dash', k):
                self.want_dash = True
            elif self.key_is('bomb', k):
                self.want_bomb = True
        elif st == 'pause':
            if k == pygame.K_ESCAPE or self.key_is('pause', k):
                self.state = 'play'
            else:
                self.menu_key(k)
        elif st in ('title', 'gameover'):
            if st == 'gameover' and k == pygame.K_r:
                self.start_game()
            elif st == 'gameover' and k == pygame.K_ESCAPE and self.go_t > 0.8:
                self.to_title()
            else:
                self.menu_key(k)
        elif st == 'upgrade':
            nums = {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2, pygame.K_KP1: 0, pygame.K_KP2: 1, pygame.K_KP3: 2}
            if k in nums:
                self.pick_card(nums[k])
            elif k == pygame.K_r:
                self.reroll()
            elif k in (pygame.K_a, pygame.K_LEFT):
                self.card_sel = (self.card_sel - 1) % 3 if self.card_sel >= 0 else 0
                self.audio.play('click', 0.4)
            elif k in (pygame.K_d, pygame.K_RIGHT):
                self.card_sel = (self.card_sel + 1) % 3 if self.card_sel >= 0 else 2
                self.audio.play('click', 0.4)
            elif k in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_KP_ENTER):
                if self.card_sel >= 0:
                    self.pick_card(self.card_sel)

    def menu_key(self, k):
        items = self.menu_items()
        if k in (pygame.K_UP, pygame.K_w):
            self.menu_sel = (self.menu_sel - 1) % len(items)
            self.audio.play('click', 0.4)
        elif k in (pygame.K_DOWN, pygame.K_s):
            self.menu_sel = (self.menu_sel + 1) % len(items)
            self.audio.play('click', 0.4)
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.activate(items[self.menu_sel][1])

    def pause(self):
        self.state = 'pause'
        self.menu_sel = 0
        self.shake = self.aberr = self.zoom = self.flash = 0.0
        self.shake_off = (0, 0)
        self.audio.play('click', 0.5)

    def on_click(self, e):
        st = self.state
        if st == 'play':
            code = -e.button
            if code in self.binds['dash']:
                self.want_dash = True
            elif code in self.binds['bomb']:
                self.want_bomb = True
            elif code in self.binds['pause']:
                self.pause()
        elif st == 'settings':
            self.settings_click(e)
        elif st in ('title', 'pause', 'gameover') and e.button == 1:
            for i, r in enumerate(self.menu_rects):
                if r.collidepoint(e.pos):
                    self.menu_sel = i
                    self.activate(self.menu_items()[i][1])
                    break
        elif st == 'upgrade' and e.button == 1:
            if self.reroll_rect.collidepoint(e.pos):
                self.reroll()
                return
            for i, r in enumerate(self.card_rects):
                if r.collidepoint(e.pos):
                    self.pick_card(i)
                    break

    def on_motion(self, e):
        st = self.state
        if st in ('title', 'pause', 'gameover'):
            for i, r in enumerate(self.menu_rects):
                if r.collidepoint(e.pos):
                    if self.menu_sel != i:
                        self.menu_sel = i
                        self.audio.play('click', 0.3)
                    break
        elif st == 'settings':
            self.settings_motion(e)
        elif st == 'upgrade':
            for i, r in enumerate(self.card_rects):
                if r.collidepoint(e.pos):
                    if self.card_sel != i:
                        self.card_sel = i
                        self.audio.play('click', 0.3)
                    break

    def on_joy_button(self, b):
        st = self.state
        if st == 'play':
            if b == 0:
                self.want_dash = True
            elif b in (1, 4, 5):
                self.want_bomb = True
            elif b == 7:
                self.pause()
        elif st == 'pause' and b in (7, 1):
            self.state = 'play'
        elif st == 'settings' and b == 1:
            self.close_settings()
        elif st in ('pause', 'title', 'gameover') and b in (0, 7):
            self.menu_key(pygame.K_RETURN)
        elif st == 'upgrade' and b == 0 and self.card_sel >= 0:
            self.pick_card(self.card_sel)

    def on_joy_hat(self, v):
        st = self.state
        if st == 'upgrade':
            if v[0] < 0:
                self.card_sel = (self.card_sel - 1) % 3 if self.card_sel >= 0 else 0
            elif v[0] > 0:
                self.card_sel = (self.card_sel + 1) % 3 if self.card_sel >= 0 else 2
        elif st == 'settings':
            if v[1] > 0:
                self.move_sel(-1)
            elif v[1] < 0:
                self.move_sel(1)
            elif v[0] != 0:
                self.adjust(self.set_rows()[self.set_sel], v[0])
        elif st in ('title', 'pause', 'gameover'):
            if v[1] > 0:
                self.menu_key(pygame.K_UP)
            elif v[1] < 0:
                self.menu_key(pygame.K_DOWN)

    def handle_events(self):
        jadd = getattr(pygame, 'JOYDEVICEADDED', -1)
        jrem = getattr(pygame, 'JOYDEVICEREMOVED', -1)
        wheel = getattr(pygame, 'MOUSEWHEEL', -1)
        for e in pygame.event.get():
            t = e.type
            if t == pygame.QUIT:
                self.running = False
            elif t == pygame.KEYDOWN:
                self.on_key(e)
            elif t == pygame.MOUSEBUTTONDOWN:
                self.on_click(e)
            elif t == pygame.MOUSEBUTTONUP:
                self.drag = None
            elif t == pygame.MOUSEMOTION:
                self.on_motion(e)
            elif t == wheel:
                if self.state == 'settings' and not self.listen:
                    self.move_sel(-e.y)
            elif t == pygame.JOYBUTTONDOWN:
                self.on_joy_button(e.button)
            elif t == pygame.JOYHATMOTION:
                self.on_joy_hat(e.value)
            elif t == jadd:
                self.init_joy(getattr(e, 'device_index', 0))
            elif t == jrem:
                self.joy = None
        self.keys = pygame.key.get_pressed()
        self.read_input()

    def read_input(self):
        if self.demo_active():
            self.demo_input()
            return
        mx = int(self.bind_held('right')) - int(self.bind_held('left'))
        my = int(self.bind_held('down')) - int(self.bind_held('up'))
        m = hyp(mx, my)
        if m > 1:
            mx, my = mx / m, my / m
        p = self.player
        mp = pygame.mouse.get_pos()
        fire = self.bind_held('fire') or (self.cfg['autofire'] and self.state == 'play')
        aim = atan2(mp[1] - p.y, mp[0] - p.x)
        j = self.joy
        if j is not None:
            try:
                na = j.get_numaxes()
                ax = lambda i: j.get_axis(i) if i < na else 0.0
                lx, ly = ax(0), ax(1)
                if hyp(lx, ly) > 0.22:
                    mx, my = lx, ly
                    m = hyp(mx, my)
                    if m > 1:
                        mx, my = mx / m, my / m
                rx, ry = ax(2), ax(3)
                if hyp(rx, ry) > 0.3:
                    aim = atan2(ry, rx)
                    fire = True
                rt = ax(5) > 0.5
                if rt and not self.rt_prev and self.state == 'play':
                    self.want_dash = True
                self.rt_prev = rt
            except Exception:                              # noqa
                pass
        self.inp['mx'], self.inp['my'], self.inp['aim'], self.inp['fire'] = mx, my, aim, bool(fire)

    # ---- main menus ----
    def menu_items(self):
        if self.state == 'title':
            return [('PLAY', 'play'), ('SETTINGS', 'settings'), ('QUIT', 'quit')]
        if self.state == 'pause':
            return [('RESUME', 'resume'), ('RESTART', 'restart'), ('SETTINGS', 'settings'), ('QUIT TO TITLE', 'title')]
        return [('PLAY AGAIN', 'play'), ('MAIN MENU', 'title')]

    def activate(self, key):
        if key in ('play', 'restart'):
            self.start_game()
            return
        if key == 'resume':
            self.state = 'play'
        elif key == 'settings':
            self.open_settings()
        elif key == 'title':
            self.to_title()
        elif key == 'quit':
            self.running = False
        self.audio.play('click', 0.6)


class DemoMixin:
    """Attract mode: an AI pilot plays the real game behind the title screen."""
    DEMO_UPGRADES = ['rapid', 'rapid', 'spread', 'spread', 'dmg', 'orbit', 'homing', 'pierce']

    def demo_active(self):
        return self.demo and (self.state == 'title' or (self.state == 'settings' and self.set_from == 'title'))

    def start_demo(self):
        self.reset_world()
        self.demo = True
        self.demo_t = 0.0
        p = self.player
        for cid in random.sample(self.DEMO_UPGRADES, 6):
            p.apply(cid, self)
        p.hp = p.maxhp
        start = random.choice((2, 3, 4, 6, 7, 8))
        self.director.wave = start - 1
        self.director.timer = 0.5
        self.fade = 1.0

    def demo_pick(self):
        while self.pending_levels > 0:
            self.player.apply(random.choice(self.roll_cards()), self)
            self.pending_levels -= 1

    def demo_input(self):
        p = self.player
        fx = fy = 0.0
        for e in self.enemies:
            dx, dy = p.x - e.x, p.y - e.y
            d = hyp(dx, dy) + 1e-6
            rng = 320 if e.is_boss else 235
            if d < rng:
                w = ((rng - d) / rng) ** 2 * 2.2
                fx += dx / d * w
                fy += dy / d * w
        for b in self.ebullets:
            dx, dy = p.x - b.x, p.y - b.y
            d = hyp(dx, dy) + 1e-6
            if d < 130:
                w = ((130 - d) / 130) ** 2 * 3.0
                fx += dx / d * w
                fy += dy / d * w
        fx += (W / 2 - p.x) / W * 0.9
        fy += (H / 2 - p.y) / H * 0.9
        best, bd = None, 320 * 320
        for s in self.shards:
            d2 = (s.x - p.x) ** 2 + (s.y - p.y) ** 2
            if d2 < bd:
                best, bd = s, d2
        if best is not None and hyp(fx, fy) < 0.8:
            d = math.sqrt(bd) + 1e-6
            fx += (best.x - p.x) / d * 0.6
            fy += (best.y - p.y) / d * 0.6
        m = hyp(fx, fy)
        if m > 1:
            fx, fy = fx / m, fy / m
        tgt, td = None, 1e18
        for e in self.enemies:
            if e.spawn_t > 0 or e.invuln or e.ghost:
                continue
            d2 = (e.x - p.x) ** 2 + (e.y - p.y) ** 2
            if d2 < td:
                tgt, td = e, d2
        aim = atan2(tgt.y - p.y, tgt.x - p.x) if tgt is not None else p.aim
        self.inp['mx'], self.inp['my'], self.inp['aim'], self.inp['fire'] = fx, fy, aim, tgt is not None
        if tgt is not None and td < 90 * 90 and random.random() < 0.05:
            self.want_dash = True

    def update_demo(self, dt):
        self.player.inv = max(self.player.inv, 1.0)
        self.update_play(dt)
        self.hitstop = 0
        self.aberr = 0.0
        self.zoom = 0.0
        self.flash = min(self.flash, 0.05)
        self.shake = min(self.shake, 2.0)
        self.slow = [1.0, 0.0]
        self.demo_t += dt
        if self.demo_t > 80 or self.director.wave >= 10:
            self.start_demo()


class CardsMixin:
    """Level-up cards: weighted rarity roll, rerolls, animated holographic card rendering."""
    CW, CH = 300, 436

    def roll_cards(self, exclude=()):
        p = self.player
        cards = []
        evo = [k for k, v in EVOS.items() if k not in p.evo and all(p.up.get(a, 0) >= b for a, b in v['req'].items())]
        if evo:
            cards.append(random.choice(evo))
        pool = [k for k, v in UPG.items() if p.lv(k) < v['max'] and k not in exclude]
        weights = []
        for k in pool:
            r = UPG[k]['rar']
            w = RARITY[r]['weight']
            if r == 'rare':
                w *= 1 + 0.03 * p.level
            elif r == 'epic':
                w *= 1 + 0.06 * p.level
            weights.append(w)
        while len(cards) < 3 and pool:
            i = random.choices(range(len(pool)), weights)[0]
            cards.append(pool.pop(i))
            weights.pop(i)
        while len(cards) < 3:
            cards.append('repair' if 'repair' not in cards else 'bonus')
        random.shuffle(cards)
        return cards

    def open_cards(self):
        self.cards = self.roll_cards()
        self.card_t = 0.0
        self.card_sel = -1
        self.state = 'upgrade'
        self.audio.play('levelup', 0.9)
        p = self.player
        self.fx.ring(p.x, p.y, 420, 0.8, (255, 230, 120), 4)
        self.grid.impulse(p.x, p.y, 400, -22)

    def reroll(self):
        if self.state != 'upgrade' or self.rerolls <= 0 or self.card_t < 0.5:
            return
        self.rerolls -= 1
        self.cards = self.roll_cards(exclude=set(self.cards))
        self.card_t = 0.15
        self.card_sel = -1
        self.audio.play('select', 0.6)

    def pick_card(self, i):
        if self.state != 'upgrade' or not (0 <= i < len(self.cards)) or self.card_t < 0.45:
            return
        cid = self.cards[i]
        p = self.player
        p.apply(cid, self)
        self.pending_levels -= 1
        self.audio.play('select', 0.8)
        col = card_meta(cid)['col']
        self.fx.ring(p.x, p.y, 300, 0.6, col, 5)
        self.fx.burst(p.x, p.y, col, 40, 380, 0.8, 3)
        self.fx.flash(p.x, p.y, 120, col, 0.4)
        self.grid.impulse(p.x, p.y, 350, 30)
        if self.pending_levels > 0:
            self.open_cards()
        else:
            self.state = 'play'

    # ---- rendering ----
    def _card_panel(self, rar):
        key = ('panel', rar)
        s = self.card_cache.get(key)
        if s is None:
            CW, CH = self.CW, self.CH
            col = RARITY[rar]['col']
            s = pygame.Surface((CW, CH), pygame.SRCALPHA)
            for y in range(CH):
                t = y / float(CH)
                top = mulc(col, 0.26 * (1 - t) ** 1.6)
                pygame.draw.line(s, (10 + top[0], 12 + top[1], 26 + top[2], 246), (0, y), (CW, y))
            mask = pygame.Surface((CW, CH), pygame.SRCALPHA)
            pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, CW, CH), border_radius=16)
            s.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            self.card_cache[key] = s
        return s

    def _card_shine(self):
        s = self.card_cache.get('shine')
        if s is None:
            base = pygame.Surface((110, self.CH + 220))
            for x in range(110):
                b = int(110 * max(0.0, 1 - abs(x - 55) / 55.0) ** 1.7)
                pygame.draw.line(base, (b, b, b), (x, 0), (x, self.CH + 220))
            s = pygame.transform.rotate(base, -16).convert()
            self.card_cache['shine'] = s
        return s

    def draw_cards(self, scr):
        self.dim(scr, 180)
        t = self.ui_t
        draw_text(scr, 'LEVEL UP', 84, (255, 230, 120), W / 2, 66, 'center', k=ease_out_cubic(self.card_t / 0.3))
        sub = 'CHOOSE AN UPGRADE' + ('   (+%d MORE AFTER THIS)' % (self.pending_levels - 1) if self.pending_levels > 1 else '')
        draw_text(scr, sub, 28, (200, 210, 235), W / 2, 118, 'center', k=ease_out_cubic(self.card_t / 0.4), glow=0.6)
        CW, CH, GAP, TOP = self.CW, self.CH, 36, 156
        self.card_rects = []
        p = self.player
        for i, cid in enumerate(self.cards):
            meta = card_meta(cid)
            rar = meta['rar']
            rc = RARITY[rar]['col']
            col = meta['col']
            tt = self.card_t - i * 0.09
            kk = ease_out_back(tt / 0.5)
            al = clamp(tt / 0.25, 0, 1)
            cx = W / 2 + (i - 1) * (CW + GAP)
            x = cx - CW / 2
            sel = (i == self.card_sel)
            y = TOP + (1 - kk) * 150 - (12 if sel else 0)
            rect = pygame.Rect(int(x), int(y), CW, CH)
            self.card_rects.append(pygame.Rect(int(x), TOP - 12, CW, CH + 12))
            if sel or rar == 'legend':
                blit_glow(scr, cx, y + CH / 2, 250, rc, 0.2 if sel else 0.12)
            panel = self._card_panel(rar)
            panel.set_alpha(int(255 * al))
            scr.blit(panel, rect)
            scr.set_clip(rect)
            if sel or rar == 'legend':                                     # holographic shine sweep
                shine = self._card_shine()
                ph = (t * (0.9 if sel else 0.5) + i * 0.3) % 1.6
                sx = rect.left - 120 + ph * (CW + 240)
                scr.blit(shine, (sx, rect.top - 60), special_flags=BLEND_ADD)
            if rar in ('epic', 'legend'):                                  # rising sparkles
                for k in range(8 if rar == 'epic' else 13):
                    spx = rect.left + 14 + (k * 37 + sin(t * 0.9 + k * 2.1) * 20) % (CW - 28)
                    spy = rect.bottom - ((t * 36 + k * 61) % (CH - 20)) - 6
                    pygame.draw.circle(scr, mulc(rc, (0.35 + 0.65 * (0.5 + 0.5 * sin(t * 3 + k))) * al), (spx, spy), 2)
            scr.set_clip(None)
            bw = 4 if sel else (3 if rar in ('epic', 'legend') else 2)
            if rar in ('rare', 'epic', 'legend'):
                pygame.draw.rect(scr, mulc(rc, 0.28 * al), rect.inflate(8, 8), 2, border_radius=19)
            pygame.draw.rect(scr, mulc(rc, (1.0 if sel else 0.75) * al), rect, bw, border_radius=16)
            if rar in ('epic', 'legend'):
                for sx_, sy_, dx_, dy_ in ((rect.left, rect.top, 1, 1), (rect.right, rect.top, -1, 1),
                                           (rect.left, rect.bottom, 1, -1), (rect.right, rect.bottom, -1, -1)):
                    pygame.draw.line(scr, mulc(rc, al), (sx_ + dx_ * 4, sy_ + dy_ * 22), (sx_ + dx_ * 4, sy_ + dy_ * 4), 3)
                    pygame.draw.line(scr, mulc(rc, al), (sx_ + dx_ * 4, sy_ + dy_ * 4), (sx_ + dx_ * 22, sy_ + dy_ * 4), 3)
            # rarity banner
            draw_text(scr, RARITY[rar]['name'] if cid in UPG or cid in EVOS else 'SPECIAL', 22, rc, cx, y + 26, 'center', k=al, glow=0.8)
            for sgn in (-1, 1):
                gx = cx + sgn * 92
                pygame.draw.polygon(scr, mulc(rc, al), poly_pts(gx, y + 26, 6, 4, 0))
                pygame.draw.line(scr, mulc(rc, 0.5 * al), (gx + sgn * 12, y + 26), (gx + sgn * 40, y + 26), 1)
            # medallion
            mcx, mcy = cx, y + 124
            R = 60
            rot = t * (1.1 if sel else 0.5)
            for k in range(6):
                a0 = rot + k * TAU / 6
                pygame.draw.arc(scr, mulc(rc, 0.9 * al), (mcx - R, mcy - R, R * 2, R * 2), a0, a0 + 0.78, 3)
            pygame.draw.circle(scr, (7, 9, 20), (mcx, mcy), R - 10)
            pygame.draw.circle(scr, mulc(col, 0.45 * al), (mcx, mcy), R - 10, 2)
            blit_glow(scr, mcx, mcy, 74, col, 0.22 * al)
            draw_icon(scr, cid, mcx, mcy + 2 * sin(t * 2 + i), 33 * (1.14 if sel else 1.0), mulc(col, al), t)
            # name and tags
            nm = meta['name']
            draw_text(scr, nm, 33 if len(nm) <= 15 else 28, WHITE, cx, y + 214, 'center', k=al, glow=0.6)
            if cid in UPG:
                lv = p.lv(cid)
                tag = 'NEW' if lv == 0 else 'LV %d > %d' % (lv, lv + 1)
            elif cid in EVOS:
                tag = 'FUSION'
            else:
                tag = 'BONUS'
            chip = pygame.Rect(0, 0, 232, 24)
            chip.center = (cx, y + 246)
            pygame.draw.rect(scr, mulc(rc, 0.35 * al), chip, 1, border_radius=12)
            draw_text(scr, '%s    %s' % (meta['cat'], tag), 18, mulc(rc, 0.9), cx, y + 246, 'center', k=al, glow=0)
            for li, line in enumerate(textwrap.wrap(meta['desc'], 26)[:3]):
                draw_text(scr, line, 24, (192, 205, 230), cx, y + 280 + li * 25, 'center', k=al * 0.95, glow=0)
            # stat preview / fusion recipe
            box = pygame.Rect(0, 0, 262, 40)
            box.center = (cx, y + 372)
            pygame.draw.rect(scr, (14, 18, 36), box, border_radius=8)
            pygame.draw.rect(scr, mulc(rc, 0.4 * al), box, 1, border_radius=8)
            pv = upgrade_preview(cid, p) if cid in UPG else None
            if pv:
                draw_text(scr, pv[0], 17, (150, 165, 195), box.left + 10, box.centery, 'midleft', k=al, glow=0)
                draw_text(scr, pv[2], 24, (120, 255, 160), box.right - 10, box.centery, 'midright', k=al, glow=0)
                draw_text(scr, pv[1], 20, (150, 160, 180), box.right - 14 - get_font(24).size(pv[2])[0] - 26, box.centery, 'midright', k=al, glow=0)
                ax = box.right - 14 - get_font(24).size(pv[2])[0] - 14
                pygame.draw.polygon(scr, mulc((120, 255, 160), al), [(ax - 8, box.centery - 5), (ax, box.centery), (ax - 8, box.centery + 5)])
            elif cid in EVOS:
                rq = '  +  '.join('%s %d' % (UPG[a]['name'].split()[0], b) for a, b in EVOS[cid]['req'].items())
                draw_text(scr, rq, 17, mulc(rc, 0.95), box.centerx, box.centery, 'center', k=al, glow=0)
            else:
                draw_text(scr, 'ONE-TIME BONUS', 18, (170, 185, 215), box.centerx, box.centery, 'center', k=al, glow=0)
            # level pips
            if cid in UPG:
                mx = UPG[cid]['max']
                lv = p.lv(cid)
                tw = mx * 16 - 6
                for k in range(mx):
                    px = cx - tw / 2 + k * 16
                    r_ = pygame.Rect(int(px), int(y + 408), 10, 10)
                    if k < lv:
                        pygame.draw.rect(scr, mulc(col, al), r_)
                    elif k == lv:
                        pygame.draw.rect(scr, mulc(WHITE, (0.5 + 0.5 * sin(t * 6)) * al), r_)
                        pygame.draw.rect(scr, mulc(col, al), r_, 1)
                    else:
                        pygame.draw.rect(scr, mulc(col, 0.3 * al), r_, 1)
            draw_text(scr, '[%d]' % (i + 1), 20, mulc(rc, 0.6), rect.right - 24, rect.bottom - 18, 'center', k=al, glow=0)
        # reroll button
        rr = pygame.Rect(0, 0, 330, 40)
        rr.center = (W / 2, TOP + CH + 52)
        self.reroll_rect = rr
        can = self.rerolls > 0 and self.card_t > 0.5
        hov = can and rr.collidepoint(pygame.mouse.get_pos())
        bc = (255, 220, 120) if can else (90, 98, 120)
        pygame.draw.rect(scr, mulc(bc, 0.2 if hov else 0.08), rr, border_radius=10)
        pygame.draw.rect(scr, mulc(bc, 1.0 if hov else 0.7), rr, 2, border_radius=10)
        draw_text(scr, 'REROLL  [R]    x%d' % self.rerolls, 26, bc, rr.centerx, rr.centery, 'center', glow=0.7 if can else 0)
        draw_text(scr, 'CLICK A CARD   -   KEYS 1 2 3   -   A / D + ENTER', 20, (120, 134, 170), W / 2, H - 22, 'center', glow=0)


class SettingsMixin:
    VIS = 10
    ROWH = 37

    # ---- navigation ----
    def set_rows(self):
        return [r for r in ROWS if r['tab'] == TABS[self.set_tab]]

    def first_sel(self):
        for i, r in enumerate(self.set_rows()):
            if r['kind'] not in ('header', 'info'):
                return i
        return 0

    def open_settings(self):
        self.set_from = 'pause' if self.state == 'pause' else 'title'
        self.state = 'settings'
        self.set_sel = self.first_sel()
        self.set_scroll = 0
        self.set_slot = 0
        self.listen = None
        self.drag = None
        self.audio.play('click', 0.6)

    def close_settings(self):
        self.listen = None
        self.drag = None
        self.save()
        self.state = self.set_from
        self.menu_sel = 1 if self.set_from == 'title' else 2
        self.fade = 0.0
        self.audio.play('click', 0.5)

    def move_sel(self, d):
        rows = self.set_rows()
        i = self.set_sel
        for _ in range(len(rows)):
            i = (i + d) % len(rows)
            if rows[i]['kind'] not in ('header', 'info'):
                break
        self.set_sel = i
        if i < self.set_scroll:
            self.set_scroll = i
        elif i >= self.set_scroll + self.VIS:
            self.set_scroll = i - self.VIS + 1
        if self.set_scroll > 0 and i - self.set_scroll == 0 and rows[i - 1]['kind'] == 'header':
            self.set_scroll = max(0, i - 1)
        self.set_scroll = int(clamp(self.set_scroll, 0, max(0, len(rows) - self.VIS)))
        self.audio.play('click', 0.25)

    def switch_tab(self, d):
        self.set_tab = (self.set_tab + d) % len(TABS)
        self.set_sel = self.first_sel()
        self.set_scroll = 0
        self.set_slot = 0
        self.listen = None
        self.audio.play('click', 0.4)

    # ---- value editing ----
    def adjust(self, r, d):
        k, key = r['kind'], r['key']
        if k == 'toggle':
            self.cfg[key] = not self.cfg[key]
        elif k == 'choice':
            self.cfg[key] = (self.cfg[key] + d) % len(r['spec'])
        elif k == 'slider':
            lo, hi, st, _ = r['spec']
            self.cfg[key] = int(clamp(self.cfg[key] + d * st, lo, hi))
        elif k == 'bind':
            self.set_slot = (self.set_slot + (1 if d > 0 else -1)) % 2
            return
        else:
            return
        self.cfg_changed(key)

    def cfg_changed(self, key):
        c = self.cfg
        if key == 'preset':
            name = PRESET_NAMES[c['preset']]
            if name != 'CUSTOM':
                apply_preset(c, name)
        elif key in PRESET_KEYS:
            c['preset'] = detect_preset(c)
        self.apply_cfg()
        self.audio.play('click', 0.3)

    def set_slider_x(self, r, rect, x):
        lo, hi, st, _ = r['spec']
        f = clamp((x - rect.left) / float(rect.width), 0.0, 1.0)
        v = lo + round(f * (hi - lo) / float(st)) * st
        v = int(clamp(v, lo, hi))
        if v != self.cfg[r['key']]:
            self.cfg[r['key']] = v
            self.cfg_changed(r['key'])

    def activate_row(self, r):
        k = r['kind']
        if k in ('toggle', 'choice'):
            self.adjust(r, 1)
        elif k == 'button':
            self.run_button(r['spec'])
        elif k == 'bind':
            self.listen = (r['spec'], self.set_slot)
            self.audio.play('click', 0.5)

    def run_button(self, name):
        c = self.cfg
        if name == 'reset_gfx':
            apply_preset(c, 'HIGH')
            for k in ('auto_perf', 'auto_fps', 'fps_cap', 'shake', 'hitstop', 'flash'):
                c[k] = DEFAULTS[k]
        elif name == 'reset_audio':
            for k in ('master', 'music', 'sfx', 'mute'):
                c[k] = DEFAULTS[k]
        elif name == 'reset_game':
            for r in ROWS:
                if r['tab'] == 'GAMEPLAY' and r['key']:
                    c[r['key']] = DEFAULTS[r['key']]
        elif name == 'reset_controls':
            self.binds = sanitize_binds(None)
        elif name == 'reset_all':
            c.update(DEFAULTS)
            self.binds = sanitize_binds(None)
        c['preset'] = detect_preset(c)
        self.apply_cfg()
        self.toast('DEFAULTS RESTORED')
        self.audio.play('select', 0.6)

    def finish_bind(self, code):
        action, slot = self.listen
        self.listen = None
        for a in ACTIONS:
            for s in (0, 1):
                if self.binds[a][s] == code and not (a == action and s == slot):
                    self.binds[a][s] = None
                    self.toast('%s UNBOUND FROM %s' % (key_label(code), ACTION_LABEL[a]))
        self.binds[action][slot] = code
        self.audio.play('select', 0.7)

    # ---- input ----
    def settings_key(self, e):
        k = e.key
        if self.listen:
            if k == pygame.K_ESCAPE:
                self.listen = None
            elif k in (pygame.K_DELETE, pygame.K_BACKSPACE):
                a, s = self.listen
                self.binds[a][s] = None
                self.listen = None
            elif k in RESERVED_KEYS:
                self.toast('THAT KEY IS RESERVED')
            else:
                self.finish_bind(k)
            return
        rows = self.set_rows()
        r = rows[self.set_sel]
        if k == pygame.K_ESCAPE:
            self.close_settings()
        elif k in (pygame.K_UP, pygame.K_w):
            self.move_sel(-1)
        elif k in (pygame.K_DOWN, pygame.K_s):
            self.move_sel(1)
        elif k in (pygame.K_LEFT, pygame.K_a):
            self.adjust(r, -1)
        elif k in (pygame.K_RIGHT, pygame.K_d):
            self.adjust(r, 1)
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.activate_row(r)
        elif k == pygame.K_TAB:
            self.switch_tab(-1 if pygame.key.get_mods() & pygame.KMOD_SHIFT else 1)
        elif k in (pygame.K_PAGEUP, pygame.K_q):
            self.switch_tab(-1)
        elif k in (pygame.K_PAGEDOWN, pygame.K_e):
            self.switch_tab(1)
        elif k in (pygame.K_DELETE, pygame.K_BACKSPACE) and r['kind'] == 'bind':
            self.binds[r['spec']][self.set_slot] = None

    def settings_click(self, e):
        if self.listen:
            if e.button in (1, 2, 3):
                self.finish_bind(-e.button)
            return
        if e.button != 1:
            return
        for rect, typ, i, extra in reversed(self.set_hits):
            if not rect.collidepoint(e.pos):
                continue
            rows = self.set_rows()
            if typ == 'back':
                self.close_settings()
            elif typ == 'tab':
                if i != self.set_tab:
                    self.switch_tab(i - self.set_tab)
            else:
                self.set_sel = i
                r = rows[i]
                if typ == 'left':
                    self.adjust(r, -1)
                elif typ == 'right':
                    self.adjust(r, 1)
                elif typ == 'track':
                    self.drag = (i, rect)
                    self.set_slider_x(r, rect, e.pos[0])
                elif typ == 'slot':
                    self.set_slot = extra
                    self.listen = (r['spec'], extra)
                    self.audio.play('click', 0.5)
                elif typ == 'row':
                    self.activate_row(r)
            return

    def settings_motion(self, e):
        if self.drag is not None:
            i, rect = self.drag
            rows = self.set_rows()
            if i < len(rows):
                self.set_slider_x(rows[i], rect, e.pos[0])
            return
        if self.listen:
            return
        for rect, typ, i, extra in reversed(self.set_hits):
            if typ == 'row' and rect.collidepoint(e.pos):
                if self.set_sel != i:
                    self.set_sel = i
                break

    # ---- drawing ----
    def draw_settings(self, scr):
        self.dim(scr, 190)
        acc = self.pal_accent()
        t = self.ui_t
        PX, PY, PW, PH = 130, 34, 1020, 652
        if 'setpanel' not in self.card_cache:
            s = pygame.Surface((PW, PH), pygame.SRCALPHA)
            pygame.draw.rect(s, (8, 11, 24, 238), (0, 0, PW, PH), border_radius=18)
            self.card_cache['setpanel'] = s
        scr.blit(self.card_cache['setpanel'], (PX, PY))
        pygame.draw.rect(scr, mulc(acc, 0.55), (PX, PY, PW, PH), 2, border_radius=18)
        hits = []
        draw_text(scr, 'SETTINGS', 52, WHITE, W / 2, PY + 36, 'center')
        back = pygame.Rect(PX + 20, PY + 16, 110, 36)
        bh = back.collidepoint(pygame.mouse.get_pos())
        pygame.draw.rect(scr, mulc(acc, 0.25 if bh else 0.1), back, border_radius=8)
        pygame.draw.rect(scr, mulc(acc, 0.8), back, 1, border_radius=8)
        draw_text(scr, 'BACK', 22, acc, back.centerx + 8, back.centery, 'center', glow=0.4)
        pygame.draw.polygon(scr, acc, [(back.left + 20, back.centery), (back.left + 30, back.centery - 7), (back.left + 30, back.centery + 7)])
        hits.append((back, 'back', 0, None))
        # tabs
        tw = (PW - 80) // len(TABS)
        for n, name in enumerate(TABS):
            tr = pygame.Rect(PX + 40 + n * tw, PY + 82, tw, 38)
            on = n == self.set_tab
            hov = tr.collidepoint(pygame.mouse.get_pos())
            draw_text(scr, name, 28 if on else 25, acc if on else ((190, 200, 225) if hov else (125, 138, 168)), tr.centerx, tr.centery, 'center', glow=0.9 if on else 0)
            if on:
                pygame.draw.line(scr, acc, (tr.left + 20, tr.bottom), (tr.right - 20, tr.bottom), 3)
            hits.append((tr, 'tab', n, None))
        pygame.draw.line(scr, mulc(acc, 0.3), (PX + 30, PY + 124), (PX + PW - 30, PY + 124), 1)
        rows = self.set_rows()
        ry0 = PY + 152
        vx_c = PX + 790
        for n in range(self.VIS):
            i = self.set_scroll + n
            if i >= len(rows):
                break
            r = rows[i]
            y = ry0 + n * self.ROWH
            kind = r['kind']
            if kind == 'header':
                draw_text(scr, r['label'], 20, mulc(acc, 0.85), PX + 52, y + 6, 'midleft', glow=0.4)
                pygame.draw.line(scr, mulc(acc, 0.25), (PX + 52, y + 19), (PX + PW - 52, y + 19), 1)
                continue
            if kind == 'info':
                draw_text(scr, r['label'], 19, (150, 165, 195), PX + PW / 2, y, 'center', glow=0)
                continue
            sel = (i == self.set_sel)
            rr = pygame.Rect(PX + 34, y - 17, PW - 68, 34)
            hits.append((rr, 'row', i, None))
            if sel:
                pygame.draw.rect(scr, mulc(acc, 0.14), rr, border_radius=7)
                pygame.draw.rect(scr, mulc(acc, 0.75), rr, 1, border_radius=7)
                pygame.draw.rect(scr, acc, (rr.left + 4, rr.top + 7, 4, rr.height - 14), border_radius=2)
            draw_text(scr, r['label'], 25, WHITE if sel else (170, 182, 208), PX + 60, y, 'midleft', glow=0.5 if sel else 0)
            if kind == 'toggle':
                on = self.cfg[r['key']]
                pill = pygame.Rect(0, 0, 58, 24)
                pill.center = (vx_c, y)
                pygame.draw.rect(scr, mulc(acc, 0.55) if on else (36, 42, 62), pill, border_radius=12)
                pygame.draw.rect(scr, acc if on else (90, 100, 125), pill, 2, border_radius=12)
                pygame.draw.circle(scr, WHITE if on else (130, 140, 165), (pill.right - 13 if on else pill.left + 13, y), 8)
                draw_text(scr, 'ON' if on else 'OFF', 20, acc if on else (120, 130, 155), pill.right + 34, y, 'center', glow=0)
                hits.append((pill.inflate(20, 10), 'row', i, None))
            elif kind == 'choice':
                v = self.cfg[r['key']]
                txt = r['spec'][v]
                col = (255, 220, 110) if (r['key'] == 'preset' and txt == 'CUSTOM') else acc
                tr = draw_text(scr, txt, 25, col, vx_c, y, 'center', glow=0.7)
                for sgn in (-1, 1):
                    ax = vx_c + sgn * (max(tr.width / 2, 40) + 26)
                    ar = pygame.Rect(0, 0, 34, 30)
                    ar.center = (ax, y)
                    pygame.draw.polygon(scr, acc if sel else mulc(acc, 0.55), [(ax - sgn * 5, y - 9), (ax + sgn * 6, y), (ax - sgn * 5, y + 9)])
                    hits.append((ar, 'left' if sgn < 0 else 'right', i, None))
            elif kind == 'slider':
                lo, hi, st, suf = r['spec']
                v = self.cfg[r['key']]
                track = pygame.Rect(vx_c - 120, y - 4, 210, 8)
                f = (v - lo) / float(hi - lo)
                pygame.draw.rect(scr, (36, 42, 62), track, border_radius=4)
                pygame.draw.rect(scr, mulc(acc, 0.9), (track.left, track.top, int(track.width * f), track.height), border_radius=4)
                kx = track.left + track.width * f
                pygame.draw.circle(scr, WHITE, (kx, y), 9)
                pygame.draw.circle(scr, acc, (kx, y), 9, 2)
                draw_text(scr, '%d%s' % (v, suf), 24, acc, track.right + 22, y, 'midleft', glow=0.5)
                hits.append((track.inflate(20, 22), 'track', i, None))
            elif kind == 'button':
                draw_text(scr, 'PRESS ENTER' if sel else '', 20, mulc(acc, 0.8), vx_c, y, 'center', glow=0)
            elif kind == 'bind':
                b = self.binds[r['spec']]
                for s in (0, 1):
                    br = pygame.Rect(0, 0, 196, 28)
                    br.center = (vx_c - 106 + s * 212, y)
                    listening = self.listen == (r['spec'], s)
                    cur = sel and self.set_slot == s
                    pygame.draw.rect(scr, (255, 220, 110) if listening else (mulc(acc, 0.2) if cur else (20, 26, 46)), br, 0 if listening else 0, border_radius=6)
                    pygame.draw.rect(scr, acc if cur else (70, 80, 105), br, 2 if cur else 1, border_radius=6)
                    lab = '...' if listening else key_label(b[s])
                    draw_text(scr, lab, 20, (10, 10, 10) if listening else (WHITE if b[s] is not None else (110, 120, 145)), br.centerx, br.centery, 'center', glow=0)
                    hits.append((br, 'slot', i, s))
        # scroll hints
        if self.set_scroll > 0:
            pygame.draw.polygon(scr, acc, [(PX + PW - 40, ry0 - 18), (PX + PW - 30, ry0 - 18), (PX + PW - 35, ry0 - 26)])
        if self.set_scroll + self.VIS < len(rows):
            by = ry0 + self.VIS * self.ROWH - 12
            pygame.draw.polygon(scr, acc, [(PX + PW - 40, by), (PX + PW - 30, by), (PX + PW - 35, by + 8)])
        self.set_hits = hits
        # description + footer
        r = rows[self.set_sel]
        for li, line in enumerate(textwrap.wrap(r['desc'], 92)[:2]):
            draw_text(scr, line, 22, (170, 186, 218), PX + PW / 2, PY + PH - 80 + li * 24, 'center', glow=0)
        draw_text(scr, 'UP / DOWN SELECT    LEFT / RIGHT CHANGE    TAB / Q E CHANGE PAGE    ESC BACK', 19, (110, 124, 158),
                  PX + PW / 2, PY + PH - 26, 'center', glow=0)
        if self.listen:
            self.dim(scr, 200)
            a, s = self.listen
            draw_text(scr, 'PRESS A KEY OR MOUSE BUTTON', 44, (255, 220, 110), W / 2, 300, 'center')
            draw_text(scr, '%s   -   SLOT %d' % (ACTION_LABEL[a], s + 1), 30, WHITE, W / 2, 354, 'center', glow=0.6)
            draw_text(scr, 'ESC  CANCEL        DEL  CLEAR SLOT', 22, (150, 165, 195), W / 2, 404, 'center', glow=0)


class ViewMixin:
    """World, title and cursor drawing."""

    def draw_world(self):
        s = self.rend.scene
        c = self.cfg
        cx, cy = self.player.x, self.player.y
        if c['nebula']:
            self.nebula.draw(s, self.ui_t, cx, cy)
        else:
            s.fill((4, 5, 11))
        n = STAR_COUNTS[c['stars']]
        if n:
            self.stars.draw(s, self.ui_t, cx, cy, n)
        if self.grid.enabled:
            self.grid.draw(s, ci(self.pal['grid']), ci(self.pal['accent']), self.grid_hl, self.grid_glow)
        self.draw_arena(s)
        self.draw_entities(s)
        self.fx.draw(s)

    def draw_title(self, scr):
        t = self.ui_t
        jit = 0
        if int(t * 60) % 110 < 3:
            jit = random.randint(-7, 7)
        k = 0.95 + 0.05 * sin(t * 3)
        txt = 'NEON RIFT'
        draw_text(scr, txt, 190, (255, 40, 90), W / 2 - 5 + jit, 118, k=0.85, glow=0.0)
        draw_text(scr, txt, 190, (0, 200, 255), W / 2 + 5 - jit, 118, k=0.85, glow=0.0)
        draw_text(scr, txt, 190, (255, 255, 255), W / 2, 118, k=k)
        draw_text(scr, 'T H E   C O L L A P S E   I S   C O M I N G', 28, self.pal_accent(), W / 2, 216, 'center', glow=0.8)
        if self.hi:
            draw_text(scr, 'BEST  ' + format(self.hi, ','), 26, (255, 230, 120), W / 2, 258, 'center', glow=0.7)
        self.draw_menu(scr, 452, 52, 34)
        draw_text(scr, 'ATTRACT MODE - THE AI PILOT IS PLAYING', 18, (120, 134, 170), W / 2, H - 56, 'center', glow=0)
        draw_text(scr, 'WASD MOVE    MOUSE AIM / FIRE    SPACE DASH    RMB BOMB    ESC PAUSE    F11 FULLSCREEN',
                  20, (130, 142, 175), W / 2, H - 26, 'center', glow=0)
        if not self.audio.ok:
            draw_text(scr, 'AUDIO UNAVAILABLE', 20, (200, 100, 100), 20, H - 26, 'midleft', glow=0)

    def draw_cursor(self, scr):
        mx, my = pygame.mouse.get_pos()
        c = self.cfg
        playing = self.state == 'play' or self.demo_active()
        ccol = c['cross_col']
        if ccol == 0:
            col = (255, 255, 255) if self.state == 'play' else self.pal_accent()
        else:
            col = CROSS_RGB[ccol]
        if self.demo_active() and self.state == 'title':
            col = self.pal_accent()
        sty = c['crosshair'] if self.state == 'play' else 0
        r = 11 + (2 * sin(self.ui_t * 6) if self.state == 'play' else 0)
        if sty == 0:
            pygame.draw.circle(scr, col, (mx, my), int(r), 2)
            for i in range(4):
                a = i * PI / 2 + (PI / 4 if not playing or self.state != 'play' else 0)
                pygame.draw.line(scr, col, (mx + cos(a) * (r + 3), my + sin(a) * (r + 3)), (mx + cos(a) * (r + 10), my + sin(a) * (r + 10)), 2)
            pygame.draw.circle(scr, col, (mx, my), 2)
        elif sty == 1:
            for i in range(4):
                a = i * PI / 2
                pygame.draw.line(scr, col, (mx + cos(a) * 6, my + sin(a) * 6), (mx + cos(a) * 17, my + sin(a) * 17), 2)
            pygame.draw.circle(scr, col, (mx, my), 1)
        elif sty == 2:
            pygame.draw.circle(scr, col, (mx, my), 4)
            pygame.draw.circle(scr, mulc(col, 0.5), (mx, my), 9, 1)
        else:
            for sx_, sy_ in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                px, py = mx + sx_ * 14, my + sy_ * 14
                pygame.draw.line(scr, col, (px, py), (px - sx_ * 8, py), 2)
                pygame.draw.line(scr, col, (px, py), (px, py - sy_ * 8), 2)
            pygame.draw.circle(scr, col, (mx, my), 2)

    def draw(self):
        self.draw_world()
        self.rend.present(self)
        scr = self.screen
        st = self.state
        ox, oy = self.shake_off
        in_title = (st == 'title') or (st == 'settings' and self.set_from == 'title')
        if in_title:
            if st == 'title':
                self.draw_title(scr)
        else:
            if st != 'gameover':
                self.draw_hud(scr)
            self.fx.draw_floats(scr, ox, oy)
            if st in ('play', 'upgrade'):
                self.draw_banners(scr)
            if st == 'pause':
                self.draw_pause(scr)
            elif st == 'upgrade':
                self.draw_cards(scr)
            elif st == 'gameover':
                self.draw_gameover(scr)
        if st == 'settings':
            self.draw_settings(scr)
        if self.flash > 0.03:
            v = int(150 * clamp(self.flash, 0, 1) * self.cfg['flash'] / 100.0 * self.fx_k)
            v = v // 12 * 12
            if v > 2:
                fill_blend(scr, (v, v, v), BLEND_ADD)
        y = H - 64
        for tx, _ in self.toasts:
            draw_text(scr, tx, 22, (255, 220, 140), 36, y, 'midleft', glow=0)
            y -= 24
        if self.fade > 0.01:
            self.dim(scr, int(255 * self.fade))
        self.draw_cursor(scr)
        pygame.display.flip()


# ------------------------------------------------------------------------------
# 10. GAME
# ------------------------------------------------------------------------------
class Game(ConfigMixin, InputMixin, DemoMixin, CardsMixin, SettingsMixin, ViewMixin):
    def __init__(self, screen):
        self.screen = screen
        self.clock = pygame.time.Clock()
        saved = load_settings()
        self.cfg = CFG
        CFG.clear()
        CFG.update(sanitize_cfg(saved.get('cfg')))
        CFG['preset'] = detect_preset(CFG) if CFG['preset'] != 5 else 5
        self.binds = sanitize_binds(saved.get('binds'))
        hi = saved.get('hi', 0)
        self.hi = int(hi) if isinstance(hi, (int, float)) else 0
        self.rend = Renderer(screen)
        self.audio = Audio()
        self.grid = Grid(40)
        self.stars = Stars()
        self.nebula = Nebula()
        self.fx = FX()
        self.pal = {k: list(PALETTES[0][k]) for k in ('grid', 'accent', 'neb1', 'neb2')}
        self.pal_target = PALETTES[0]
        self.new_hi = False
        self.state = 'title'
        self.running = True
        self.ui_t = 0.0
        self.t = 0.0
        self.acc = 0.0
        self.ts = 1.0
        self.slow = [1.0, 0.0]
        self.shake = 0.0
        self.shake_off = (0, 0)
        self.aberr = 0.0
        self.zoom = 0.0
        self.grain = 0.0
        self.flash = 0.0
        self.hitstop = 0
        self.banners = []
        self.toasts = []
        self.keys = pygame.key.get_pressed()
        self.want_dash = False
        self.want_bomb = False
        self.inp = dict(mx=0.0, my=0.0, aim=0.0, fire=False)
        self.joy = None
        self.rt_prev = False
        self.menu_sel = 0
        self.menu_rects = []
        self.card_rects = []
        self.card_cache = {}
        self.reroll_rect = pygame.Rect(0, 0, 0, 0)
        self.rerolls = 2
        self.debug = False
        self.fade = 1.0
        self.go_t = 0.0
        self.effects_on = True
        self.fx_k = 1.0
        self.fps_cap = 60
        self.grid_hl = True
        self.grid_glow = False
        self.diff = (1.0, 1.0, 0)
        self.ft_acc = 0.0
        self.ft_n = 0
        self.last_adapt = 0.0
        self.fps_avg = 60.0
        self.black = pygame.Surface((W, H))
        self.pick_idx = 0
        self.pick_t = 0.0
        self.demo = False
        self.demo_t = 0.0
        self.set_from = 'title'
        self.set_tab = 0
        self.set_sel = 1
        self.set_scroll = 0
        self.set_slot = 0
        self.set_hits = []
        self.listen = None
        self.drag = None
        self.apply_cfg()
        self.reset_world()
        self.start_demo()
        pygame.mouse.set_visible(False)
        try:
            pygame.joystick.init()
            if pygame.joystick.get_count() > 0:
                self.init_joy(0)
        except Exception:                                 # noqa
            pass

    # ---------------------------------------------------------------- setup
    def reset_world(self):
        self.player = Player(self)
        self.enemies = []
        self.new_enemies = []
        self.bullets = []
        self.ebullets = []
        self.shards = []
        self.spawns = []
        self.beams = []
        self.shocks = []
        self.mines = []
        self.rerolls = 2
        self.hash = {}
        self.fx.clear()
        self.director = Director(self)
        self.boss = None
        self.wave = 0
        self.score = 0
        self.disp_score = 0.0
        self.kills = 0
        self.chain = 0
        self.mult = 1.0
        self.combo_t = 0.0
        self.max_chain = 0
        self.max_mult = 1.0
        self.combo_pop = 0.0
        self.vacuum = False
        self.dead_t = 0.0
        self.seq = []
        self.vamp_count = 0
        self.cards = []
        self.card_t = 0.0
        self.card_sel = -1
        self.pending_levels = 0
        self.play_time = 0.0
        self.t = 0.0
        self.banners = []
        self.hitstop = 0
        self.frame_i = 0
        self.want_dash = self.want_bomb = False
        self.set_tier(0)

    def start_game(self):
        self.reset_world()
        self.demo = False
        self.state = 'play'
        self.fade = 1.0
        self.new_hi = False
        self.director.timer = 1.4
        self.audio.play('select', 0.8)
        self.grid.impulse(W / 2, H / 2, 600, -30)
        self.fx.ring(W / 2, H / 2, 600, 0.9, self.pal_accent(), 4)

    def to_title(self):
        self.start_demo()
        self.state = 'title'
        self.menu_sel = 0
        self.save()

    def init_joy(self, idx=0):
        try:
            n = pygame.joystick.get_count()
            if n > 0:
                j = pygame.joystick.Joystick(idx if idx < n else 0)
                j.init()
                self.joy = j
        except Exception:                                 # noqa
            self.joy = None

    # ---------------------------------------------------------------- palette
    def set_tier(self, tier):
        new = PALETTES[tier % len(PALETTES)]
        if new is not self.pal_target:
            self.pal_target = new
            self.nebula.start_fade(new['neb1'], new['neb2'])

    def pal_accent(self):
        return ci(self.pal['accent'])

    def update_palette(self, dt):
        k = min(1.0, dt * 1.4)
        for key, cur in self.pal.items():
            tgt = self.pal_target[key]
            for i in range(3):
                d = tgt[i] - cur[i]
                if abs(d) > 0.4:
                    cur[i] += d * k
        self.nebula.update(dt)

    # ---------------------------------------------------------------- feedback
    def shake_add(self, a):
        self.shake = min(42.0, self.shake + a * self.cfg['shake'] / 100.0)

    def slowmo(self, scale, dur):
        self.slow = [scale, dur]

    def banner(self, text, sub='', col=WHITE, dur=2.0):
        self.banners.append(dict(text=text, sub=sub, col=col, t=0.0, dur=dur))

    def stop(self, n):
        if self.cfg['hitstop'] and not self.demo:
            self.hitstop = max(self.hitstop, n)

    def toast(self, text):
        self.toasts.append([text, 3.0])

    def decay_fx(self):
        self.shake *= 0.88
        if self.shake < 0.25:
            self.shake = 0.0
        amp = self.shake
        self.shake_off = (int(random.uniform(-amp, amp)), int(random.uniform(-amp, amp))) if amp else (0, 0)
        self.aberr *= 0.88
        self.zoom *= 0.9
        self.grain *= 0.93
        self.flash *= 0.9

    def update_visuals(self, dt):
        self.fx.update(dt)
        self.grid.update()
        self.update_palette(dt)
        self.decay_fx()
        for b in self.banners:
            b['t'] += dt
        self.banners = [b for b in self.banners if b['t'] < b['dur']]
        for tt in self.toasts:
            tt[1] -= dt
        self.toasts = [tt for tt in self.toasts if tt[1] > 0]
        self.disp_score += (self.score - self.disp_score) * min(1.0, dt * 7.0)
        if self.score - self.disp_score < 1:
            self.disp_score = self.score
        if self.combo_pop > 0:
            self.combo_pop = max(0.0, self.combo_pop - dt * 3.0)
        if self.pick_t > 0:
            self.pick_t -= dt

    # ---------------------------------------------------------------- input
    # ---------------------------------------------------------------- menus
    # ---------------------------------------------------------------- spawning
    def ebullet(self, x, y, ang, speed, r=5, color=C_EBULLET, acc=0.0, turn=0.0):
        if len(self.ebullets) < 900:
            self.ebullets.append(EBullet(x, y, cos(ang) * speed, sin(ang) * speed, r, color, acc, turn))

    def ebullets_to_sparks(self):
        for b in self.ebullets[:70]:
            self.fx.add(b.x, b.y, random.uniform(-90, 90), random.uniform(-90, 90), 0.4, 2, b.color, 0.92, 1)
        self.ebullets = []

    def add_spawn(self, kind, x, y, delay=0.9):
        self.spawns.append(Spawn(kind, x, y, delay, {}))

    def rand_pos(self, min_d=300, margin=80):
        p = self.player
        x = y = 0.0
        for _ in range(25):
            x = random.uniform(ARENA.left + margin, ARENA.right - margin)
            y = random.uniform(ARENA.top + margin, ARENA.bottom - margin)
            if hyp(x - p.x, y - p.y) >= min_d:
                break
        return x, y

    def spawn_group(self, kind, n):
        cx, cy = self.rand_pos()
        for i in range(n):
            if n == 1:
                x, y = cx, cy
            else:
                a = i * TAU / n + random.random() * 0.3
                rr = 26 + n * 5
                x = clamp(cx + cos(a) * rr, ARENA.left + 30, ARENA.right - 30)
                y = clamp(cy + sin(a) * rr, ARENA.top + 30, ARENA.bottom - 30)
            self.add_spawn(kind, x, y, 0.9 + i * 0.04)
        self.audio.play('spawn', 0.4, 0.1)

    def spawn_boss(self, wave):
        kind = ('warden', 'hydra', 'archon', 'singularity', 'leviathan')[(wave // 5 - 1) % 5]
        b = Boss(self, kind, wave)
        self.boss = b
        self.new_enemies.append(b)
        self.banner('WARNING', b.name, b.color, 2.6)
        self.audio.play('warning', 0.9)
        self.shake_add(6)

    def update_spawns(self, dt):
        if not self.spawns:
            return
        keep = []
        for sp in self.spawns:
            sp.t -= dt
            if sp.t > 0:
                keep.append(sp)
                continue
            for e in make_enemy(sp.kind, sp.x, sp.y, max(1, self.wave)):
                self.new_enemies.append(e)
            col = KIND_COLOR[sp.kind]
            self.fx.ring(sp.x, sp.y, 50, 0.3, col, 2)
            self.fx.flash(sp.x, sp.y, 40, col, 0.2)
            self.fx.burst(sp.x, sp.y, col, 6, 120, 0.3)
        self.spawns = keep

    # ---------------------------------------------------------------- scoring & kills
    def add_xp(self, v):
        self.player.xp += v * self.player.scav

    def add_kill(self, base, x, y, col):
        p = self.player
        self.chain += 1
        self.combo_t = p.combo_time
        self.max_chain = max(self.max_chain, self.chain)
        old = self.mult
        self.mult = min(8.0, 1.0 + 0.5 * (self.chain // 6))
        if self.mult > old:
            self.combo_pop = 1.0
            if self.cfg['dmg_numbers']:
                self.fx.text(x, y - 30, 'x%.1f' % self.mult, (255, 230, 120), 36, 1.1)
            self.audio.play('select', 0.35, 0.1)
        self.max_mult = max(self.max_mult, self.mult)
        pts = int(base * self.mult)
        self.score += pts
        if self.cfg['dmg_numbers']:
            self.fx.text(x, y, '+%d' % pts, col, 22 if pts < 200 else 30, 0.8)
        if p.od_max:
            p.od = min(p.od_max, p.od + 0.05)
        v = p.lv('vamp')
        if v and self.chain >= 10:
            self.vamp_count += 1
            if self.vamp_count >= 50 - 15 * v:
                self.vamp_count = 0
                if p.hp < p.maxhp:
                    p.hp += 1
                    self.fx.text(p.x, p.y - 30, '+HULL', (255, 100, 130), 28, 1.0)
                    self.fx.ring(p.x, p.y, 80, 0.5, (255, 100, 130), 3)
        p.bomb_energy += base * 0.1 * p.bomb_gain
        if p.bomb_energy >= 100:
            if p.bomb_charges < 3:
                p.bomb_charges += 1
                p.bomb_energy -= 100
                self.fx.text(p.x, p.y - 44, 'BOMB READY', (255, 200, 80), 28, 1.2)
                self.audio.play('select', 0.7)
            else:
                p.bomb_energy = 100.0
        return pts

    def hit_enemy(self, e, dmg, x, y, crit=False):
        if e.dead:
            return
        if e.invuln:
            self.fx.burst(x, y, WHITE, 2, 140, 0.2, 2)
            self.audio.play('hit', 0.25, 0.05)
            return
        if e.shielded:
            dmg *= 0.4
        dmg *= e.dmg_mult
        e.hp -= dmg
        e.flash = 0.06
        if crit:
            self.fx.burst(x, y, (255, 230, 90), 6, 240, 0.35, 2)
            if self.cfg['dmg_numbers']:
                self.fx.text(x, y - 14, 'CRIT', (255, 230, 90), 24, 0.6)
        else:
            self.fx.burst(x, y, e.color, 3, 170, 0.35, 2)
        self.audio.play('hit', 0.3, 0.04)
        if e.hp <= 0:
            self.kill_enemy(e)

    def tick_burn(self, e, dt):
        e.burn_t -= dt
        if e.invuln:
            return
        e.hp -= e.burn_dps * dt * (0.5 if e.is_boss else 1.0)
        if random.random() < 0.35:
            self.fx.add(e.x + random.uniform(-e.r, e.r) * 0.6, e.y + random.uniform(-e.r, e.r) * 0.6,
                        random.uniform(-20, 20), -50, 0.45, 3, (255, 140, 40), 0.92, 1)
        if e.hp <= 0 and not e.dead:
            self.kill_enemy(e)

    def explode_at(self, x, y, r, dmg, skip, ignite=False):
        self.fx.ring(x, y, r, 0.25, (255, 170, 80), 2)
        self.fx.burst(x, y, (255, 170, 80), 5, 180, 0.3)
        self.audio.play('boom', 0.22, 0.06)
        for e in self.enemies:
            if e is skip or e.dead or e.spawn_t > 0 or e.ghost:
                continue
            rr = r + e.r
            if (e.x - x) ** 2 + (e.y - y) ** 2 < rr * rr:
                self.hit_enemy(e, dmg, e.x, e.y)
                if ignite and not e.dead:
                    e.burn_t = max(e.burn_t, 2.5)
                    e.burn_dps = max(e.burn_dps, 2.0)

    def drop_mine(self, x, y, dmg):
        if len(self.mines) >= 14:
            self.mines.pop(0)
        self.mines.append(Mine(x, y, dmg))
        self.fx.ring(x, y, 30, 0.3, (255, 210, 90), 2)

    def update_mines(self, dt):
        if not self.mines:
            return
        keep = []
        for m in self.mines:
            m.age += dt
            if m.age > m.life:
                continue
            hit = False
            if m.age > 0.5:
                for e in self.enemies:
                    if e.dead or e.spawn_t > 0 or e.ghost:
                        continue
                    rr = e.r + 26
                    if (e.x - m.x) ** 2 + (e.y - m.y) ** 2 < rr * rr:
                        hit = True
                        break
            if hit:
                col = (255, 210, 90)
                self.shocks.append(Shock(m.x, m.y, 800, 135, dmg=m.dmg, knock=260, color=col))
                self.fx.explosion(m.x, m.y, col, 1.0)
                self.grid.impulse(m.x, m.y, 160, 14)
                self.audio.play('boom', 0.5, 0.04)
                self.shake_add(3)
            else:
                keep.append(m)
        self.mines = keep

    def kill_enemy(self, e, silent=False):
        if e.dead:
            return
        e.dead = True
        pw = clamp(e.r / 16.0, 0.6, 3.0)
        if not silent:
            self.kills += 1
            self.add_kill(e.score, e.x, e.y, e.color)
        self.fx.explosion(e.x, e.y, e.color, pw)
        self.grid.impulse(e.x, e.y, 90 + e.r * 3, 6 + e.r * 0.5)
        self.audio.play('boom' if pw < 1.6 else 'boom_big', 0.45 + pw * 0.15, 0.03)
        self.spawn_shards(e.x, e.y, e.shards)
        if e.big:
            self.stop(3)
            self.shake_add(6)
        else:
            self.shake_add(1.2)
        e.on_death(self)
        if e.is_boss:
            self.boss_defeated(e)

    def spawn_shards(self, x, y, n, val=1):
        for _ in range(n):
            if len(self.shards) > 240:
                self.add_xp(val)
                continue
            a = random.uniform(0, TAU)
            s = random.uniform(80, 260)
            self.shards.append(Shard(x, y, cos(a) * s, sin(a) * s, val))

    def boss_defeated(self, e):
        self.boss = None
        for _ in range(3):
            for o in list(self.enemies) + list(self.new_enemies):
                if o is not e and not o.dead:
                    self.kill_enemy(o)
        self.ebullets_to_sparks()
        self.beams = []
        self.stop(10)
        self.slowmo(0.25, 1.6)
        self.flash = 1.0
        self.aberr = 14
        self.zoom = 0.06
        self.shake_add(30)
        self.spawn_shards(e.x, e.y, 40, 2)
        p = self.player
        p.bomb_charges = min(3, p.bomb_charges + 1)
        p.hp = min(p.maxhp, p.hp + 1)
        self.seq = [[i * 0.1, e.x + random.uniform(-70, 70), e.y + random.uniform(-70, 70), e.color,
                     random.uniform(0.8, 2.0)] for i in range(14)]
        self.banner('BOSS DESTROYED', '+%d' % (e.score * 1), (255, 230, 120), 2.6)
        self.audio.play('boom_boss', 1.0)
        self.grid.impulse(e.x, e.y, 700, 70)
        self.fx.ring(e.x, e.y, 900, 1.2, e.color, 8)

    def update_seq(self, dt):
        if not self.seq:
            return
        keep = []
        for s in self.seq:
            s[0] -= dt
            if s[0] <= 0:
                self.fx.explosion(s[1], s[2], s[3], s[4])
                self.audio.play('boom', 0.6, 0.02)
                self.shake_add(5)
                self.grid.impulse(s[1], s[2], 200, 15)
            else:
                keep.append(s)
        self.seq = keep

    def detonate_bomb(self, p):
        self.shocks.append(Shock(p.x, p.y, 1700, 1600, dmg=None, clear=True, color=WHITE,
                                 boss_frac=0.05 * p.bomb_gain))
        self.fx.ring(p.x, p.y, 700, 0.7, WHITE, 8)
        self.fx.ring(p.x, p.y, 500, 0.9, self.pal_accent(), 4)
        self.fx.flash(p.x, p.y, 300, WHITE, 0.4)
        self.audio.play('bomb', 1.0)
        self.shake_add(28)
        self.aberr = 12
        self.zoom = 0.05
        self.flash = 0.7
        self.grain = 1.0
        self.grid.impulse(p.x, p.y, 700, 60)
        self.slowmo(0.45, 0.3)

    def fire_rail(self, x, y, ang, dmg):
        x1, y1 = x + cos(ang) * 1700, y + sin(ang) * 1700
        for e in list(self.enemies):
            if e.dead or e.spawn_t > 0 or e.ghost:
                continue
            if seg_dist(e.x, e.y, x, y, x1, y1) < e.r + 8:
                self.hit_enemy(e, dmg, e.x, e.y)
        self.fx.rail(x, y, x1, y1, (255, 255, 255))
        self.fx.burst(x + cos(ang) * 30, y + sin(ang) * 30, WHITE, 12, 400, 0.4, ang=ang, arc=0.5)
        self.audio.play('rail', 0.8, 0.08)
        self.shake_add(4)

    def chain_lightning(self, src, dmg, jumps):
        cur = src
        visited = {src}
        col = (170, 140, 255)
        for _ in range(jumps):
            best, bd = None, 190 * 190
            for e in self.enemies:
                if e.dead or e in visited or e.spawn_t > 0 or e.ghost:
                    continue
                d2 = (e.x - cur.x) ** 2 + (e.y - cur.y) ** 2
                if d2 < bd:
                    best, bd = e, d2
            if best is None:
                break
            self.fx.bolt(cur.x, cur.y, best.x, best.y, col)
            self.audio.play('lightning', 0.3, 0.06)
            self.hit_enemy(best, dmg, best.x, best.y)
            visited.add(best)
            cur = best

    def on_player_hit(self, sx, sy):
        p = self.player
        self.shake_add(24)
        self.aberr = 10
        self.grain = 1.0
        self.flash = max(self.flash, 0.35)
        self.stop(6)
        self.slowmo(0.4, 0.3)
        self.chain = 0
        self.mult = 1.0
        self.combo_t = 0.0
        self.audio.play('hurt', 1.0)
        self.fx.burst(p.x, p.y, C_PLAYER, 30, 320, 0.6)
        self.fx.ring(p.x, p.y, 200, 0.5, (255, 100, 120), 5)
        self.grid.impulse(p.x, p.y, 260, 30)
        self.shocks.append(Shock(p.x, p.y, 900, 260, dmg=0, knock=420, clear=True, color=(255, 100, 120)))
        if p.thorns:
            self.shocks.append(Shock(p.x, p.y, 850, 190 + 45 * p.thorns, dmg=p.thorns_dmg, knock=300, color=(255, 170, 90)))

    def player_dies(self):
        p = self.player
        if p.phoenix > p.revived:                         # PHOENIX PROTOCOL: cheat death
            p.revived += 1
            p.hp = max(1, (p.maxhp + 1) // 2)
            p.inv = 3.0
            p.shield = p.shield_max
            self.shocks.append(Shock(p.x, p.y, 1700, 1600, dmg=None, clear=True, color=(255, 190, 70), boss_frac=0.08))
            self.fx.ring(p.x, p.y, 800, 0.9, (255, 190, 70), 8)
            self.fx.burst(p.x, p.y, (255, 190, 70), 60, 520, 1.0, 3)
            self.fx.flash(p.x, p.y, 320, (255, 190, 70), 0.5)
            self.banner('PHOENIX PROTOCOL', 'HULL RESTORED', (255, 190, 70), 2.2)
            self.audio.play('bomb', 1.0)
            self.shake_add(26)
            self.flash = 0.8
            self.grid.impulse(p.x, p.y, 700, 60)
            self.slowmo(0.4, 0.4)
            return
        p.dead = True
        self.dead_t = 0.0
        for i in range(3):
            self.fx.explosion(p.x + random.uniform(-14, 14), p.y + random.uniform(-14, 14), C_PLAYER, 2.2)
        self.fx.ring(p.x, p.y, 700, 1.0, WHITE, 6)
        self.fx.burst(p.x, p.y, WHITE, 60, 500, 1.0, 3)
        self.audio.play('boom_boss', 1.0)
        self.slowmo(0.3, 1.5)
        self.flash = 1.0
        self.shake_add(34)
        self.aberr = 16
        self.ebullets_to_sparks()
        self.grid.impulse(p.x, p.y, 600, 60)

    def to_gameover(self):
        self.state = 'gameover'
        self.go_t = 0.0
        self.menu_sel = 0
        self.new_hi = self.score > self.hi
        if self.new_hi:
            self.hi = self.score
            self.save()
        self.audio.play('gameover', 0.9)

    # ---------------------------------------------------------------- leveling
    def level_up(self):
        p = self.player
        p.xp -= p.xp_need
        p.level += 1
        p.xp_need = Player.need_for(p.level)
        self.pending_levels += 1

    # ---------------------------------------------------------------- simulation
    def hkey(self, x, y):
        return (int(x // CELL) + 4) * 64 + int(y // CELL) + 4

    def build_hash(self):
        h = {}
        for e in self.enemies:
            if e.dead or e.spawn_t > 0 or e.ghost:
                continue
            r = e.r + 9
            x0, x1 = int((e.x - r) // CELL), int((e.x + r) // CELL)
            y0, y1 = int((e.y - r) // CELL), int((e.y + r) // CELL)
            for cx in range(x0, x1 + 1):
                for cy in range(y0, y1 + 1):
                    k = (cx + 4) * 64 + cy + 4
                    lst = h.get(k)
                    if lst is None:
                        h[k] = [e]
                    else:
                        lst.append(e)
        self.hash = h

    def separate(self):
        if len(self.enemies) > 230:
            return
        for lst in self.hash.values():
            n = len(lst)
            if n < 2 or n > 14:
                continue
            for i in range(n - 1):
                a = lst[i]
                if not a.separate:
                    continue
                for j in range(i + 1, n):
                    b = lst[j]
                    if not b.separate:
                        continue
                    dx, dy = b.x - a.x, b.y - a.y
                    rr = (a.r + b.r) * 0.9
                    d2 = dx * dx + dy * dy
                    if 0 < d2 < rr * rr:
                        d = math.sqrt(d2)
                        push = (rr - d) * 0.22
                        nx, ny = dx / d, dy / d
                        a.x -= nx * push
                        a.y -= ny * push
                        b.x += nx * push
                        b.y += ny * push

    def apply_auras(self):
        shs = [e for e in self.enemies if e.kind == 'shielder' and not e.dead and e.spawn_t <= 0]
        if not shs and not self._had_shield:
            return
        for e in self.enemies:
            e.shielded = False
        self._had_shield = bool(shs)
        for s in shs:
            r2 = Shielder.AURA ** 2
            for e in self.enemies:
                if e is s or e.kind == 'shielder' or e.is_boss or e.dead:
                    continue
                if (e.x - s.x) ** 2 + (e.y - s.y) ** 2 < r2:
                    e.shielded = True

    _had_shield = False

    def update_bullets(self, dt):
        p = self.player
        out = []
        h = self.hash
        L, R, T, B = ARENA.left, ARENA.right, ARENA.top, ARENA.bottom
        fx = self.fx
        enemies = self.enemies
        plasma = 'plasma' in p.evo
        chain_c = p.chain_chance
        crit_c = p.crit
        boom_r = p.boom_r
        inferno = 'inferno' in p.evo
        tempest = 'tempest' in p.evo
        for b in self.bullets:
            if b.homing:
                t = b.tgt
                if (t is None or t.dead) and int(b.life * 60) % 4 == 0:
                    best, bd = None, 430 * 430
                    for e in enemies:
                        if e.dead or e.spawn_t > 0:
                            continue
                        d2 = (e.x - b.x) ** 2 + (e.y - b.y) ** 2
                        if d2 < bd:
                            best, bd = e, d2
                    b.tgt = t = best
                if t is not None and not t.dead:
                    cur = atan2(b.vy, b.vx)
                    d = ang_diff(cur, atan2(t.y - b.y, t.x - b.x))
                    mt = 3.5 * b.homing * dt
                    cur += clamp(d, -mt, mt)
                    spd = hyp(b.vx, b.vy)
                    b.vx, b.vy = cos(cur) * spd, sin(cur) * spd
            b.x += b.vx * dt
            b.y += b.vy * dt
            b.life -= dt
            if b.life <= 0:
                continue
            x, y = b.x, b.y
            if x < L or x > R or y < T or y > B:
                if b.bounce > 0:
                    if x < L:
                        b.x, b.vx = 2 * L - x, abs(b.vx)
                    elif x > R:
                        b.x, b.vx = 2 * R - x, -abs(b.vx)
                    if y < T:
                        b.y, b.vy = 2 * T - y, abs(b.vy)
                    elif y > B:
                        b.y, b.vy = 2 * B - y, -abs(b.vy)
                    b.bounce -= 1
                    b.tgt = None
                    fx.burst(b.x, b.y, C_BULLET, 4, 150, 0.25, 2)
                    self.grid.nudge(b.x, b.y, b.vx * 0.01, b.vy * 0.01)
                    if plasma and not b.split:
                        b.split = True
                        for sa in (-0.38, 0.38):
                            c, s = cos(sa), sin(sa)
                            nb = Bullet(b.x, b.y, b.vx * c - b.vy * s, b.vx * s + b.vy * c, b.dmg * 0.7,
                                        b.pierce, 1, b.homing, True)
                            out.append(nb)
                else:
                    fx.burst(x, y, C_BULLET, 3, 120, 0.2, 2)
                    continue
            cell = h.get((int(b.x // CELL) + 4) * 64 + int(b.y // CELL) + 4)
            alive = True
            if cell:
                for e in cell:
                    if e.dead:
                        continue
                    if b.hit is not None and e in b.hit:
                        continue
                    dx, dy = e.x - b.x, e.y - b.y
                    rr = e.r + b.r
                    if dx * dx + dy * dy < rr * rr:
                        dmg = b.dmg
                        crit = False
                        if crit_c and random.random() < crit_c:
                            dmg *= 2.5
                            crit = True
                        self.hit_enemy(e, dmg, b.x, b.y, crit)
                        if not e.invuln:
                            if p.cryo and not e.is_boss:
                                e.slow = max(e.slow, p.cryo_t)
                                e.slow_f = p.cryo_f
                            if p.burn_dps and not e.dead:
                                e.burn_t = 2.5
                                e.burn_dps = max(e.burn_dps, p.burn_dps)
                            if boom_r:
                                self.explode_at(b.x, b.y, boom_r, b.dmg * 0.55, e, inferno)
                        if (chain_c and random.random() < chain_c) or (crit and tempest):
                            self.chain_lightning(e, b.dmg * 0.8, p.chain_jumps)
                        if b.pierce > 0 and not e.invuln:
                            b.pierce -= 1
                            b.hit.add(e)
                        else:
                            alive = False
                            break
            if alive:
                out.append(b)
        self.bullets = out

    def update_ebullets(self, dt):
        p = self.player
        out = []
        px, py = p.x, p.y
        pr = p.R * 0.7
        L, R, T, B = ARENA.left - 50, ARENA.right + 50, ARENA.top - 50, ARENA.bottom + 50
        check = not p.dead and p.inv <= 0
        for b in self.ebullets:
            if b.acc:
                b.vy += b.acc * dt
            if b.turn:
                ca, sa = cos(b.turn * dt), sin(b.turn * dt)
                b.vx, b.vy = b.vx * ca - b.vy * sa, b.vx * sa + b.vy * ca
            b.x += b.vx * dt
            b.y += b.vy * dt
            if b.x < L or b.x > R or b.y < T or b.y > B:
                continue
            if check:
                dx, dy = b.x - px, b.y - py
                rr = b.r + pr
                if dx * dx + dy * dy < rr * rr:
                    if p.hurt(self, b.x, b.y):
                        check = False
                        continue
            out.append(b)
        self.ebullets = out

    def update_blades(self):
        p = self.player
        shooters = list(p.blade_xy)
        if 'guardian' in p.evo:
            shooters += p.drone_xy
        if not shooters:
            return
        for bx, by, _ in p.blade_xy:
            cell = self.hash.get(self.hkey(bx, by))
            if cell:
                for e in cell:
                    if e.dead or e.blade_cd > 0:
                        continue
                    rr = e.r + 12
                    if (e.x - bx) ** 2 + (e.y - by) ** 2 < rr * rr:
                        e.blade_cd = 0.22
                        self.hit_enemy(e, p.dmg * 1.3 + 0.5, bx, by)
        if self.ebullets:
            keep = []
            for b in self.ebullets:
                gone = False
                for bx, by, _ in shooters:
                    rr = b.r + 14
                    if (b.x - bx) ** 2 + (b.y - by) ** 2 < rr * rr:
                        gone = True
                        break
                if gone:
                    self.fx.burst(b.x, b.y, b.color, 3, 120, 0.25, 2)
                else:
                    keep.append(b)
            self.ebullets = keep

    def update_shocks(self, dt):
        if not self.shocks:
            return
        keep = []
        for s in self.shocks:
            s.r += s.speed * dt
            for e in self.enemies:
                if e.dead or e in s.hit or e.spawn_t > 0 or e.ghost:
                    continue
                d = hyp(e.x - s.x, e.y - s.y)
                if d <= s.r + e.r * 0.5:
                    s.hit.add(e)
                    if s.knock and not e.is_boss and d > 1:
                        e.vx += (e.x - s.x) / d * s.knock
                        e.vy += (e.y - s.y) / d * s.knock
                    if s.dmg is None:
                        if e.is_boss:
                            self.hit_enemy(e, e.maxhp * s.boss_frac + 25, e.x, e.y)
                        else:
                            self.hit_enemy(e, 9999, e.x, e.y)
                    elif s.dmg > 0:
                        self.hit_enemy(e, s.dmg, e.x, e.y)
            if s.clear and self.ebullets:
                rr = s.r + 10
                rr2 = rr * rr
                keepb = []
                for b in self.ebullets:
                    if (b.x - s.x) ** 2 + (b.y - s.y) ** 2 < rr2:
                        if random.random() < 0.3:
                            self.fx.add(b.x, b.y, random.uniform(-80, 80), random.uniform(-80, 80), 0.35, 2, b.color, 0.92, 1)
                    else:
                        keepb.append(b)
                self.ebullets = keepb
            if s.r < s.maxr:
                keep.append(s)
        self.shocks = keep

    def collide_player(self):
        p = self.player
        if p.dead or p.inv > 0:
            return
        keys = {self.hkey(p.x - 10, p.y - 10), self.hkey(p.x + 10, p.y - 10),
                self.hkey(p.x - 10, p.y + 10), self.hkey(p.x + 10, p.y + 10)}
        for k in keys:
            for e in self.hash.get(k, ()):
                if e.dead or not e.contact:
                    continue
                rr = e.r + p.R * 0.8
                if (e.x - p.x) ** 2 + (e.y - p.y) ** 2 < rr * rr:
                    if p.hurt(self, e.x, e.y):
                        e.on_contact(self)
                        return

    def update_shards(self, dt):
        p = self.player
        keep = []
        mr2 = p.magnet * p.magnet
        for s in self.shards:
            s.age += dt
            s.rot += dt * 3
            if s.age > 14:
                continue
            dx, dy = p.x - s.x, p.y - s.y
            d2 = dx * dx + dy * dy
            if not p.dead and s.age > 0.3 and (self.vacuum or (s.age > 0.35 and d2 < mr2)):
                d = math.sqrt(d2) + 1e-6
                sp = 950 if self.vacuum else 420 + (p.magnet - min(d, p.magnet)) * 3.0
                k = min(1.0, 9 * dt)
                s.vx += (dx / d * sp - s.vx) * k
                s.vy += (dy / d * sp - s.vy) * k
            else:
                s.vx *= 0.94
                s.vy *= 0.94
            s.x += s.vx * dt
            s.y += s.vy * dt
            if not p.dead and d2 < (p.R + 12) ** 2 and s.age > 0.2:
                self.add_xp(s.val)
                if self.pick_t > 0:
                    self.pick_idx = min(7, self.pick_idx + 1)
                else:
                    self.pick_idx = 0
                self.pick_t = 0.35
                self.audio.play_idx('pickup', self.pick_idx, 0.5)
                self.fx.burst(s.x, s.y, C_SHARD, 3, 100, 0.25, 2)
                continue
            keep.append(s)
        self.shards = keep

    def update_play(self, dt):
        p = self.player
        self.t += dt
        self.frame_i += 1
        if not p.dead:
            self.play_time += dt
        self.director.update(dt)
        self.update_spawns(dt)
        if not p.dead:
            if self.want_dash:
                p.try_dash(self, self.inp['mx'], self.inp['my'])
            if self.want_bomb:
                p.try_bomb(self)
            p.update(self, dt)
        self.want_dash = self.want_bomb = False
        for e in self.enemies:
            if e.slow > 0:
                e.slow -= dt
                e.update(self, dt * e.slow_f)
            else:
                e.update(self, dt)
            if e.burn_t > 0:
                self.tick_burn(e, dt)
        self.apply_auras()
        self.build_hash()
        if self.frame_i & 1:
            self.separate()
        self.update_bullets(dt)
        self.update_blades()
        self.update_mines(dt)
        self.update_ebullets(dt)
        for b in self.beams:
            b.update(self, dt)
        self.beams = [b for b in self.beams if not b.done]
        self.update_shocks(dt)
        self.collide_player()
        self.update_shards(dt)
        self.update_seq(dt)
        if self.chain > 0:
            self.combo_t -= dt
            if self.combo_t <= 0:
                self.chain = 0
                self.mult = 1.0
        self.enemies = [e for e in self.enemies if not e.dead]
        if self.new_enemies:
            self.enemies.extend(self.new_enemies)
            self.new_enemies = []
        if self.vacuum and not self.shards:
            self.vacuum = False
        if self.director.state == 'wave':
            self.vacuum = False
        self.update_visuals(dt)
        if p.dead:
            self.dead_t += dt
            if self.dead_t > 1.3:
                self.to_gameover()
        else:
            while p.xp >= p.xp_need:
                self.level_up()
            if self.pending_levels > 0:
                if self.demo:
                    self.demo_pick()
                else:
                    self.open_cards()

    def step(self, dt):
        st = self.state
        if self.demo_active():
            self.update_demo(dt)
        elif st == 'play':
            if self.hitstop > 0:
                self.hitstop -= 1
                self.decay_fx()
                return
            self.update_play(dt)
        elif st == 'upgrade':
            self.card_t += dt
            self.update_visuals(dt)
        elif st == 'gameover':
            self.go_t += dt
            self.update_visuals(dt)
        if st != 'pause':
            self.fade = max(0.0, self.fade - dt * 1.6)

    def music_targets(self):
        st = self.state
        if st == 'title' or (st == 'settings' and self.set_from == 'title'):
            return [0.75, 0.0, 0.2, 0.0]
        if st == 'gameover':
            return [0.3, 0.0, 0.0, 0.0]
        w = self.director.wave
        boss = self.boss is not None
        t = [0.6, 0.5, 0.0, 0.0]
        if w >= 2 or boss:
            t[1] = 0.85
        if w >= 4 or boss:
            t[2] = 0.3
        if w >= 7 or (boss and self.boss.phase >= 1):
            t[3] = 0.3
        duck = 0.4 if st in ('pause', 'upgrade', 'settings') else 1.0
        return [x * duck for x in t]

    def update_slowmo(self, rdt):
        if self.slow[1] > 0:
            self.slow[1] -= rdt
            target = self.slow[0]
        else:
            target = 1.0
        self.ts += (target - self.ts) * min(1.0, rdt * (12 if target < self.ts else 4))
        if abs(self.ts - 1.0) < 0.01:
            self.ts = 1.0

    def frame(self, real_dt):
        real_dt = min(real_dt, 0.1)
        self.ui_t += real_dt
        self.handle_events()
        self.update_slowmo(real_dt)
        if 0.0145 < real_dt < 0.0190 and self.ts == 1.0:
            real_dt = DT
        self.acc += real_dt * self.ts
        n = 0
        while self.acc >= DT and n < 4:
            self.acc -= DT
            n += 1
            self.step(DT)
        if n == 4:
            self.acc = 0.0
        self.audio.duck = 0.3 if self.demo_active() else 1.0
        self.audio.update(real_dt, self.music_targets())
        self.draw()
        self.adapt_quality(real_dt)

    # ---------------------------------------------------------------- drawing: world
    def draw_arena(self, s):
        a = self.pal_accent()
        k = 0.7 + 0.2 * sin(self.ui_t * 2.0)
        r = ARENA.inflate(6, 6)
        pygame.draw.rect(s, mulc(a, 0.22 * k), r.inflate(10, 10), 6, border_radius=6)
        pygame.draw.rect(s, mulc(a, 0.75 * k), r, 2, border_radius=4)
        L = 46
        for cx, cy, sx, sy in ((r.left, r.top, 1, 1), (r.right, r.top, -1, 1),
                               (r.left, r.bottom, 1, -1), (r.right, r.bottom, -1, -1)):
            pygame.draw.line(s, a, (cx, cy), (cx + sx * L, cy), 4)
            pygame.draw.line(s, a, (cx, cy), (cx, cy + sy * L), 4)

    def draw_spawns(self, s):
        for sp in self.spawns:
            k = sp.t / sp.delay
            col = KIND_COLOR[sp.kind]
            r = 14 + 42 * k
            pygame.draw.circle(s, mulc(col, 0.35 + 0.65 * (1 - k)), (sp.x, sp.y), int(r), 2)
            for i in range(4):
                a = i * PI / 2 + sp.t * 5
                pygame.draw.line(s, col, (sp.x + cos(a) * r * 0.55, sp.y + sin(a) * r * 0.55),
                                 (sp.x + cos(a) * r * 1.05, sp.y + sin(a) * r * 1.05), 2)
            if int(sp.t * 14) % 2 == 0:
                pygame.draw.circle(s, col, (sp.x, sp.y), 3)

    def draw_entities(self, s):
        self.draw_spawns(s)
        for sh in self.shards:
            r = 5.0 if sh.val == 1 else 7.5
            if sh.age > 11 and int(sh.age * 10) % 2 == 0:
                continue
            pts = poly_pts(sh.x, sh.y, r, 4, sh.rot)
            pygame.draw.polygon(s, C_SHARD, pts)
            blit_glow(s, sh.x, sh.y, 16, C_SHARD, 0.6)
        for m in self.mines:
            armed = m.age > 0.5
            pulse = 0.5 + 0.5 * sin(self.ui_t * (10 if armed else 25))
            pygame.draw.polygon(s, mulc((255, 210, 90), 0.2), poly_pts(m.x, m.y, 12, 8, m.age), 0)
            pygame.draw.polygon(s, mulc((255, 210, 90), 0.5 + 0.5 * pulse if armed else 0.4), poly_pts(m.x, m.y, 12, 8, m.age), 2)
            if armed:
                pygame.draw.circle(s, mulc((255, 90, 60), pulse), (m.x, m.y), 3)
        for e in self.enemies:
            e.draw(s, self)
            if e.slow > 0:
                pygame.draw.circle(s, (140, 220, 255), (e.x, e.y), int(e.r + 5), 1)
        d = self.director
        if d.state == 'wave' and not d.queue and 0 < len(self.enemies) <= 3 and not self.boss:
            for e in self.enemies:
                if e.kind == 'sat':
                    continue
                rr = e.r + 16 + 3 * sin(self.ui_t * 6)
                for k in range(4):
                    a = k * PI / 2 + self.ui_t * 1.5
                    pygame.draw.arc(s, (255, 255, 255), (e.x - rr, e.y - rr, rr * 2, rr * 2), a, a + 0.5, 2)
        for b in self.beams:
            b.draw(s)
        for sh in self.shocks:
            t = sh.r / sh.maxr
            w = max(2, int(16 * (1 - t)))
            pygame.draw.circle(s, mulc(sh.color, max(0.0, 1 - t * 0.7)), (sh.x, sh.y), int(min(sh.r, 1600)), w)
        circle = pygame.draw.circle
        outline = CFG.get('bullet_outline')
        for b in self.ebullets:
            blit_glow(s, b.x, b.y, b.r * 3.4, b.color, 0.9)
            circle(s, b.color, (b.x, b.y), b.r)
            circle(s, WHITE, (b.x, b.y), max(1, b.r - 3))
            if outline:
                circle(s, WHITE, (b.x, b.y), b.r + 3, 1)
        line = pygame.draw.line
        trails = CFG.get('trails', True)
        for b in self.bullets:
            x, y = b.x, b.y
            if trails:
                tx, ty = x - b.vx * 0.045, y - b.vy * 0.045
                line(s, mulc(C_BULLET, 0.3), (tx, ty), (x, y), 7)
                line(s, C_BULLET, ((tx + x) * 0.5, (ty + y) * 0.5), (x, y), 3)
            else:
                circle(s, C_BULLET, (x, y), 5)
            circle(s, WHITE, (x, y), 3)
        self.player.draw(s, self)

    # ---------------------------------------------------------------- drawing: HUD
    def draw_hud(self, scr):
        p = self.player
        acc = self.pal_accent()
        t = self.ui_t
        x0, y0 = 44, 30
        draw_text(scr, 'HULL', 22, (255, 130, 160), x0, y0, 'topleft', glow=0.6)
        low = p.hp <= 1 and int(t * 4) % 2 == 0
        for i in range(p.maxhp):
            px, py = x0 + 62 + i * 34, y0 + 2
            pts = [(px + 9, py), (px + 32, py), (px + 23, py + 15), (px, py + 15)]
            if i < p.hp:
                pygame.draw.polygon(scr, (255, 255, 255) if low else (255, 70, 110), pts)
            else:
                pygame.draw.polygon(scr, (90, 40, 60), pts, 2)
        for i in range(p.shield):
            pygame.draw.circle(scr, (120, 190, 255), (x0 + 72 + i * 22, y0 + 33), 7, 2)
        if p.shield_max:
            draw_text(scr, 'AEGIS', 18, (120, 170, 255), x0, y0 + 26, 'topleft', glow=0.5)
        yy = y0 + 56
        draw_text(scr, 'DASH', 22, (110, 200, 255), x0, yy, 'topleft', glow=0.6)
        for i in range(p.dash_max):
            cx, cy = x0 + 72 + i * 28, yy + 10
            pts = poly_pts(cx, cy, 10, 4, 0)
            if i < p.dash_charges:
                pygame.draw.polygon(scr, (110, 210, 255), pts)
            else:
                pygame.draw.polygon(scr, (40, 70, 100), pts, 2)
                if i == p.dash_charges:
                    f = 1.0 - clamp(p.dash_rec / p.dash_cd, 0, 1)
                    pygame.draw.polygon(scr, (70, 140, 190), poly_pts(cx, cy, 10 * f, 4, 0))
        yy += 30
        draw_text(scr, 'BOMB', 22, (255, 190, 90), x0, yy, 'topleft', glow=0.6)
        for i in range(3):
            cx, cy = x0 + 72 + i * 26, yy + 10
            if i < p.bomb_charges:
                pygame.draw.circle(scr, (255, 190, 80), (cx, cy), 9)
            else:
                pygame.draw.circle(scr, (90, 64, 30), (cx, cy), 9, 2)
        bw = 100
        pygame.draw.rect(scr, (90, 64, 30), (x0 + 156, yy + 5, bw, 10), 1)
        pygame.draw.rect(scr, (255, 190, 80), (x0 + 156, yy + 5, int(bw * clamp(p.bomb_energy / 100.0, 0, 1)), 10))
        # score & combo
        draw_text(scr, format(int(self.disp_score), ','), 62, WHITE, W / 2, 52, 'center')
        if self.chain > 1:
            m = self.mult
            col = mixc((255, 240, 200), (255, 90, 60), clamp((m - 1) / 5.0, 0, 1))
            sz = int(42 + 16 * self.combo_pop) // 2 * 2
            draw_text(scr, 'x%.1f' % m, sz, col, W / 2, 104, 'center')
            bw = 240
            pygame.draw.rect(scr, mulc(col, 0.35), (W / 2 - bw / 2, 132, bw, 6), 1)
            f = clamp(self.combo_t / max(0.1, p.combo_time), 0, 1)
            pygame.draw.rect(scr, col, (W / 2 - bw / 2, 132, int(bw * f), 6))
            draw_text(scr, 'CHAIN %d' % self.chain, 22, mulc(col, 0.85), W / 2, 154, 'center', glow=0.5)
        # wave
        draw_text(scr, 'WAVE %d' % max(1, self.director.wave), 48, acc, W - 44, 26, 'topright')
        if self.director.state == 'wave':
            draw_text(scr, 'HOSTILES  %d' % self.director.remaining(), 26, (190, 200, 225), W - 44, 72, 'topright', glow=0.5)
        elif self.director.state == 'clear':
            draw_text(scr, 'SECTOR CLEAR', 26, (150, 255, 200), W - 44, 72, 'topright', glow=0.5)
        # xp bar
        bx, bw = 30, W - 60
        by = H - 18
        pygame.draw.rect(scr, mulc(acc, 0.3), (bx, by, bw, 6), 1)
        f = clamp(p.xp / float(p.xp_need), 0, 1)
        if f > 0:
            pygame.draw.rect(scr, acc, (bx, by, int(bw * f), 6))
            blit_glow(scr, bx + bw * f, by + 3, 22, acc, 0.8)
        draw_text(scr, 'LV %d' % p.level, 22, acc, bx + 2, by - 6, 'bottomleft', glow=0.6)
        # boss bar
        b = self.boss
        if b is not None and not b.dead and b.entr <= 0:
            w = 640
            x = W / 2 - w / 2
            y = H - 72
            draw_text(scr, b.name + ('   SHIELDED' if b.invuln else ''), 26, b.color, W / 2, y - 20, 'center', glow=0.7)
            pygame.draw.rect(scr, mulc(b.color, 0.35), (x, y, w, 14), 2)
            f = clamp(b.hp / b.maxhp, 0, 1)
            pygame.draw.rect(scr, (180, 230, 255) if b.invuln else b.color, (x + 3, y + 3, int((w - 6) * f), 8))
            for tk in (0.33, 0.66):
                pygame.draw.line(scr, WHITE, (x + w * tk, y - 2), (x + w * tk, y + 16), 1)
        if self.state == 'play' and self.cfg['hints'] and self.director.wave <= 1 and self.t < 16:
            k = clamp((16 - self.t) / 2.0, 0, 1) * clamp(self.t / 1.0, 0, 1)
            draw_text(scr, 'WASD MOVE     MOUSE AIM + HOLD TO FIRE     SPACE DASH     RMB BOMB', 26, (200, 215, 240),
                      W / 2, H - 96, 'center', k=k, glow=0.5)
        if self.debug or self.cfg['show_fps']:
            if self.debug:
                txt = 'FPS %d  PRESET %s  PARTS %d  ENEMIES %d  EB %d' % (self.fps_avg, PRESET_NAMES[self.cfg['preset']],
                                                                           len(self.fx.parts), len(self.enemies), len(self.ebullets))
            else:
                txt = 'FPS %d' % self.fps_avg
            draw_text(scr, txt, 22, (200, 255, 200), W - 44, H - 48, 'bottomright', glow=0)
        if p.od_max and p.od > 0.01:
            draw_text(scr, 'OVERDRIVE +%d%%' % round(p.od * 100), 22, (255, 150, 90), 44, 158, 'topleft', glow=0.6)

    def draw_banners(self, scr):
        for i, b in enumerate(self.banners):
            t, d = b['t'], b['dur']
            a_in = ease_out_cubic(t / 0.3)
            k = min(a_in, clamp((d - t) / 0.45, 0, 1))
            y = 240 + i * 125 - (1 - a_in) * 26
            col = b['col']
            draw_text(scr, b['text'], 96, col, W / 2, y, 'center', k=k)
            w = 150 * a_in
            lc = mulc(col, 0.7 * k)
            pygame.draw.line(scr, lc, (W / 2 - 330 - w, y + 4), (W / 2 - 330, y + 4), 2)
            pygame.draw.line(scr, lc, (W / 2 + 330, y + 4), (W / 2 + 330 + w, y + 4), 2)
            if b['sub']:
                draw_text(scr, b['sub'], 38, (225, 232, 250), W / 2, y + 62, 'center', k=k * 0.95, glow=0.7)

    # ---------------------------------------------------------------- drawing: menus & screens
    def draw_menu(self, scr, y0, sp=44, size=34, panel=True):
        items = self.menu_items()
        self.menu_sel = clamp(self.menu_sel, 0, len(items) - 1)
        self.menu_rects = []
        acc = self.pal_accent()
        if panel:
            pw = 520
            ph = int(len(items) * sp + 30)
            px, py = int(W / 2 - pw / 2), int(y0 - sp / 2 - 10)
            self.black.set_alpha(120)
            scr.blit(self.black, (px, py), (0, 0, pw, ph))
            pygame.draw.rect(scr, mulc(acc, 0.35), (px, py, pw, ph), 1, border_radius=8)
        for i, (label, key) in enumerate(items):
            sel = i == self.menu_sel
            y = y0 + i * sp
            col = acc if sel else (150, 160, 190)
            r = draw_text(scr, label, size + (4 if sel else 0), col, W / 2, y, 'center', k=1.0 if sel else 0.85,
                          glow=1.0 if sel else 0.0)
            self.menu_rects.append(r.inflate(80, 10))
            if sel:
                off = 8 + 4 * sin(self.ui_t * 8)
                for sgn in (-1, 1):
                    x = W / 2 + sgn * (r.width / 2 + 26 + off)
                    pygame.draw.polygon(scr, acc, [(x - sgn * 9, y - 9), (x + sgn * 4, y), (x - sgn * 9, y + 9)])

    def dim(self, scr, a):
        self.black.set_alpha(a)
        scr.blit(self.black, (0, 0))

    def draw_pause(self, scr):
        self.dim(scr, 170)
        draw_text(scr, 'PAUSED', 120, WHITE, W / 2, 150, 'center')
        self.draw_menu(scr, 260, 43, 32)

    def draw_gameover(self, scr):
        k = ease_out_cubic(self.go_t / 0.8)
        self.dim(scr, int(185 * k))
        jit = random.randint(-4, 4) if int(self.go_t * 40) % 23 < 2 else 0
        draw_text(scr, 'SYSTEM FAILURE', 124, (255, 60, 90), W / 2 + jit, 130, 'center', k=k)
        y = 235
        cnt = clamp((self.go_t - 0.5) / 1.3, 0, 1)
        mins, secs = divmod(int(self.play_time), 60)
        rows = [('SCORE', format(int(self.score * ease_out_cubic(cnt)), ',')), ('WAVE REACHED', str(max(1, self.director.wave))),
                ('ENEMIES DESTROYED', str(int(self.kills * cnt))), ('BEST CHAIN', str(self.max_chain)),
                ('PEAK MULTIPLIER', 'x%.1f' % self.max_mult), ('LEVEL', str(self.player.level)),
                ('TIME SURVIVED', '%d:%02d' % (mins, secs))]
        for i, (a, b) in enumerate(rows):
            kk = clamp((self.go_t - 0.3 - i * 0.07) / 0.3, 0, 1)
            yy = y + i * 40
            draw_text(scr, a, 28, (150, 162, 195), W / 2 - 230, yy, 'midleft', k=kk, glow=0.0)
            draw_text(scr, b, 34, WHITE if i else (255, 230, 120), W / 2 + 230, yy, 'midright', k=kk, glow=0.6)
        if self.new_hi and int(self.go_t * 3) % 2 == 0:
            draw_text(scr, 'NEW HIGH SCORE!', 44, (255, 230, 120), W / 2, y + 7 * 40 + 14, 'center')
        elif not self.new_hi:
            draw_text(scr, 'BEST  ' + format(self.hi, ','), 28, (255, 230, 120), W / 2, y + 7 * 40 + 14, 'center', glow=0.5)
        self.draw_menu(scr, 586, 46, 32, panel=False)
        draw_text(scr, 'PRESS R TO RETRY', 20, (120, 134, 170), W / 2, H - 20, 'center', glow=0)

# ------------------------------------------------------------------------------
# 11. ENTRY POINT
# ------------------------------------------------------------------------------
def main():
    try:
        pygame.mixer.pre_init(SR, -16, 1, 512)
    except Exception:                                     # noqa
        pass
    pygame.init()
    pygame.display.set_caption('NEON RIFT')
    flags = pygame.SCALED | pygame.RESIZABLE
    try:
        screen = pygame.display.set_mode((W, H), flags, vsync=1)
    except Exception:                                     # noqa
        screen = pygame.display.set_mode((W, H), flags)
    game = Game(screen)
    clock = pygame.time.Clock()
    while game.running:
        dt = clock.tick(game.fps_cap) / 1000.0
        game.frame(dt)
    game.save()
    pygame.quit()


if __name__ == '__main__':
    main()

