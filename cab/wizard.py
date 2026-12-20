"""Plays the wizard mode in the real VPX. The way there is skipped: all missions and multiballs are set as done.
usage: bmlab.py wizard.py"""
import json
import os
import re
import time

import play


def run(Lab, args):
    aims = json.load(open(play.HERE + "/aims.json"))
    aims["mima"] = [["R", 0.62]]                       # through the ship loop
    with Lab(options={"PuP_Pack": 1}, name="wizard") as lab:
        p = play.Player(lab, aims)
        play.start_game(lab)
        while p.special():
            pass
        lab.vbs("\n".join(["cLight%sMB.state = 1" % c for c in ("Mima", "Corey", "Tracy")] + ["cLightMission%d.state = 1" % n for n in range(1, 8)] + ["StartWizard"]))
        t0, seen = time.monotonic(), None
        try:
            while time.monotonic() - t0 < 500:
                busy = p.special()
                ph = p.last["WizardPhase"]
                if ph != seen:
                    print("=== %3.0f s phase %s" % (time.monotonic() - t0, ph), flush=True)
                    if seen and ph == 0:
                        break
                    seen = ph
                    lab.grab("ph%d" % ph, True)
                    lab.grab("ph%d-pf" % ph)
                if busy:
                    continue
                if ph == 3:
                    p.shot("hatch")
                elif ph == 4:
                    if lab.get("finalGaldorHit") == "True":
                        p.shot("sky")
                    else:
                        p.shot(play.random.choice(p.lit("galdorshot") or ["ramp"]))
                elif ph == 5:
                    lab.vbs("LabBlock = False")        # the balls have to drain during the credits
                    lab.sleep(1)
                else:
                    p.shot(play.random.choice(p.want(p.last)))
            for _ in range(4):
                lab.sleep(5)
                print("balls", lab.get("BallsOnPlayfield", "bBallInPlungerLane", "BallsRemaining(1)", "bGameInPlay"), len(lab.balls()) - 1, flush=True)
            print("after the wizard:", lab.get("WizardPhase", "bWizardMode", "BallsOnPlayfield", "bGameInPlay", "Score(1)"), lab.balls(), flush=True)
            lab.grab("after", True)
        finally:
            p.note()
            print({k: "%d/%d" % (v[1], v[0]) for k, v in p.stats.items()})
            with open("%s/bm-lab/out/wizard-events.txt" % os.path.expanduser("~"), "w") as f:
                f.writelines("%d %s\n" % e for e in p.trace if "trace" not in e[1])
        print("script errors:", [l for l in lab.log().splitlines() if re.search(r"script error|runtime error|Line: \d+", l, re.I)][:5])
