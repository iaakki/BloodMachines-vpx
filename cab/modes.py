"""Plays every mission through in the real VPX: starts it with a real VUK1 shot, plays the lit shots until it ends.
usage: bmlab.py modes.py [missions, default 1234567]"""
import json
import os
import re
import time

import play


def idle(p):
    """Finish whatever is running so that a mission can be started."""
    end = time.monotonic() + 120
    while time.monotonic() < end:
        if p.special():
            continue
        s = p.last
        if s["bMultiBallMode"]:     # let balls drain until one is left
            p.lab.vbs("LabBlock = False")
            p.lab.sleep(1)
            continue
        p.lab.vbs("LabBlock = True")
        if not s["CurrentMission"] and not s["hatch_open"] and any(b[3] > 0 and b[2] > 450 for b in p.lab.balls()):
            return True
        p.shot("ramp")
    return False


def run(Lab, args):
    aims = json.load(open(play.HERE + "/aims.json"))
    res = {}
    with Lab(options={"PuP_Pack": 1}, name="modes") as lab:
        p = play.Player(lab, aims)
        play.start_game(lab)
        try:
            for nr in map(int, args[0] if args else "1234567"):
                print("=== mission %d" % nr, flush=True)
                if not idle(p) or not p.last["bGameInPlay"]:
                    print("not idle")
                    break
                lab.vbs("LabMission = %d : cLightMissionStart1.state = 2" % nr)
                for _ in range(8):
                    if p.state()["CurrentMission"]:
                        break
                    if not p.special():
                        p.shot("vuk1")
                lab.vbs("LabMission = 0")
                t0, started, pic = time.monotonic(), p.state()["CurrentMission"], 0
                while time.monotonic() - t0 < (240 if nr == 5 else 130):
                    if p.special():
                        continue
                    if not p.last["CurrentMission"]:
                        break
                    p.shot(play.random.choice(p.want(p.last)))
                    if pic < 2:
                        pic += 1
                        lab.grab("m%d-dmd%d" % (nr, pic), True)
                        lab.grab("m%d-pf%d" % (nr, pic))
                lab.vbs("LabMission = 0")
                st = p.state()["cLightMission%d.state" % nr]
                res[nr] = "started %s, %s after %.0f s" % (started, "COMPLETED" if st == 1 else "not completed", time.monotonic() - t0)
                print("=== mission %d: %s" % (nr, res[nr]), flush=True)
        finally:
            for nr, r in res.items():
                print("mission %d: %s" % (nr, r))
            with open("%s/bm-lab/out/modes-events.txt" % os.path.expanduser("~"), "w") as f:
                f.writelines("%d %s\n" % e for e in p.trace)
        print("script errors:", [l for l in lab.log().splitlines() if re.search(r"script error|runtime error|Line: \d+", l, re.I)][:5])
