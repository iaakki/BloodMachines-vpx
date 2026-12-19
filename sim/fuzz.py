#!/usr/bin/env python3
"""Random play, looking for script errors, lost balls and stuck games.

usage: fuzz.py [first_seed] [count] [players] [skill]
skill 0 drains often, 1 makes progress like a good player and gets to the wizard.
Same seed, same game. Prints one line per game and the details of any finding.
"""
import random
import sys

import bm

SHOTS = (["left_orbit", "right_orbit", "ramp", "sky", "ship", "vuk2"] * 3 +
         ["vuk1", "gun", "scoop", "harpoon", "bumper", "mima", "targets", "spinner", "drain", "drain", "lit", "lit", "nudge", "quick"])


def useful(t):
    """What a good player would go for now."""
    if t.var("WizardPhase") == 1:
        return "mima"
    if t.var("WizardPhase") == 2:
        return "left_orbit"
    if t.var("WizardPhase") == 4:
        return "sky" if t.var("finalGaldorHit") else "ramp"
    if t.var("bMultiBallMode"):
        return "drain" if t.var("BallsOnPlayfield") > 1 and not t.var("bBallSaverActive") else "lit"
    if t.var("bMultiballReady"):
        return "vuk2"
    mission = t.var("CurrentMission")
    if mission:
        return {1: "lit" if t.var("Mission1ShotEnabled") else "gun", 2: "mima", 4: "ramp", 6: "bumper"}.get(mission, "lit")
    if t.light("cLightMissionStart1") == 2:
        return "vuk1"
    if t.var("OrbUnlockShot") in (1, 5):
        return "left_orbit" if t.var("OrbUnlockShot") == 1 else "right_orbit"
    for color, add in (("Corey", "sky"), ("Tracy", "bumper")):
        if t.light("cLight%sMB" % color) == 0:
            for n, name in enumerate(("left_orbit", "ship", "vuk2", "ramp", "right_orbit"), 1):
                if t.light("cLight%s%d" % (color, n)) == 2:
                    return name
            return add
    return "ship"


def step(t, rng, trace, skill):
    """One random action on one random ball."""
    shot = useful(t) if rng.random() < skill * .9 else rng.choice(SHOTS)
    trace.append("%.1f %s" % (t.now / 1000, shot))
    if shot == "mima":
        for _ in range(rng.randint(1, 9)):
            t.mima_loop()
    elif shot == "bumper":
        for _ in range(rng.randint(1, 8)):
            t.bumper(rng.randint(1, 3))
    elif shot == "targets":
        for n in (1, 2, 3):
            t.drop_target("TargetScavenge%d" % n)
    elif shot == "spinner":
        for _ in range(10):
            t.event("Spinner1_Spin")
            t.advance(60)
    elif shot == "lit":
        t.shot(t.lit_shot() or rng.randint(1, 6))
    elif shot == "nudge":
        t.key(bm.TILT)
    elif shot == "quick":  # drain while timers of the last shot are still running
        t.drain()
        t.advance(rng.choice((10, 100, 700)))
    elif shot == "drain":
        t.drain()
        t.advance(500)
    else:
        getattr(t, shot)()
    if t.in_play and t.var("hatch_open") and not t.var("hatchtimer.enabled"):
        t.enter_portal()
        for n in rng.sample(range(1, 7), rng.randint(0, 6)):
            t.vascan(n)
        for n in (1, 2):
            if rng.random() < .6:
                t.switch("swUnderPF%d" % n)
        t.leave_portal()


def play(seed, players=2, skill=0.0, limit=1800):
    rng = random.Random(seed)
    trace, found = [], []
    t = bm.Table(seed=seed, strict=False)
    known = len(t.errors)
    t.wizard = False
    try:
        t.new_game(players)
        while not t.var("bAttractMode"):
            if t.now > limit * 1000:
                return t, trace, found  # long game, not a fault
            if t.var("hsbModeActive"):
                t.enter_initials()
            elif t.where("lane"):
                t.plunge(skillshot=rng.random() < .5)
            elif t.in_play and not t.var("Tilted"):
                step(t, rng, trace, skill)
            elif t.in_play:
                t.drain()
                t.advance(300)
            else:
                start = t.now
                while not (t.where("lane") or t.in_play or t.var("hsbModeActive") or t.var("bAttractMode")):
                    t.advance(250)
                    if t.now - start > 60000:
                        raise AssertionError("game stuck: no ball for 60 s")
            t.wizard = t.wizard or bool(t.var("bWizardMode"))
            real = len([w for w in t.balls.values() if w != "captive"])
            if not any(w in ("moving", "kickerdrain") for w in t.balls.values()) and t.var("UnderKicker") == 0:
                count = t.var("BallsOnPlayfield")
                if count != real:
                    raise AssertionError("BallsOnPlayfield = %s but %d balls exist %s" % (count, real, t.balls))
    except (AssertionError, IndexError, KeyError) as e:
        found.append("%s: %s" % (type(e).__name__, e))
    found += sorted({x.split(" ", 1)[1] for x in t.errors[known:]})
    return t, trace, found


def main():
    first, count, players, skill = (float(x) for x in (sys.argv[1:] + ["1", "10", "2", "0"][len(sys.argv) - 1:]))
    first, count, players = int(first), int(count), int(players)
    bad = 0
    for seed in range(first, first + count):
        t, trace, found = play(seed, players, skill)
        state = {k: t.var(k) for k in ("CurrentMission", "WizardPhase", "bMultiBallMode", "mBalls2Eject", "Tilted", "Balls")} \
            if t.p.poll() is None else {}
        print("seed %d: %ds, %d actions, %s%s" % (seed, t.now // 1000, len(trace), "FOUND" if found else "ok",
              ", wizard" if t.wizard else ""), flush=True)
        for f in found:
            print("   ", f[:300])
        if found:
            bad += 1
            print("    state", state, "last:", trace[-6:], flush=True)
        t.close()
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
