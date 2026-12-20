"""Plays the three multiballs in the real VPX until each has ended by itself.
The locks/letters are set as collected; the start, jackpots and the end are played.
usage: bmlab.py multiball.py [Mima Corey Tracy]"""
import json
import re
import time

import play

READY = {"Mima": "NumLocksMima = 3",
         "Corey": " : ".join("cLightCorey%d.state = 1" % i for i in range(1, 6)),
         "Tracy": " : ".join("cLightTracy%d.state = 1" % i for i in range(1, 6))}


def run(Lab, args):
    aims = json.load(open(play.HERE + "/aims.json"))
    with Lab(options={"PuP_Pack": 1}, name="mb") as lab:
        p = play.Player(lab, aims)
        play.start_game(lab)
        for who in args or list(READY):
            print("=== %s" % who, flush=True)
            while p.special():
                pass
            lab.vbs("LabBlock = True : %s : Check%sMB" % (READY[who], who))
            mark, t0, on = len(p.trace), time.monotonic(), 0
            while time.monotonic() - t0 < 150:
                if p.special():
                    continue
                mb = p.last["bMultiBallMode"]
                if mb and not on:
                    on = time.monotonic()
                    lab.sleep(3)
                    lab.grab(who, True)
                    lab.grab(who + "-pf")
                if on and not mb:
                    break
                if on and time.monotonic() - on > 70:      # jackpots seen: let the balls drain
                    lab.vbs("LabBlock = False")
                    lab.sleep(.5)
                    continue
                p.shot(play.random.choice(p.want(p.last)))
            p.note()
            ev = [e for ms, e in p.trace[mark:]]
            print("=== %s: %s, jackpots %d, super %d, ended %s, light %s" % (
                who, "started" if on else "NOT started", sum("MB JACKPOT" in e for e in ev), sum("SUPER JACKPOT" in e for e in ev),
                bool(on) and not p.state()["bMultiBallMode"], lab.get("cLight%sMB.state" % who)), flush=True)
            lab.vbs("LabBlock = True")
        print("script errors:", [l for l in lab.log().splitlines() if re.search(r"script error|runtime error|Line: \d+", l, re.I)][:5])
