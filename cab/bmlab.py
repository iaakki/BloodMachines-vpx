#!/usr/bin/env python3
"""Plays a table in the real VPX on the cab, driven by Python. Runs ON the cab.

    bmlab.py scenario.py [args...]        scenario.py defines run(lab, args)

~/bm-lab/table/ holds lab.vpx, lab.vbs (made by make_lab.py) and lab.ini. Uses the cab's own ~/tabletools/legacyfit.py.
Safety: refuses to start while any VPX runs, muted while running (mute state restored), a real button press stops the
run, stops only the VPX it started, hard time limit.
"""
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
sys.path.insert(0, HOME + "/tabletools")
import cabplay as cp  # noqa: E402
import legacyfit as lf  # noqa: E402

TABLE = HOME + "/bm-lab/table"
OUT = HOME + "/bm-lab/out"
CH = "/tmp/bmlab"
MAX_SECS = 1500
GLOBAL = cp.vpxprefdir.prefdir() + "/VPinballX.ini"


class Stopped(Exception):
    pass


class ScriptError(Exception):
    pass


class Lab:
    def __init__(self, options=None, name="lab"):
        """options: {"PuP_Pack": 1}: [TableOption] values for this run only."""
        self.seq, self.p, self.options, self.name = 0, None, options or {}, name

    def __enter__(self):
        if cp.someone_playing():
            raise lf.Busy(cp.someone_playing())
        shutil.rmtree(CH, ignore_errors=True)
        os.makedirs(CH)
        os.makedirs(OUT, exist_ok=True)
        tini = CH + "/trial.ini"
        secs = lf.ini_read(TABLE + "/lab.ini")
        secs.setdefault("TableOption", {}).update({k: str(v) for k, v in self.options.items()})
        lf.ini_write(tini, secs)
        self.logpos = cp.log_size()
        shutil.copy2(GLOBAL, CH + "/global.ini")      # VPX rewrites the global ini on exit
        self.env = lf.hypr_env()
        self.p = subprocess.Popen([lf.VPX, "-TableIni", tini, "-play", TABLE + "/lab.vpx"],
                                  stdout=open(CH + "/launch.log", "w"), stderr=subprocess.STDOUT,
                                  env=dict(lf.session_env(), VPX_FRAMESTATS=CH + "/frames.txt"))
        self.t0 = time.monotonic()
        try:
            self._wait(lambda: cp.player_mapped(self.env), 90, "window")
            cp.hypr(self.env, "dispatch", "movetoworkspace", "4,title:^Visual Pinball Player$")
            self.focus()
            self._wait(lambda: "Static PreRender done" in cp.new_log(self.logpos), 60, "prerender")
            time.sleep(2)
            self.focus()
            print("up after %.0f s" % (time.monotonic() - self.t0), flush=True)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *a):
        if self.p:
            lf.stop_own(self.p, True)
            cp.hypr(self.env, "dispatch", "workspace", "1")
            time.sleep(1)
            d = subprocess.run(["diff", CH + "/global.ini", GLOBAL], capture_output=True, text=True).stdout
            if d:
                print("GLOBAL INI CHANGED (copy of the old one: %s/global-before.ini):\n%s" % (OUT, d[:1500]))
                shutil.copy2(CH + "/global.ini", OUT + "/global-before.ini")
            open("%s/%s.log" % (OUT, self.name), "w").write(self.log())

    def log(self):
        return cp.new_log(self.logpos)

    def focus(self):
        cp.hypr(self.env, "dispatch", "focuswindow", "title:^Visual Pinball Player$")

    def check(self):
        if cp.stop.is_set():
            raise Stopped("real button pressed, or told to end")
        if self.p.poll() is not None:
            raise Stopped("VPX ended")
        if time.monotonic() - self.t0 > MAX_SECS:
            raise Stopped("time limit")

    def _wait(self, cond, secs, what):
        end = time.monotonic() + secs
        while not cond():
            self.check()
            if time.monotonic() > end:
                raise TimeoutError(what)
            time.sleep(0.02 if secs < 30 else 0.3)

    # ---- script ----
    def vbs(self, code, timeout=10):
        """Run VBScript in the table; returns the lines given to Out."""
        self.seq += 1
        n = self.seq
        with open(CH + "/tmp", "w", encoding="latin-1") as f:
            f.write(code.replace("\n", "\r\n"))
        os.rename(CH + "/tmp", "%s/cmd%d" % (CH, n))
        out = "%s/out%d" % (CH, n)
        text = []

        def done():
            try:
                text[:] = [open(out, encoding="latin-1").read()]
            except OSError:
                return False
            return text[0].endswith("END\n")
        self._wait(done, timeout, "answer to: " + code[:80])
        os.remove(out)
        os.remove("%s/cmd%d" % (CH, n))
        lines = text[0].splitlines()[:-1]
        if lines and lines[-1].startswith("ERROR"):
            raise ScriptError("%s in: %s" % (lines[-1], code[:200]))
        return lines

    def get(self, *exprs):
        r = self.vbs("\n".join("Out %s" % e for e in exprs))
        return r[0] if len(exprs) == 1 else r

    def events(self):
        """Events since the last call: [(ms, text)]."""
        r = self.vbs("Out LabEvents : LabEvents = \"\"")
        return [(int(l.split(" ", 1)[0]), l.split(" ", 1)[1].strip()) for l in r if re.match(r"\d+ ", l)]

    def until(self, expr, secs=20, step=0.15):
        end = time.monotonic() + secs
        while self.get("CBool(%s)" % expr) != "True":
            if time.monotonic() > end:
                return False
            time.sleep(step)
        return True

    def sleep(self, secs):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            self.check()
            time.sleep(0.05)

    # ---- player ----
    def key(self, name, hold=0.12):
        """A key as the script sees it: StartGameKey, PlungerKey, LeftFlipperKey, AddCreditKey..."""
        self.vbs("Table1_KeyDown " + name)
        self.sleep(hold)
        self.vbs("Table1_KeyUp " + name)

    def realkey(self, sym, hold=0.15):
        """A key through the window, the way VPX gets it: Shift_L, Shift_R, 5, 1, Return, F12."""
        self.focus()
        lf.key(self.env, sym, "down")
        time.sleep(hold)
        lf.key(self.env, sym, "up")
        time.sleep(0.1)

    def balls(self):
        r = self.vbs("For Each qb In GetBalls : Out qb.id & \" \" & Round(qb.x) & \" \" & Round(qb.y) & \" \" & Round(qb.z)"
                     " & \" \" & Round(qb.velx,1) & \" \" & Round(qb.vely,1) : Next")
        return [tuple(float(x.replace(",", ".")) for x in l.split()) for l in r]

    def grab(self, name, dmd=False):
        path = "%s/%s-%s.png" % (OUT, self.name, name)
        cp.grab(self.env, "0,0 1440x360" if dmd else "0,360 1440x3080", 0.5 if dmd else 0.25, path)
        return path


def main():
    path = os.path.abspath(sys.argv[1])
    spec = importlib.util.spec_from_file_location("scenario", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bmlab"] = sys.modules["__main__"]
    spec.loader.exec_module(mod)
    was_muted = "MUTED" in subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], env=lf.hypr_env(),
                                          capture_output=True, text=True).stdout
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):     # timeout or lost ssh: still stop VPX and unmute
        signal.signal(sig, lambda *a: cp.stop.set())
    cp.watch_buttons()
    lf.mute()
    try:
        mod.run(Lab, sys.argv[2:])
    except (Stopped, lf.Busy) as e:
        print("STOPPED: %s" % e)
    finally:
        if was_muted:
            import atexit
            atexit.unregister(lf.mute)


if __name__ == "__main__":
    main()
