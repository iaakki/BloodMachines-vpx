"""Plays the Blood Machines table script headless.

Table() loads the script into the bmsim host and adds what the host lacks: a
simple model of where balls go. No physics: a "shot" is the list of switches the
ball would roll over. Time is virtual, so minutes of play take seconds.

    t = Table()
    t.new_game(players=2)
    t.plunge()
    t.left_orbit(); t.ramp()
    t.drain_ball()
    print(t.var("Score(1)"), t.dmd())
"""
import collections
import heapq
import itertools
import json
import math
import os
import re
import resource
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("BM_SCRIPT", os.path.join(HERE, "..", "bloodmachines_vpx_script.vbs"))
OBJECTS = os.environ.get("BM_OBJECTS", os.path.join(HERE, "objects.tsv"))
BUILD = os.path.join(HERE, "build")

LEFT, RIGHT, START, COIN, PLUNGER = 42, 54, 2, 6, 28
TILT, LEFT_MAGNA, RIGHT_MAGNA, STAGED = 57, 29, 157, 30
EVENTS = r"hit|unhit|timer|spin|slingshot|collide|init|playdone"


class ScriptError(AssertionError):
    pass


def split_comment(line):
    inside = False
    for i, c in enumerate(line):
        if c == '"':
            inside = not inside
        elif c == "'" and not inside:
            return line[:i], line[i:]
    return line, ""


def preprocess(text, seed, consts):
    """Adapt a script for the host. Never adds or removes lines."""
    out, owner, in_class = [], None, False
    todo = {k.lower(): v for k, v in consts.items()}
    for line in text.splitlines():
        code, comment = split_comment(line)
        if re.match(r"\s*class\s+\w+", code, re.I):
            in_class = True
        m = re.match(r"\s*(?:public\s+|private\s+)?sub\s+(\w+)_(?:%s)\b" % EVENTS, code, re.I)
        if m and not in_class:
            owner = m.group(1)
        if owner:  # VPX binds Me to the object that raised the event
            code = "".join(p if p.startswith('"') else re.sub(r"(?<![\w.])me\b", owner, p, flags=re.I)
                           for p in re.split(r'("[^"]*")', code))
        if re.search(r"\bend\s+sub\b", code, re.I):
            owner = None
        if re.search(r"\bend\s+class\b", code, re.I):
            in_class = False
        code = re.sub(r"^(\s*)randomize\s*$", r"\1Rnd(-1) : Randomize %d" % seed, code, flags=re.I)
        m = re.match(r"\s*const\s+(\w+)\s*=", code, re.I)
        if m and m.group(1).lower() in todo:
            code = "Const %s = %s " % (m.group(1), todo.pop(m.group(1).lower()))
        out.append(code + comment)
    if todo:
        raise KeyError("no such Const in script: %s" % ", ".join(todo))
    return "\r\n".join(out) + "\r\n"


MAX_LOG = 50000                  # events kept
MAX_ERRORS = 1000
MAX_SIM_MEMORY = 2 << 30         # bytes, a game takes about 250 MB


PUP_PACK = '1,"DMD","","",,ForceOn,,"5,0,0,100,100"\n'


class Runaway(AssertionError):
    """The game or the test driving it never ends."""


def _limit_memory():
    resource.setrlimit(resource.RLIMIT_AS, (MAX_SIM_MEMORY, MAX_SIM_MEMORY))


class Table:
    def __init__(self, seed=1, script=None, consts=None, saved=None, strict=True, pup=None, options=None,
                 pack=None, max_game=7200, max_wall=900):
        """pup: PinUP Player installed? False, "windows" (or True) or "vpx" (the plugin in VPX 10.8+).
        pack: text of the pack's screens.pup, None = pack not installed.
        max_game: simulated seconds, max_wall: real seconds. Past either, Runaway is raised."""
        if pup is None:               # BM_PUP=1: run everything with the PuP pack
            pup, pack = ("vpx", PUP_PACK) if os.environ.get("BM_PUP") else (False, pack)
        self.max_game, self.max_wall = max_game * 1000, max_wall
        self._deadline = time.monotonic() + max_wall
        self.strict = strict          # raise on any script runtime error
        self.errors, self.log = [], collections.deque(maxlen=MAX_LOG)  # log: latest events only
        self.now = 0
        self._todo, self._seq = [], itertools.count()
        self.balls = {}               # id -> where the ball is
        self._lane_queue = []
        self.tmp = tempfile.TemporaryDirectory(prefix="bmsim")
        path = script or SCRIPT
        with open(path, encoding="latin-1", newline="") as f:
            self.source = f.read().splitlines()
        for src, dst in ((path, "table.vbs"), (os.path.join(BUILD, "core.vbs"), "core.vbs")):
            with open(src, encoding="latin-1", newline="") as f:
                text = preprocess(f.read(), seed, (consts or {}) if dst == "table.vbs" else {})
            with open(os.path.join(self.tmp.name, dst), "w", encoding="latin-1", newline="") as f:
                f.write(text)
        cmd = [os.path.join(BUILD, "bmsim"), "--script", os.path.join(self.tmp.name, "table.vbs"),
               "--objects", OBJECTS, "--core", self.tmp.name, "--pup", "1" if pup else "0"]
        if pack is not None:
            os.makedirs(os.path.join(self.tmp.name, "pupvideos", "bloodmach"))
            with open(os.path.join(self.tmp.name, "pupvideos", "bloodmach", "screens.pup"), "w") as f:
                f.write(pack)
        cmd += ["--puppacks", os.path.join(self.tmp.name, "pupvideos", ""), "--puplate", "1" if pup == "vpx" else "0"]
        for k, v in (options or {}).items():
            cmd += ["--option", "%s=%s" % (k, v)]
        for k, v in (saved or {}).items():
            cmd += ["--save", "%s=%s" % (k, v)]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=self.tmp.name,
                                  preexec_fn=_limit_memory)
        first = json.loads(self.p.stdout.readline())
        self.load_errors = [self._explain(e) for e in first["errors"]]
        self.errors += self.load_errors
        if not first["ok"]:
            self.close()
            raise ScriptError("script did not load: %s" % self.load_errors)
        self.advance(2000)

    # ---- plumbing --------------------------------------------------------
    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
        self.p.stdout.close()
        self.tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _explain(self, e):
        src = self.source[e["line"] - 1].strip() if e["ctx"] == 1 and 0 < e["line"] <= len(self.source) else "(callback string)"
        return "t=%.1fs line %d in %s: %s | %s" % (e["t"] / 1000, e["line"], e["during"], e["msg"], src[:110])

    def _runaway(self, why):
        # a little more time, so that the caller can still look at the state
        self._deadline = time.monotonic() + 10
        self.max_game = max(self.max_game, self.now + 10000)
        raise Runaway(why)

    def _cmd(self, line):
        if time.monotonic() > self._deadline:
            self._runaway("still running after %d s" % self.max_wall)
        if self.now > self.max_game:
            self._runaway("game still running after %d simulated seconds" % (self.now // 1000))
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        raw = self.p.stdout.readline()
        if not raw:
            raise ScriptError("simulator died on: %s" % line)
        try:
            r = json.loads(raw)
        except ValueError:  # died half way through a reply
            raise ScriptError(json.loads(self.p.stdout.readline())["fatal"]) from None
        self.now = r["now"]
        for ev in r["log"]:
            self.log.append(ev)
            self._moved(ev)
        new = [self._explain(e) for e in r["errors"]]
        self.errors += new
        if len(self.errors) > MAX_ERRORS:
            del self.errors[MAX_ERRORS:]
            self._runaway("more than %d script errors, last: %s" % (MAX_ERRORS, self.errors[-1]))
        if new and self.strict:
            raise ScriptError("\n".join(new))
        return r.get("v")

    def var(self, expr):
        """Value of any VBScript expression, e.g. var('Score(2)')."""
        return self._cmd("eval " + expr)

    def do(self, stmt):
        self._cmd("exec " + stmt)

    def option(self, name, value):
        """Change an option in the in-game menu."""
        self._cmd("option %s=%s" % (name, value))

    def light(self, name):
        return self.var(name + ".state")

    def dmd(self):
        """Visible DMD labels -> text."""
        return {k: v for k, v in self._cmd("dmd").items() if not v.startswith("<")}

    def event(self, sub, ball=0, *args):
        return self._cmd("event %s %d %s" % (sub, ball, " ".join(map(str, args))))

    def sounds(self, since=0):
        return [e["name"] for e in self.log if e["k"] == "sound" and e["t"] >= since]

    def after(self, ms, fn):
        heapq.heappush(self._todo, (self.now + ms, next(self._seq), fn))

    def advance(self, ms):
        end = self.now + ms
        while self.now < end:
            target = min(end, self._todo[0][0]) if self._todo else end
            if target > self.now:
                self._cmd("run %d" % (target - self.now))  # may return early when a ball moves
            while self._todo and self._todo[0][0] <= self.now:
                heapq.heappop(self._todo)[2]()

    def until(self, cond, timeout=60000, step=50):
        """Advance until cond (callable or VBScript expression) is true."""
        check = cond if callable(cond) else (lambda: self.var(cond))
        end = self.now + timeout
        while not check():
            if self.now >= end:
                raise AssertionError("timed out after %.0fs waiting for %s" % (timeout / 1000, cond))
            self.advance(step)

    # ---- ball model ------------------------------------------------------
    def _place(self, ball, where):
        self.balls[ball] = where
        self._cmd("ballset %d at %s" % (ball, where.lower()))
        if where == "play":  # keep it rolling, the table forgets stopped ramp balls late
            for prop, v in (("x", 476), ("y", 1000), ("vely", 3)):
                self._cmd("ballset %d %s %d" % (ball, prop, v))

    def _later(self, ms, ball, fn):
        """Like after(), but not if the ball is destroyed before."""
        self.after(ms, lambda: ball in self.balls and fn())

    def _moved(self, ev):
        kind, ball = ev["k"], ev.get("ball")
        if kind == "create":
            self.balls[ball] = ev["obj"].lower()
        elif kind == "destroy":
            self.balls.pop(ball, None)
        elif kind == "kick" and ball:
            src = ev["obj"].lower()
            self.balls[ball] = "moving"
            if src == "ballrelease":
                self._later(500, ball, lambda: self._to_lane(ball))
            elif src == "captkick":  # rolls out of the ship over its trigger
                self._later(100, ball, lambda: self._captive(ball))
            else:
                self._later(200, ball, lambda: self._place(ball, "play"))
        elif kind == "todrain":
            self._later(50, ball, lambda: self._into_drain(ball))
        elif kind == "ballvel" and self.balls.get(ball) == "lane":
            self._launch(ball)
        elif kind == "plunge":
            for b, w in list(self.balls.items()):
                if w == "lane":
                    self._launch(b)

    def _into_drain(self, ball):
        self._place(ball, "Drain")
        self.event("Drain_Hit", ball)

    def _captive(self, ball):
        self._place(ball, "captive")
        self._cmd("ballset %d vely 5" % ball)
        self.event("CaptiveTrigger_hit", ball)
        self.event("CaptiveTrigger_unhit", ball)

    def _to_lane(self, ball):
        if any(w in ("lane", "launching") for w in self.balls.values()):
            self._later(200, ball, lambda: self._to_lane(ball))
            return
        self._place(ball, "lane")
        self.event("swplunger_Hit", ball)
        self.event("swPlungerRest_Hit", ball)

    def _launch(self, ball):
        self.balls[ball] = "launching"

        def leave():
            self._place(ball, "play")
            self.event("swplunger_UnHit", ball)
            self.event("swPlungerRest_UnHit", ball)
            self.event("swBallSaveStart_hit", ball)
        self._later(50, ball, leave)

    def where(self, place):
        return [b for b, w in self.balls.items() if w == place]

    @property
    def in_play(self):
        return self.where("play")

    def ball(self):
        """A ball that can be shot, waiting for one if needed."""
        if not self.in_play:
            self.until(lambda: self.in_play, 15000)
        return self.in_play[0]

    # ---- cabinet ---------------------------------------------------------
    def key(self, code, hold=60):
        self.down(code)
        self.advance(hold)
        self.up(code)

    def down(self, code):
        self.event("Table1_KeyDown", 0, code)

    def up(self, code):
        self.event("Table1_KeyUp", 0, code)

    def new_game(self, players=1):
        self.until("IntroOver", 30000)
        for _ in range(players):
            self.key(COIN)
        for _ in range(players):
            self.key(START)
            self.advance(200)
        self.until(lambda: self.where("lane"), 10000)

    def plunge(self, skillshot=False):
        """Manual plunge. Leaves the top lanes alone unless told otherwise."""
        self.until(lambda: self.where("lane"), 30000)
        ball = self.where("lane")[0]
        self.key(PLUNGER, 400)
        self.until(lambda: self.balls.get(ball) == "play", 3000)
        self.advance(300)
        if not skillshot:
            self.switch("swRightOrbTrigger1")  # ball falls through the orbit, skillshot off
            self.advance(1600)
        return ball

    # ---- shots -----------------------------------------------------------
    def switch(self, name, ball=None, what="hit"):
        return self.event("%s_%s" % (name, what), ball or self.ball())

    def left_orbit(self):
        b = self.ball()
        self.switch("swLeftOrbTrigger1", b)
        self.advance(300)
        self.switch("swLeftOrbTrigger2", b)
        self.advance(50)
        if not self.var("Gate001.collidable"):
            self.advance(250)
            self.switch("swRightOrbTrigger2", b)
            self.advance(300)
            self.switch("swRightOrbTrigger1", b)
        self.advance(1600)

    def right_orbit(self):
        b = self.ball()
        self.switch("swRightOrbTrigger1", b)
        self.advance(300)
        self.switch("swRightOrbTrigger2", b)
        self.advance(50)
        if not self.var("Gate004.collidable"):
            self.advance(250)
            self.switch("swLeftOrbTrigger2", b)
            self.advance(300)
            self.switch("swLeftOrbTrigger1", b)
        self.advance(1600)

    def ship(self):
        """Shot 2: captive ball, or the Mima lock when the jaw is open."""
        if self.var("TargetCockpit.isdropped"):
            b = self.ball()
            self._place(b, "MimaLock")
            self.event("MimaLock_Hit", b)
        else:
            c = self.where("captive")[0]
            self._cmd("ballset %d vely -20" % c)
            self.event("CaptiveTrigger_hit", c)
            self.advance(150)
            self.event("CaptiveTrigger_unhit", c)
            self._cmd("ballset %d vely 0" % c)
        self.advance(1500)

    def vuk2(self, wait=True):
        """Shot 3: spinner lane VUK. Starts a ready multiball."""
        b = self.ball()
        self._place(b, "VUK2")
        self.event("VUK2_Hit", b)
        if wait:
            self.until(lambda: self.balls.get(b) == "play", 15000)

    def ramp(self):
        b = self.ball()
        self.switch("swRampRoll5", b)
        self.advance(300)
        self.switch("swMainRamp", b)
        self.advance(1500)
        self.switch("swRampRoll4", b)  # leaves the ramp
        self.advance(100)

    def sky(self):
        """Shot 6: sky loop, which rolls down through the main ramp switch."""
        b = self.ball()
        self.switch("swSkyRamp", b)
        self.advance(300)
        self.switch("swMainRamp", b)
        self.advance(1500)
        self.switch("swRampRoll4", b)  # leaves the ramp
        self.advance(100)

    def vuk1(self):
        """Mission start / gun VUK."""
        b = self.ball()
        self._place(b, "VUK1")
        self.event("VUK1_Hit", b)
        self.until(lambda: self.balls.get(b) == "play", 15000)

    def gun(self, target=None):
        """Ball fed to the laser cannon and shot at target(), or at nothing."""
        b = self.ball()
        self.switch("swOpenGunTrigger", b)
        self.advance(300)
        self._place(b, "Sw45")
        self.event("swCloseGunTrigger_hit", b)
        self.event("Sw45_hit", b)
        self.advance(500)
        self.key(RIGHT_MAGNA)
        self.until(lambda: self.balls.get(b) == "play", 15000, 10)
        if target:
            target()
        self.advance(1000)

    def scoop(self):
        b = self.ball()
        self._place(b, "ScavengeKicker")
        self.event("ScavengeKicker_Hit", b)
        self.until(lambda: self.balls.get(b) == "play", 20000)

    def harpoon(self):
        """Ship cannon kicker: collects extra ball, adds a ball in multiball."""
        b = self.ball()
        self._place(b, "ShipCannonKicker")
        self.event("ShipCannonKicker_Hit", b)
        self.until(lambda: self.balls.get(b) == "play", 10000)

    def mima_loop(self):
        b = self.ball()
        self._cmd("ballset %d velx 30" % b)
        self.event("swLoopUpTrigger_hit", b)
        self.advance(100)
        self.event("swLoopUpTrigger_unhit", b)
        self.advance(100)

    def bumper(self, n=1):
        self.event("Bumper%d_Hit" % n, self.ball())
        self.advance(150)

    def shot(self, nr):
        {1: self.left_orbit, 2: self.ship, 3: self.vuk2, 4: self.ramp, 5: self.right_orbit, 6: self.sky}[nr]()

    # ---- draining --------------------------------------------------------
    def drain(self, ball=None):
        b = ball or self.ball()
        self._place(b, "Drain")
        self.event("Drain_Hit", b)

    def expire_ballsaver(self):
        self.until("Not bBallSaverActive", 40000, 200)

    def drain_ball(self, skip_bonus=True):
        """Lose every ball in play and go through end of ball."""
        self.expire_ballsaver()
        for _ in range(40):
            if not self.in_play:
                if self.var("mBalls2Eject") == 0 and not set(self.balls.values()) & {"moving", "lane", "launching", "ballrelease"}:
                    break
                self.advance(200)
                continue
            self.drain()
            self.advance(100)
        if skip_bonus:
            self.until("EOB_Bonus Or Tilted", 10000)
            self.advance(100)
            self.key(LEFT)
        self.until("Not EOB_Bonus", 30000)
        self.advance(300)

    def enter_initials(self, initials="ABC"):
        self.until("hsbModeActive", 20000)
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "
        for c in initials:
            for _ in range(letters.index(c)):
                self.key(RIGHT, 20)
            self.key(START, 20)
        self.until("Not hsbModeActive", 20000)

    def finish_game(self, per_ball=None):
        """Drain until game over. per_ball(table, player, ball) may play first."""
        while True:
            self.until(lambda: self.where("lane") or self.var("bAttractMode") or self.var("hsbModeActive"), 60000)
            if self.var("hsbModeActive"):
                self.enter_initials()
                continue
            if self.var("bAttractMode"):
                return
            self.plunge()
            if per_ball:
                per_ball(self, self.var("CurrentPlayer"), self.var("Balls"))
            self.drain_ball()

    # ---- rules -----------------------------------------------------------
    def rollover_wait(self):
        self.advance(1600)

    def light_mission(self):
        """Make the lit orbit all the way around, which lights mission start."""
        self.until("OrbUnlockShot = 1 Or OrbUnlockShot = 5 Or cLightMissionStart1.state = 2", 10000)
        if self.light("cLightMissionStart1") != 2:
            self.left_orbit() if self.var("OrbUnlockShot") == 1 else self.right_orbit()
        assert self.light("cLightMissionStart1") == 2, "orbit did not light mission start"

    def start_mission(self, nr):
        """Light and start mission nr through VUK1. Picks it with the script's own selector."""
        self.light_mission()
        for _ in range(8):
            if self.var("MissionSelect") == nr:
                break
            self.do("Next_MissionSelect")
        assert self.var("MissionSelect") == nr, "mission %d not selectable" % nr
        self.vuk1()
        assert self.var("CurrentMission") == nr, "mission %d did not start" % nr

    def lit_shot(self, kind="mission"):
        for nr in range(1, 7):
            if self.var('GetLightShot(%d,"%s")' % (nr, kind)):
                return nr
        return 0

    def play_mission(self, nr):
        """Play the running mission to completion."""
        getattr(self, "_mission%d" % nr)()

    def _mission1(self):
        for _ in range(3):
            self.gun(lambda: self.shot(self.lit_shot()))

    def _mission2(self):
        for _ in range(25):
            self.mima_loop()

    def _mission3(self):
        for _ in range(4):
            nr = self.lit_shot()
            assert nr, "chase has no lit shot"
            self.shot(nr)

    def _mission4(self):
        for shot in (self.sky, self.ramp, self.sky, self.ramp):
            shot()

    def vascan(self, nr):
        self.drop_target("TargetVascan%d" % nr)

    def drop_target(self, name):
        """Square hit on a roth drop target: moving up before, bouncing back after."""
        b = self.ball()
        prim = name + "p"
        face = math.radians(self.var(prim + ".rotz") - 90)  # straight at the target's face

        def ball(x, y, speed):
            for prop, v in (("x", x), ("y", y), ("velx", speed * math.cos(face) + .01), ("vely", speed * math.sin(face) + .01)):
                self._cmd("ballset %d %s %.3f" % (b, prop, v))
        x, y = self.var(prim + ".x"), self.var(prim + ".y")
        ball(x - 30 * math.cos(face), y - 30 * math.sin(face), 20)
        self.advance(40)  # let the table's Cor tracker sample the speed
        ball(x - 25 * math.cos(face), y - 25 * math.sin(face), -5)
        self.event(name + "_Hit", b)
        self._place(b, "play")
        self._cmd("ballset %d velx 0" % b)
        self.advance(400)

    def enter_portal(self):
        """Ball drops through the open hatch to the lower playfield."""
        self.until("Not hatchtimer.enabled", 30000)
        self.advance(1500)
        self.event("Hatchtrigger_Hit", self.ball())

    def leave_portal(self):
        b = self.ball()
        self._place(b, "KickerDrain")
        self.event("KickerDrain_Hit", b)
        self.advance(100)

    def _mission5(self):
        self.enter_portal()
        for nr in range(1, 7):
            self.vascan(nr)
        self.leave_portal()

    def _mission6(self):
        for i in range(25):
            self.bumper(i % 3 + 1)

    def _mission7(self):
        self.vuk2()
        self.left_orbit()

    def mima_multiball(self):
        """Three captive hits open the ship, three locks, then VUK2."""
        while self.var("NumLocksMima") < 3:
            self.lock_ball()
        self.start_multiball()

    def lock_ball(self):
        for _ in range(12):
            if self.var("TargetCockpit.isdropped"):
                break
            self.ship()
        assert self.var("TargetCockpit.isdropped"), "ship did not open"
        self.ship()
        self.until(lambda: self.in_play, 20000)

    def _collect(self, color, add):
        for _ in range(60):
            if self.var("bMultiBallMode"):
                return  # the last light was VUK2, which also starts the multiball
            lit = [n for n in range(1, 6) if self.light("cLight%s%d" % (color, n)) == 2]
            if lit:
                self.shot(lit[0])
            elif all(self.light("cLight%s%d" % (color, n)) == 1 for n in range(1, 6)):
                return
            else:
                add()
        raise AssertionError("could not collect the %s lights" % color)

    def corey_multiball(self):
        self._collect("Corey", self.sky)
        self.start_multiball()

    def tracy_multiball(self):
        self._collect("Tracy", lambda: self.bumper(1))
        self.start_multiball()

    def start_multiball(self):
        if not self.var("bMultiBallMode"):
            assert self.var("bMultiballReady"), "multiball not ready"
            self.vuk2()
        assert self.var("bMultiBallMode"), "VUK2 did not start the multiball"
        self.until(lambda: len(self.in_play) >= 3, 30000)

    def end_multiball(self):
        """Drain down to one ball."""
        self.expire_ballsaver()
        while len(self.in_play) > 1:
            self.drain()
            self.advance(300)
        self.until("Not bMultiBallMode", 5000)
        self.advance(4000)

    def clear_multiballs(self):
        """Start and finish any multiball that became ready along the way."""
        while self.var("bMultiballReady") and not self.var("bWizardMode"):
            self.start_multiball()
            self.end_multiball()

    def play_to_wizard(self):
        """One ball, real shots only: all missions and multiballs until the wizard starts."""
        for nr in range(1, 8):
            self.clear_multiballs()
            if self.light("cLightMission%d" % nr) != 1:
                self.start_mission(nr)
                self.play_mission(nr)
                self.advance(4000)
        self.clear_multiballs()
        for color, play in (("Mima", self.mima_multiball), ("Corey", self.corey_multiball), ("Tracy", self.tracy_multiball)):
            if self.light("cLight%sMB" % color) == 0:
                play()
                self.end_multiball()
        self.until("WizardPhase = 1", 10000)

    def wizard_phase1(self):
        """Loop the ship; the wall holds the ball, then drops it into phase 2."""
        self.mima_loop()
        self.until("WizardPhase = 2", 15000)

    def wizard_phase2(self):
        for _ in range(20):
            if self.var("WizardOrbShotCount <= 0"):
                break
            self.left_orbit()
        self.until("WizardPhase = 3", 10000)

    def wizard_phase3(self):
        self.enter_portal()
        for targets, hole in (((1, 2, 3), 1), ((4, 5, 6), 2)):
            for nr in targets:
                self.vascan(nr)
            self.switch("swUnderPF%d" % hole)
            self.advance(1500)
        self.leave_portal()
        self.until("WizardPhase = 4", 20000)

    def wizard_phase4(self):
        self.until("Not SpaceWPlatform.timerenabled", 30000)
        for _ in range(4):
            self.ramp()
        self.sky()
        assert self.var("WizardPhase") == 5, "Galdor not defeated"

    def play_wizard(self):
        for phase in range(1, 5):
            getattr(self, "wizard_phase%d" % phase)()
