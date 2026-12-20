"""Plays Blood Machines in the real VPX with aimed flipper shots (aims.json), blockers on.
usage: bmlab.py play.py [minutes] [mission number to start with, 0 = any] [PuP_Pack option]
Prints every shot with its result, and what changed in the game. Writes stats.json: hits per shot and aim."""
import json
import os
import random
import re
import time

import linemap

HERE = os.path.dirname(os.path.abspath(__file__))
COINS = "AddCreditKey"
# events that prove a shot
PROOF = {"left_orbit": r"swLeftOrbTrigger[12]", "ship": r"CaptiveTrigger|MimaLock|TargetCockpit", "vuk2": r"VKU2|VUK2",
         "ramp": r"swRampRoll5|swMainRamp", "right_orbit": r"swRightOrbTrigger1", "sky": r"swSkyRamp|SkyloopTrigger",
         "vuk1": r"VUK1", "mima": r"swLoopUpTrigger", "scoop": r"ScavengeKicker", "bumper": r"Bumper\d", "hatch": r"KickerDrain|swUnderPF|Vascan"}
NR = {1: "left_orbit", 2: "ship", 3: "vuk2", 4: "ramp", 5: "right_orbit", 6: "sky"}
STATE = ["WizardPhase", "CurrentMission", "MissionSelect", "bMultiBallMode", "bMultiballReady", "BallsOnPlayfield", "Score(CurrentPlayer)",
         "bGameInPlay", "hsbModeActive", "bBallInPlungerLane", "BallsRemaining(CurrentPlayer)", "NumLocksMima", "hatch_open", "IsEmpty(BallInGun)",
         "cLightMissionStart1.state", "cLightMimaMB.state", "cLightCoreyMB.state", "cLightTracyMB.state", "LabSaves",
         "TotalHeartOfSteelHits", "bWizardMode", "TargetCockpit.isdropped"]
MISSIONS = ["cLightMission%d.state" % n for n in range(1, 8)]
PICK = ("Set LabBall = Nothing\nFor Each qb In GetBalls\nIf Abs(qb.velx) + Abs(qb.vely) > .05 And qb.z > 0 And qb.z < 60 And qb.y > 450 And qb.x > 60 And qb.x < 860 Then Set LabBall = qb\nNext\n"
        "If LabBall Is Nothing Then\nOut \"none\"\nElse\nLab_Shot LabBall, \"%s\", %s : Out \"ok\"\nEnd If")


class Player:
    def __init__(self, lab, aims):
        self.lab, self.aims, self.stats, self.last, self.trace = lab, aims, {}, {}, []

    def state(self):
        names = STATE + MISSIONS
        s = dict(zip(names, self.lab.get(*names)))
        return {k: True if v == "True" else False if v == "False" else float(v.replace(",", ".")) if re.match(r"-?[\d.,]+(E\+\d+)?$", v) else v
                for k, v in s.items()}

    def lit(self, kind):
        r = self.lab.vbs("For qn = 1 To 6 : If GetLightShot(qn, \"%s\") Then Out qn\nNext" % kind)
        return [NR[int(x)] for x in r]

    def want(self, s):
        if s["WizardPhase"] == 1:
            return ["mima"]
        if s["WizardPhase"] == 2:
            return ["left_orbit", "right_orbit"]
        if s["WizardPhase"] == 4:
            return self.lit("galdorshot") or ["ramp", "sky"]
        if s["bMultiBallMode"]:
            for k in ("mimajp", "coreyjp", "tracyjp"):
                if self.lit(k):
                    return self.lit(k)
            return ["ramp", "left_orbit", "right_orbit"]
        if s["bMultiballReady"]:
            return ["vuk2"]
        m = s["CurrentMission"]
        if m == 1:
            return ["vuk1"]
        if m in (3, 4, 7):
            return self.lit("mission") or ["ramp"]
        if m:
            return {2: ["mima"], 5: ["hatch"], 6: ["bumper"]}[m]
        if s["cLightMissionStart1.state"] == 2:
            return ["vuk1"]
        return ["left_orbit", "right_orbit", "ramp", "vuk2", "ship", "scoop", "mima"]

    def shot(self, name):
        lab = self.lab
        aims = self.aims.get(name)
        side, pos = random.choice(aims)[:2] if aims else ("LR"[random.random() < .5], round(random.uniform(.5, .95), 2))
        if side in "AE":
            return self.direct(name, random.choice(aims))
        pos = round(pos + random.uniform(-.006, .006), 4)
        for _ in range(40):
            if lab.vbs(PICK % (side, pos)) == ["ok"]:
                break
            lab.sleep(.25)
            if self.special():
                return
        else:
            return
        lab.until("LabState = 0", 6, .08)
        lab.sleep(2.0)
        self.result(name, "%s%.2f" % (side, pos))

    def direct(self, name, aim):
        """A: launch the ball from x, y with speed and angle. E: raise the switch event (shot not possible otherwise yet)."""
        if aim[0] == "E":
            self.lab.vbs("LabEvent \"lab-flip\" : %s" % aim[1])
        else:
            for _ in range(20):                        # no free ball on the main playfield: give up for now
                if linemap.launch(self.lab, *aim[1:]):
                    break
                self.lab.sleep(.25)
                if self.special():
                    return
            else:
                self.note()
                return
        self.lab.sleep(1.2 if name in ("mima", "bumper") else 2.2)
        self.result(name, "direct")

    def result(self, name, how):
        ev = self.note()
        t = next((ms for ms, e in ev if e.startswith("lab-flip") or e == "lab-launch"), None)
        hit = t is not None and any(re.search(PROOF[name], e) for ms, e in ev if ms > t)
        k = "%s %s" % (name, how)
        n = self.stats.setdefault(name, [0, 0])
        n[0] += 1
        n[1] += hit
        others = sorted({o for o, rx in PROOF.items() if o != name and any(re.search(rx, e) for ms, e in ev if t and ms > t)})
        print("   %-18s %s %s" % (k, "HIT" if hit else "miss", "-> " + ",".join(others) if others and not hit else ""), flush=True)

    def note(self):
        ev = self.lab.events()
        self.trace += ev
        return ev

    def special(self):
        """Things that are not a flipper shot. True if it did something."""
        lab, s = self.lab, self.state()
        for k in ("WizardPhase", "CurrentMission", "bMultiBallMode", "NumLocksMima", "hatch_open", "BallsRemaining(CurrentPlayer)", "bGameInPlay", *MISSIONS):
            if k in self.last and self.last[k] != s[k]:
                print("%5.0f s %s: %s -> %s   score %d" % (time.monotonic() - lab.t0, k, self.last[k], s[k], s["Score(CurrentPlayer)"]), flush=True)
        self.last = s
        if s["hsbModeActive"]:
            lab.key("StartGameKey")
        elif s["bBallInPlungerLane"]:
            lab.key("PlungerKey", 1.4)
            lab.sleep(2)
        elif not s["IsEmpty(BallInGun)"]:
            lit = self.lit("mission" if s["CurrentMission"] == 1 else "guntarget")
            g = self.aims.get("gun", {}).get(lit[0] if lit else "", random.uniform(10, 70))
            lab.vbs("LabGun = %.1f" % g)
            lab.until("IsEmpty(BallInGun)", 12)        # fires by itself after 6-7 s if the angle never comes
            lab.vbs("LabGun = -1")
            lab.sleep(1.8)
            g = "%s for %s" % (g, lit)
            hits = sorted({e for ms, e in self.note() if "arget" in e or "switch" in e})
            print("   gun at %s -> %s" % (g, ", ".join(hits)[:150]), flush=True)
        else:
            return False
        return True


def start_game(lab, players=1):
    lab.vbs("LabBlock = True : LabMini = True : Dim qn")
    lab.until("IntroOver", 30)
    for _ in range(players):
        lab.key(COINS)
        lab.sleep(.3)
    for _ in range(players):
        lab.key("StartGameKey")
        lab.sleep(.4)
    assert lab.until("bBallInPlungerLane", 25), "no ball in the plunger lane"
    lab.sleep(.5)


def run(Lab, args):
    minutes = float(args[0]) if args else 5
    first = int(args[1]) if len(args) > 1 else 0
    aims = json.load(open(HERE + "/aims.json")) if os.path.exists(HERE + "/aims.json") else {}
    with Lab(options={"PuP_Pack": int(args[2]) if len(args) > 2 else 1}, name="play%d" % first) as lab:
        p = Player(lab, aims)
        start_game(lab)
        if first:
            for _ in range(8):
                if lab.get("MissionSelect") == str(first):
                    break
                lab.vbs("Next_MissionSelect")
            print("mission selected:", lab.get("MissionSelect"), flush=True)
        end, pic = time.monotonic() + minutes * 60, 0
        try:
            while time.monotonic() < end:
                if p.special():
                    continue
                if not p.last["bGameInPlay"]:
                    print("game over")
                    break
                p.shot(random.choice(p.want(p.last)))
                if time.monotonic() - lab.t0 > pic * 60:
                    pic += 1
                    lab.grab("dmd%02d" % pic, True)
                    lab.grab("pf%02d" % pic)
        finally:
            try:
                p.note()
                print({k: "%d/%d" % (v[1], v[0]) for k, v in p.stats.items()})
                print({k: p.last[k] for k in STATE})
            finally:
                with open("%s/bm-lab/out/%s-events.txt" % (os.path.expanduser("~"), lab.name), "w") as f:
                    f.writelines("%d %s\n" % e for e in p.trace)
        errs = [l for l in lab.log().splitlines() if re.search(r"script error|runtime error|Line: \d+", l, re.I)]
        print("script errors:", errs[:5])
