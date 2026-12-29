"""
Birby, a desktop pet for Maryam.
Run from source:  pip install PySide6   then   python birby_pet.py
Build an app:     build_windows.bat (Windows)  /  build_mac.sh (Mac)
"""
import sys, os, json, random, math, time

from PySide6.QtCore import Qt, QTimer, QPoint, QRectF, QElapsedTimer
from PySide6.QtGui import (QCursor, QPixmap, QPainter, QColor, QFont, QPainterPath,
                           QIcon, QAction, QFontMetrics, QPen)
from PySide6.QtWidgets import QApplication, QWidget, QMenu, QSystemTrayIcon

OWNER = "Maryam"
FROZEN = getattr(sys, "frozen", False)
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))   # bundled files live here in the app
# Birby's sprite folder + size on screen (1 = sprite-sheet size; bigger number = bigger bird)
BIRDS = {
    "Birby": {"texture": "birby_texture", "scale": 0.55},
}
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".birby_pet_settings.json")
BUBBLE_H = 70        # space above the bird for the speech bubble
TICK_MS = 33
WALK_SPEED = 70      # px / s
HOP_SPEED = 140
FLY_SPEED = 280
GRAVITY = 700        # fall acceleration after you drop it (lower = slower)
MAX_FALL = 450       # top falling speed, px / s
SLEEPY_AFTER = 180   # seconds without interaction before it gets sleepy
IDLE_DELAY = 10      # seconds of no mouse/keyboard input before it steals your cursor (10 = testing)
CARRY_SPEED = 220    # px / s while carrying the cursor away
PERCH_CHANCE = 1.5   # how often it picks "fly up and sit on a window" (higher = more often)
PERCH_MIN_WIDTH = 220  # ignore windows narrower than this (px)
ICON_CHANCE = 0.5    # when perching, chance it picks a desktop icon instead of a window (0-1)
APP_NAME = "BirbyPet"

LINES = [
    "Chirp chirp!", f"Hello {OWNER}!", "You work hard. Me watch.",
    f"Seed time, {OWNER}? Seed time question?", "Pretty bird. Me.", "Whistle whistle~",
    "Head scratch? Please?", "Ball is mine!", f"{OWNER}, you take break now, yes?",
    "Me fly later. Maybe.", "What you doing, question?", "Peekaboo!",
]
CLICK_LINES = ["Chirp!", "Hehe!", "Boop!", f"Hi hi, {OWNER}!", "Again! Again!"]
STEAL_LINES = ["Ooh, shiny cursor!", "Me take this. Okay?", "Nobody using? Mine!"]
CORNER_LINES = ["Mine now! Hehe!", "Me hide it here.", f"Come get it, {OWNER}!"]
TAKEN_BACK_LINES = ["Hey! Me found it first!", "Hmph. Fine.", f"Rude {OWNER}!"]
PERCH_LINES = ["Nice view up here!", "This my window now.", "Me supervise.", "High seat! Hehe."]
FALL_OFF_LINES = ["Whoa!", "Hey! Floor moving!", "Eep!"]
MIRROR_LINES = [f"{OWNER}, look! Pretty me!", "Who that pretty bird? Me!", "Looking good, Birby.", "Hehe. So cute.", "Mirror mirror...", "Fluff check. Perfect."]
WAKE_LINES = ["Huh?! Me awake!", "Five more minutes...", "Chirp... morning?"]


# ---------------------------------------------------------------- sprites
def load_sprites(cfg):
    tex = os.path.join(HERE, cfg["texture"])
    scale = cfg["scale"]
    mode = Qt.FastTransformation if scale >= 1 else Qt.SmoothTransformation   # crisp up, smooth down
    with open(os.path.join(tex, "cockatiel_spritesheet.json"), encoding="utf-8") as f:
        meta = json.load(f)
    sheet = QPixmap(os.path.join(tex, meta["image"]))
    if sheet.isNull():
        raise SystemExit("Could not load " + meta["image"])
    anims = {}
    for name, a in meta["animations"].items():
        frames = []
        for r in a["frames"]:
            p = sheet.copy(r["x"], r["y"], r["w"], r["h"])
            frames.append(p.scaled(int(r["w"] * scale), int(r["h"] * scale),
                                   Qt.IgnoreAspectRatio, mode))
        anims[name] = {"frames": frames, "fps": a["fps"]}
    return anims, meta


# ---------------------------------------------------------------- pet
class Pet(QWidget):
    def __init__(self, anims, meta, name="Friday", scale=1.0, mgr=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle(name)
        self.name, self.mgr = name, mgr
        self.anims = anims
        seq = meta.get("sequences", {})
        self.sleep_lie = seq.get("sleep_lie", [0, 1, 2])
        self.sleep_loop = seq.get("sleep_loop", [3, 4, 5, 6, 5, 4])
        self.sleep_wake = seq.get("sleep_wake", [6, 7])
        self.cw = int(meta["frame_width"] * scale)
        self.ch = int(meta["frame_height"] * scale)
        self.foot = int((meta["frame_height"] - meta.get("baseline_offset", 6)) * scale)      # feet baseline inside a frame
        self.setFixedSize(self.cw, self.ch + BUBBLE_H)

        self.dir = random.choice(["left", "right"])
        self.front = False
        self.speech = True
        self.last_interact = time.time()
        self.next_chat = time.time() + random.uniform(15, 40)
        self.bubble, self.bubble_until = "", 0.0
        self.cursor_target = None
        self.fly_y0 = 0.0
        self.perch_enabled = sys.platform == "win32"
        self.perch = None                # {"kind","hwnd","item","left","right","top"} while sitting on a window/icon
        self.perch_target = None         # {"hwnd","rel"} while flying to one
        self.perch_check = 0.0
        self.mirror_enabled = True
        self.has_front = "idle_front" in anims       # Birby has no front-facing frames

        # animation player
        self.anim, self.seq, self.idx, self.facc = None, [0], 0, 0.0
        self.loop, self.on_end, self.ended = True, None, False

        # state
        self.state, self.state_left = "", 0.0
        self.vx = self.vy = 0.0
        self.fly_from = self.fly_to = 0.0
        self.fly_t = self.fly_len = 0.0
        self.press_global, self.drag_off, self.dragging = None, QPoint(), False

        g = self.area()
        self.x = random.uniform(g.left(), g.right() - self.cw)
        self.y = self.ground()
        self.move(int(self.x), int(self.y))
        self.enter("idle")

        self.clock = QElapsedTimer(); self.clock.start()
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(TICK_MS)

    # ---- geometry
    def area(self):
        scr = self.screen() or QApplication.primaryScreen()
        return scr.availableGeometry()

    def ground(self):
        if self.perch:
            return self.perch["top"] - BUBBLE_H - self.foot
        return self.area().bottom() + 1 - BUBBLE_H - self.foot

    def min_x(self):
        if self.perch:
            return self.perch["left"] + 12 - self.cw / 2
        return self.area().left() - self.cw * 0.25

    def max_x(self):
        if self.perch:
            return self.perch["right"] - 12 - self.cw / 2
        return self.area().right() - self.cw * 0.75

    # ---- animation player
    def play(self, base, seq=None, loop=True, on_end=None, directional=True):
        name = f"{base}_{self.dir}" if directional else base
        self.anim = self.anims[name]
        self.seq = seq if seq is not None else list(range(len(self.anim["frames"])))
        self.idx, self.facc, self.loop, self.on_end, self.ended = 0, 0.0, loop, on_end, False

    def advance(self, dt):
        if self.ended:
            return
        self.facc += dt * self.anim["fps"]
        while self.facc >= 1:
            self.facc -= 1
            if self.idx + 1 < len(self.seq):
                self.idx += 1
            elif self.loop:
                self.idx = 0
            else:
                self.ended = True
                cb, self.on_end = self.on_end, None
                if cb:
                    cb()
                return

    def frame(self):
        return self.anim["frames"][self.seq[self.idx]]

    # ---- states
    def enter(self, state):
        self.state = state
        self.vx = 0.0
        if state != "front" and state != "look" and self.front and state not in ("held", "fall"):
            # turn from facing the viewer to the side first
            self.front = False
            self.state = "turn"
            self.play("turn_front_to", loop=False, on_end=lambda: self.enter(state))
            return

        if state == "idle":
            self.play("idle_side"); self.state_left = random.uniform(3, 7)
        elif state in ("front", "look") and not self.has_front:
            self.enter("idle"); return
        elif state == "peck":
            self.play("peck"); self.state_left = random.uniform(3, 6)
        elif state == "mirror":
            self.play("mirror"); self.state_left = random.uniform(5, 10)
            self.say(random.choice(MIRROR_LINES))
        elif state == "front":
            self.front = True
            self.play("idle_front", directional=False); self.state_left = random.uniform(3, 6)
        elif state == "look":
            self.front = True
            self.play("look_around_front", directional=False); self.state_left = random.uniform(2, 4)
        elif state == "walk":
            if random.random() < 0.4:
                self.dir = "left" if self.dir == "right" else "right"
            self.play("walk"); self.state_left = random.uniform(3, 9)
            self.vx = WALK_SPEED if self.dir == "right" else -WALK_SPEED
        elif state == "sit":
            self.play("sit_down", loop=False); self.state_left = random.uniform(6, 14)
        elif state == "sleep":
            self.play("sleep", seq=self.sleep_lie, loop=False,
                      on_end=lambda: self.play("sleep", seq=self.sleep_loop))
            self.state_left = random.uniform(20, 60)
        elif state == "hop":
            self.play("hop", loop=False, on_end=lambda: self.enter("idle")); self.state_left = 99
        elif state == "play":
            self.play("play_ball"); self.state_left = random.uniform(2.5, 5)
        elif state == "stretch":
            self.play("stretch_wings", loop=False, on_end=lambda: self.enter("idle")); self.state_left = 99
        elif state == "fly":
            self.perch = None              # flying always heads back to the taskbar
            g = self.area()
            self.fly_from = self.x
            self.fly_to = random.uniform(self.min_x(), self.max_x())
            if abs(self.fly_to - self.fly_from) < 200:
                self.fly_to = self.min_x() if self.fly_from > (g.left() + g.right()) / 2 else self.max_x()
            self.dir = "right" if self.fly_to > self.fly_from else "left"
            self.fly_y0 = self.y
            self.fly_t, self.fly_len = 0.0, abs(self.fly_to - self.fly_from) / FLY_SPEED
            self.play("fly"); self.state_left = 99
        elif state == "held":
            self.perch = self.perch_target = None
            self.front = False
            self.play("fly")
        elif state == "fall":
            self.vy = 0.0
            self.play("fly")
        elif state == "to_cursor":
            self.perch = self.perch_target = None
            self.front = False
            self.play("fly")
            self.say(random.choice(STEAL_LINES))
        elif state == "carry":
            g = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            r = g.geometry()
            self.cursor_target = random.choice([QPoint(r.left() + 4, r.top() + 4), QPoint(r.right() - 4, r.top() + 4),
                                                QPoint(r.left() + 4, r.bottom() - 4), QPoint(r.right() - 4, r.bottom() - 4)])
            self.play("fly")
        elif state == "to_perch":
            spot = find_perch(self)
            if spot is None:
                self.enter("idle"); return
            self.perch = None
            self.perch_target = spot
            self.front = False
            self.play("fly")

    def choose_next(self):
        sleepy = time.time() - self.last_interact > SLEEPY_AFTER
        options = {"idle": 3, "front": 2, "walk": 4, "sit": 1.5, "hop": 1.5,
                   "play": 1.2, "stretch": 1, "fly": 0.6, "sleep": 4 if sleepy else 0.5}
        if self.state == "front":
            options["look"] = 3
        if not self.has_front:
            options.pop("front", None)
        if "peck_right" in self.anims:
            options["peck"] = 1.5
        if "mirror_right" in self.anims and self.mirror_enabled:
            options["mirror"] = 1.5
        if self.perch:
            options["fly"] = 2.5             # leave the window now and then
            options["walk"] = 2
            if self.perch["kind"] == "icon":   # tiny seat: no walking about
                for k in ("walk", "hop", "play"):
                    options.pop(k, None)
        elif self.perch_enabled:
            options["to_perch"] = PERCH_CHANCE
        options.pop(self.state, None)
        names, weights = zip(*options.items())
        nxt = random.choices(names, weights)[0]
        if self.state == "sit":
            # stand back up (sit-down played in reverse) before doing anything else
            n = len(self.anims[f"sit_down_{self.dir}"]["frames"])
            self.play("sit_down", seq=list(range(n))[::-1], loop=False, on_end=lambda: self.enter(nxt))
            self.state = "standing"; self.state_left = 99
        elif self.state == "sleep":
            self.wake(nxt)
        else:
            self.enter(nxt)

    def wake(self, nxt="idle", talk=False):
        self.state, self.state_left = "waking", 99
        self.play("sleep", seq=self.sleep_wake, loop=False, on_end=lambda: self.enter(nxt))
        if talk:
            self.say(random.choice(WAKE_LINES))

    # ---- perching on windows
    def follow_perch(self, dt):
        """Ride along when the window moves; fall off if it closes, minimises or gets covered."""
        r = target_rect(self.perch)
        self.perch_check -= dt
        covered = False
        if r is not None and self.perch_check <= 0:
            self.perch_check = 0.4
            covered = spot_covered(self.perch["hwnd"] if self.perch["kind"] == "window" else None,
                                   self.x + self.cw / 2, r[1], int(self.winId()))
        if r is None or covered:
            self.perch = None
            self.say(random.choice(FALL_OFF_LINES), 2)
            self.enter("fall")
            return
        dx = r[0] - self.perch["left"]
        self.x += dx
        self.perch.update(left=r[0], right=r[2], top=r[1])
        lo, hi = self.min_x(), self.max_x()
        self.x = (lo + hi) / 2 if lo > hi else max(lo, min(hi, self.x))

    # ---- cursor stealing
    def claw_point(self):
        """Screen point just under the bird's feet, where it holds the cursor."""
        return QPoint(int(self.x + self.cw / 2), int(self.y + BUBBLE_H + self.foot + 2))

    def claw_dist(self, p):
        c = self.claw_point()
        return math.hypot(p.x() - c.x(), p.y() - c.y())

    def fly_toward(self, target, speed, dt):
        """Move so the claws head to target. Returns True when there."""
        c = self.claw_point()
        dx, dy = target.x() - c.x(), target.y() - c.y()
        d = math.hypot(dx, dy)
        if abs(dx) > 3:
            nd = "right" if dx > 0 else "left"
            if nd != self.dir:
                self.dir = nd; self.play("fly")
        step = speed * dt
        if d <= step:
            self.x += dx; self.y += dy
            return True
        self.x += dx / d * step; self.y += dy / d * step
        return False

    def finish_steal(self, cursor_pos):
        if self.mgr:
            self.mgr.steal_done(cursor_pos)

    # ---- main loop
    def tick(self):
        dt = min(self.clock.restart() / 1000.0, 0.1)
        self.advance(dt)
        now = time.time()

        if self.state == "walk":
            self.x += self.vx * dt
            if self.x < self.min_x() or self.x > self.max_x():
                self.x = max(self.min_x(), min(self.max_x(), self.x))
                self.dir = "left" if self.dir == "right" else "right"
                self.vx = -self.vx
                self.play("walk")
        elif self.state == "hop" and 2 <= self.seq[self.idx] <= 5:
            self.x += (HOP_SPEED if self.dir == "right" else -HOP_SPEED) * dt
            self.x = max(self.min_x(), min(self.max_x(), self.x))
        elif self.state == "fly":
            self.fly_t += dt
            p = min(1.0, self.fly_t / max(self.fly_len, 0.01))
            self.x = self.fly_from + (self.fly_to - self.fly_from) * p
            self.y = (self.fly_y0 + (self.ground() - self.fly_y0) * p
                      - math.sin(p * math.pi) * min(220, 60 + self.fly_len * 60))
            if p >= 1.0:
                self.y = self.ground()
                self.enter("idle")
        elif self.state == "fall":
            self.vy = min(self.vy + GRAVITY * dt, MAX_FALL)
            self.y += self.vy * dt
            if self.y >= self.ground():
                self.y = self.ground()
                self.enter("hop")
        elif self.state == "to_cursor":
            cur = QCursor.pos()
            if self.claw_dist(cur) < 12:
                self.enter("carry")
            else:
                self.fly_toward(cur, FLY_SPEED * 1.3, dt)
        elif self.state == "carry":
            cur = QCursor.pos()
            if self.claw_dist(cur) > 40:           # human grabbed it back
                self.say(random.choice(TAKEN_BACK_LINES))
                self.finish_steal(cur)
                self.enter("fall")
            else:
                arrived = self.fly_toward(self.cursor_target, CARRY_SPEED, dt)
                QCursor.setPos(self.claw_point())
                if arrived:
                    self.say(random.choice(CORNER_LINES))
                    self.finish_steal(QCursor.pos())
                    self.enter("fly")                # flies back down to the taskbar
        elif self.state == "to_perch":
            r = target_rect(self.perch_target)
            if r is None:
                self.perch_target = None
                self.enter("fly")
            else:
                tgt = QPoint(int(r[0] + self.perch_target["rel"]), int(r[1]))
                if self.fly_toward(tgt, FLY_SPEED, dt):
                    self.perch = dict(self.perch_target, left=r[0], right=r[2], top=r[1])
                    self.perch_target = None
                    self.say(random.choice(PERCH_LINES))
                    self.enter(random.choice(["idle", "sit", "front"]))
        elif self.state not in ("held",):
            if self.perch:
                self.follow_perch(dt)
            if self.state != "fall":
                self.y = self.ground()     # stick to taskbar / window top

        if self.state in ("idle", "front", "look", "walk", "sit", "sleep", "play", "peck", "mirror"):
            self.state_left -= dt
            if self.state_left <= 0:
                self.choose_next()

        if self.speech and now > self.next_chat:
            self.next_chat = now + random.uniform(25, 70)
            self.say("Zzz..." if self.state == "sleep" else random.choice(LINES))

        if self.bubble and now > self.bubble_until:
            self.bubble = ""

        if not self.dragging:
            self.move(int(self.x), int(self.y))
        self.update()

    # ---- speech
    def say(self, text, secs=3.5):
        if not self.speech:
            return
        self.bubble, self.bubble_until = text, time.time() + secs

    # ---- painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(0, BUBBLE_H, self.frame())
        if self.bubble:
            self.paint_bubble(p)
        p.end()

    def paint_bubble(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        font = QFont("Segoe UI", 10); font.setBold(True)
        p.setFont(font)
        fm = QFontMetrics(font)
        maxw = self.cw - 20
        br = fm.boundingRect(0, 0, maxw - 20, 200, Qt.TextWordWrap | Qt.AlignCenter, self.bubble)
        w, h = br.width() + 22, br.height() + 14
        x = (self.cw - w) / 2
        y = BUBBLE_H - h - 4 + 12        # sits just above the bird's head
        rect = QRectF(x, y, w, h)
        path = QPainterPath(); path.addRoundedRect(rect, 10, 10)
        tail = QPainterPath()
        cx = self.cw / 2
        tail.moveTo(cx - 8, y + h - 1); tail.lineTo(cx, y + h + 10); tail.lineTo(cx + 8, y + h - 1)
        path = path.united(tail)
        p.setPen(QPen(QColor(60, 45, 20), 2))
        p.setBrush(QColor(255, 253, 240))
        p.drawPath(path)
        p.setPen(QColor(40, 30, 10))
        p.drawText(rect, Qt.TextWordWrap | Qt.AlignCenter, self.bubble)

    # ---- mouse
    def mousePressEvent(self, e):
        self.last_interact = time.time()
        if e.button() == Qt.LeftButton:
            self.press_global = e.globalPosition().toPoint()
            self.drag_off = self.press_global - self.pos()
        elif e.button() == Qt.RightButton:
            self.menu.exec(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.press_global is None or not (e.buttons() & Qt.LeftButton):
            return
        gp = e.globalPosition().toPoint()
        if not self.dragging and (gp - self.press_global).manhattanLength() > 6:
            self.dragging = True
            self.enter("held")
            self.say("Wheee!", 2)
        if self.dragging:
            new = gp - self.drag_off
            if new.x() < self.x - 2: self.dir = "left"
            elif new.x() > self.x + 2: self.dir = "right"
            self.play("fly") if self.anim is not self.anims[f"fly_{self.dir}"] else None
            self.x, self.y = float(new.x()), float(new.y())
            self.move(new)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.dragging:
            self.dragging = False
            self.x = max(self.min_x(), min(self.max_x(), self.x))
            self.y = min(self.y, self.ground())
            self.enter("fall")
        elif self.press_global is not None:
            self.on_click()
        self.press_global = None

    def on_click(self):
        if self.state in ("sleep",):
            self.wake(talk=True)
            return
        if self.state in ("fly", "fall", "held", "waking", "standing", "turn", "to_cursor", "carry"):
            return
        self.say(random.choice(CLICK_LINES), 2)
        self.enter(random.choice(["hop", "play", "stretch"]))

    # ---- actions from menus
    def act_sleep(self):
        self.last_interact = time.time()
        if self.state != "sleep":
            self.enter("sleep")

    def act_wake(self):
        self.last_interact = time.time()
        if self.state == "sleep":
            self.wake(talk=True)

    def act_say(self):
        self.bubble, self.bubble_until = random.choice(LINES), time.time() + 3.5


# ---------------------------------------------------------------- idle detection
_last_pos, _last_move = None, time.time()

def system_idle_seconds():
    """Seconds since the last mouse/keyboard input anywhere on the system."""
    if sys.platform == "win32":
        import ctypes
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = LASTINPUTINFO(); lii.cbSize = ctypes.sizeof(lii)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    # fallback: time since the cursor last moved
    global _last_pos, _last_move
    p = QCursor.pos()
    if p != _last_pos:
        _last_pos, _last_move = p, time.time()
    return time.time() - _last_move


# ---------------------------------------------------------------- windows to perch on (Win32)
_SKIP_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow"}

def _native_to_logical(x, y):
    """Win32 gives physical pixels; Qt positions windows in scaled (logical) pixels."""
    for scr in QApplication.screens():
        g, d = scr.geometry(), scr.devicePixelRatio()
        if g.x() <= x < g.x() + g.width() * d and g.y() <= y < g.y() + g.height() * d:
            return g.x() + (x - g.x()) / d, g.y() + (y - g.y()) / d
    d = QApplication.primaryScreen().devicePixelRatio()
    return x / d, y / d

def _raw_rect(hwnd):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    if not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
        return None
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
    if cloaked.value:
        return None
    r = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        u.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom

def window_rect(hwnd):
    """(left, top, right, bottom) in Qt coordinates, or None if the window is gone/hidden."""
    if sys.platform != "win32":
        return None
    raw = _raw_rect(hwnd)
    if raw is None:
        return None
    l, t = _native_to_logical(raw[0], raw[1])
    r, b = _native_to_logical(raw[2] - 1, raw[3] - 1)
    return l, t, r + 1, b + 1

def visible_windows(own_hwnd):
    """Top-level app windows, front-most first: [(hwnd, rect)]."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    out = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        h = int(hwnd or 0)
        if h == own_hwnd or u.GetWindowTextLengthW(hwnd) == 0:
            return True
        cls = ctypes.create_unicode_buffer(256); u.GetClassNameW(hwnd, cls, 256)
        if cls.value in _SKIP_CLASSES or u.GetWindowLongW(hwnd, -20) & 0x80:   # WS_EX_TOOLWINDOW
            return True
        r = window_rect(h)
        if r:
            out.append((h, r))
        return True
    u.EnumWindows(cb, 0)
    return out

def _desktop_listview():
    """The desktop's icon list (SysListView32), or 0."""
    import ctypes
    u = ctypes.windll.user32
    u.FindWindowExW.restype = ctypes.c_void_p
    u.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    defview = u.FindWindowExW(u.FindWindowW("Progman", None), None, "SHELLDLL_DefView", None)
    w = None
    while not defview:                       # with a slideshow wallpaper it lives under a WorkerW
        w = u.FindWindowExW(None, w, "WorkerW", None)
        if not w:
            return 0
        defview = u.FindWindowExW(w, None, "SHELLDLL_DefView", None)
    lv = u.FindWindowExW(defview, None, "SysListView32", None)
    return int(lv or 0) if lv and u.IsWindowVisible(lv) else 0

def _icon_rects(lv, items=None):
    """Screen rects (physical px) of desktop icon images. Reads explorer's memory (LVM_GETITEMRECT)."""
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    k.VirtualAllocEx.restype = ctypes.c_void_p
    k.VirtualAllocEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong, ctypes.c_ulong]
    k.VirtualFreeEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong]
    k.WriteProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    k.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    u.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    u.SendMessageW.restype = wintypes.LPARAM
    count = u.SendMessageW(lv, 0x1004, 0, 0)                       # LVM_GETITEMCOUNT
    pid = wintypes.DWORD(); u.GetWindowThreadProcessId(wintypes.HWND(lv), ctypes.byref(pid))
    h = k.OpenProcess(0x0008 | 0x0010 | 0x0020, False, pid.value)   # VM_OPERATION | VM_READ | VM_WRITE
    if not h:
        return {}
    out = {}
    try:
        mem = k.VirtualAllocEx(h, None, 16, 0x3000, 0x04)
        if not mem:
            return {}
        for i in (range(count) if items is None else [i for i in items if i < count]):
            rc = wintypes.RECT(1, 0, 0, 0)                           # LVIR_ICON
            k.WriteProcessMemory(h, mem, ctypes.byref(rc), 16, None)
            if not u.SendMessageW(lv, 0x100E, i, mem):              # LVM_GETITEMRECT
                continue
            k.ReadProcessMemory(h, mem, ctypes.byref(rc), 16, None)
            u.MapWindowPoints(wintypes.HWND(lv), None, ctypes.byref(rc), 2)
            out[i] = (rc.left, rc.top, rc.right, rc.bottom)
        k.VirtualFreeEx(h, mem, 0, 0x8000)
    finally:
        k.CloseHandle(h)
    return out

def _to_logical_rect(raw):
    l, t = _native_to_logical(raw[0], raw[1])
    r, b = _native_to_logical(raw[2] - 1, raw[3] - 1)
    return l, t, r + 1, b + 1

def icon_rect(lv, item):
    if sys.platform != "win32":
        return None
    try:
        if not lv or not ctypes_windll().user32.IsWindowVisible(lv):
            return None
        raw = _icon_rects(lv, [item]).get(item)
    except Exception:
        return None
    return _to_logical_rect(raw) if raw else None

def ctypes_windll():
    import ctypes
    return ctypes.windll

def target_rect(t):
    return window_rect(t["hwnd"]) if t["kind"] == "window" else icon_rect(t["hwnd"], t["item"])

def spot_covered(hwnd, x, top, own_hwnd):
    """True if a window in front of `hwnd` (or any window, for hwnd=None) hides the bird's spot."""
    for h, (l, t, r, b) in visible_windows(own_hwnd):
        if h == hwnd:
            return False
        if l <= x <= r and t <= top - 4 <= b:
            return True
    return False

def find_perch(pet):
    """Pick a random visible spot on a window top or desktop icon, or None."""
    if sys.platform != "win32":
        return None
    own = int(pet.winId())
    wins = visible_windows(own)
    spots, icons = [], []
    # desktop icons that no window is covering
    try:
        lv = _desktop_listview()
        if lv:
            for i, raw in _icon_rects(lv).items():
                l, t, r, b = _to_logical_rect(raw)
                x = (l + r) / 2
                scr = QApplication.screenAt(QPoint(int(x), int(t) + 2))
                if scr is None or t < scr.availableGeometry().top() + pet.ch * 0.6:
                    continue
                if any(L <= x <= R and T <= t - 4 <= B for _, (L, T, R, B) in wins):
                    continue
                icons.append({"kind": "icon", "hwnd": lv, "item": i, "rel": x - l})
    except Exception:
        icons = []
    for i, (h, (l, t, r, b)) in enumerate(wins):
        if r - l < PERCH_MIN_WIDTH or b - t < 120:
            continue
        scr = QApplication.screenAt(QPoint(int((l + r) / 2), int(t) + 5))
        if scr is None:
            continue
        g = scr.availableGeometry()
        if t < g.top() + pet.ch * 0.6 or t > g.bottom() - 80:   # bird would be off-screen / too low
            continue
        for _ in range(8):
            x = random.uniform(l + 30, r - 30)
            if not any(L <= x <= R and T <= t - 4 <= B for _, (L, T, R, B) in wins[:i]):
                spots.append({"kind": "window", "hwnd": h, "rel": x - l})
                break
    if icons and (not spots or random.random() < ICON_CHANCE):
        return random.choice(icons)
    return random.choice(spots) if spots else None


# ---------------------------------------------------------------- startup (Windows)
def _startup_cmd():
    if FROZEN:
        return f'"{sys.executable}"'
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return f'"{w if os.path.exists(w) else exe}" "{os.path.abspath(__file__)}"'

def startup_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False

def set_startup(on):
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                        0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _startup_cmd())
        else:
            try: winreg.DeleteValue(k, APP_NAME)
            except OSError: pass


# ---------------------------------------------------------------- app
def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def save_settings(d):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except OSError:
        pass


class Manager:
    """Owns the birds that are out, the shared menu, and the idle cursor-steal (one bird at a time)."""
    def __init__(self, app):
        self.app = app
        self.settings = load_settings()
        self.speech = self.settings.get("speech", True)
        self.steal_enabled = self.settings.get("steal_cursor", True)
        self.perch_enabled = self.settings.get("perch", sys.platform == "win32")
        self.mirror_enabled = self.settings.get("mirror", True)
        self.sprites = {}
        self.pets = {}
        self.steal_armed, self.prev_idle, self.left_cursor = True, 0.0, None
        self.menu = self.build_menu()
        chosen = self.settings.get("birds", list(BIRDS))
        self.set_birds([b for b in chosen if b in BIRDS] or list(BIRDS))
        self.timer = QTimer(); self.timer.timeout.connect(self.check_idle_steal); self.timer.start(100)

    # ---- birds
    def sprites_for(self, name):
        if name not in self.sprites:
            self.sprites[name] = load_sprites(BIRDS[name])
        return self.sprites[name]

    def set_birds(self, names):
        for n in list(self.pets):
            if n not in names:
                p = self.pets.pop(n)
                p.timer.stop(); p.close(); p.deleteLater()
        for n in names:
            if n not in self.pets:
                anims, meta = self.sprites_for(n)
                p = Pet(anims, meta, n, BIRDS[n]["scale"], self)
                p.menu, p.speech, p.perch_enabled = self.menu, self.speech, self.perch_enabled
                p.mirror_enabled = self.mirror_enabled
                self.pets[n] = p
                p.show()
                p.say(f"Chirp! Hi {OWNER}! Me {n}!")
        for n, act in self.bird_actions.items():
            act.setChecked(n in names)
        self.settings["birds"] = names; save_settings(self.settings)

    def toggle_bird(self, name, on):
        names = [n for n in BIRDS if (n in self.pets and n != name) or (n == name and on)]
        self.set_birds(names or [name])          # always keep at least one bird out

    def each(self, fn):
        for p in list(self.pets.values()):
            fn(p)

    def set_flag(self, key, attr, value):
        setattr(self, attr, value)
        self.each(lambda p: setattr(p, attr, value))
        self.settings[key] = value; save_settings(self.settings)

    # ---- idle cursor stealing (shared, so only one bird goes for it)
    def steal_done(self, cursor_pos):
        self.steal_armed = False
        self.left_cursor = QPoint(cursor_pos)
        self.prev_idle = 0.0

    def check_idle_steal(self):
        idle = system_idle_seconds()
        if not self.steal_armed:
            cur = QCursor.pos()       # re-arm only after the human actually does something
            if (self.left_cursor is not None and (cur - self.left_cursor).manhattanLength() > 3) \
                    or idle + 0.5 < self.prev_idle:
                self.steal_armed = True
                self.each(lambda p: setattr(p, "last_interact", time.time()))
        self.prev_idle = idle
        if not (self.steal_enabled and self.steal_armed and idle >= IDLE_DELAY):
            return
        ready = [p for p in self.pets.values()
                 if not p.dragging and p.state not in ("to_cursor", "carry", "held", "fall")]
        if ready:
            self.steal_armed = False
            self.left_cursor = None
            random.choice(ready).enter("to_cursor")

    # ---- menu
    def build_menu(self):
        m = QMenu()
        self._birds_menu = bm = m.addMenu("Birds") if len(BIRDS) > 1 else QMenu()   # kept alive (hidden when only one bird)
        self.bird_actions = {}
        for n in BIRDS:                          # tick any combination
            a = QAction(n, bm, checkable=True)
            a.triggered.connect(lambda on, name=n: self.toggle_bird(name, on))
            bm.addAction(a); self.bird_actions[n] = a
        bm.addSeparator()
        a = QAction("All birds", bm); a.triggered.connect(lambda: self.set_birds(list(BIRDS))); bm.addAction(a)
        m.addSeparator()
        a = QAction("Say something", m); a.triggered.connect(lambda: self.each(Pet.act_say)); m.addAction(a)
        a = QAction("Sleep", m); a.triggered.connect(lambda: self.each(Pet.act_sleep)); m.addAction(a)
        a = QAction("Wake up", m); a.triggered.connect(lambda: self.each(Pet.act_wake)); m.addAction(a)
        a = QAction("Fly somewhere", m); a.triggered.connect(lambda: self.each(lambda p: p.enter("fly"))); m.addAction(a)
        m.addSeparator()
        sp = QAction("Speech bubbles", m, checkable=True); sp.setChecked(self.speech)
        sp.toggled.connect(lambda v: self.set_flag("speech", "speech", v)); m.addAction(sp)
        cs = QAction("Steal cursor when I'm idle", m, checkable=True); cs.setChecked(self.steal_enabled)
        cs.toggled.connect(lambda v: self.set_flag("steal_cursor", "steal_enabled", v)); m.addAction(cs)
        if sys.platform == "win32":
            pc = QAction("Sit on windows & icons", m, checkable=True); pc.setChecked(self.perch_enabled)
            pc.toggled.connect(lambda v: self.set_flag("perch", "perch_enabled", v)); m.addAction(pc)
        if "Birby" in BIRDS:
            mi = QAction("Look in her mirror sometimes", m, checkable=True); mi.setChecked(self.mirror_enabled)
            mi.toggled.connect(lambda v: self.set_flag("mirror", "mirror_enabled", v)); m.addAction(mi)
            a = QAction("Mirror time now", m)
            a.triggered.connect(lambda: self.pets["Birby"].enter("mirror") if "Birby" in self.pets else None)
            m.addAction(a)
        if sys.platform == "win32":
            a = QAction("Go sit on a window", m)
            a.triggered.connect(lambda: self.each(lambda p: p.enter("to_perch"))); m.addAction(a)
            st = QAction("Start with Windows", m, checkable=True); st.setChecked(startup_enabled())
            st.toggled.connect(set_startup); m.addAction(st)
        m.addSeparator()
        a = QAction("Quit", m); a.triggered.connect(self.app.quit); m.addAction(a)
        return m


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    mgr = Manager(app)

    first = mgr.sprites_for(next(iter(BIRDS)))[0]
    icon = QIcon((first.get("idle_front") or first["idle_side_right"])["frames"][0])
    app.setWindowIcon(icon)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip(f"Birby ({OWNER}'s bird)")
        tray.setContextMenu(mgr.menu)
        tray.activated.connect(lambda r: mgr.each(Pet.act_say) if r == QSystemTrayIcon.Trigger else None)
        tray.show()
        mgr.tray = tray
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
