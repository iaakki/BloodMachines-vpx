"""Shot map: flips from many positions with the real flippers and lists the switches each shot hits.
usage: bmlab.py shotmap.py [repeats] [from to step] [sides, default LR; U = upper flipper]"""
import collections


def new_ball(lab):
    lab.vbs("LabBlock = True")
    lab.key("AddCreditKey"); lab.sleep(.4); lab.key("StartGameKey")
    lab.until("bBallInPlungerLane", 20); lab.sleep(1)
    lab.key("PlungerKey", 1.5)
    lab.until("Not bBallInPlungerLane", 10); lab.sleep(2)


PICK = ("Set LabBall = Nothing\nFor Each qb In GetBalls\nIf Abs(qb.velx) + Abs(qb.vely) > .05 And qb.z > 0 And qb.z < 60 And qb.y > 450 And qb.x < 880 Then Set LabBall = qb\nNext\n"
        "If LabBall Is Nothing Then\nOut \"none\"\nElse\nLabEvents = \"\" : Lab_Shot LabBall, \"%s\", %s : Out \"ok\"\nEnd If")


def shot(lab, side, pos, watch=2.6):
    for _ in range(60):
        if lab.vbs(PICK % (side, pos)) == ["ok"]:
            break
        lab.sleep(.3)
    else:
        return None
    lab.until("LabState = 0", 8, .1)
    lab.sleep(watch)
    ev = lab.events()
    t = next((ms for ms, e in ev if e.startswith("lab-flip")), None)
    if t is None:
        return None
    vel = next((e[8:] for ms, e in ev if e.startswith("lab-vel")), "")
    hits = [(ms - t, e.split(" ", 1)[1] if e.startswith("switch ") else e) for ms, e in ev
            if ms > t and (e.startswith("switch ") or e.startswith("lab-save") or "_hit" in e.lower())]
    return vel, hits


def run(Lab, args):
    n = int(args[0]) if args else 1
    a, b, c = (float(x) for x in args[1:4]) if len(args) > 3 else (.45, 1.0, .05)
    with Lab(options={"PuP_Pack": 1}, name="shotmap") as lab:
        new_ball(lab)
        for side in (args[4] if len(args) > 4 else "LR"):
            pos = a
            while pos <= b + 1e-6:
                for _ in range(n):
                    r = shot(lab, side, round(pos, 3))
                    if r:
                        seen = []
                        for ms, e in r[1]:
                            e = e.replace("_hit", "").replace("_Hit", "")
                            if e not in seen and len(seen) < 6:
                                seen.append(e)
                        print("%s %.3f  vel %-14s %s%s" % (side, pos, r[0], "SKY " if any("ky" in e for ms, e in r[1]) else "", ", ".join(seen)), flush=True)
                    else:
                        print(side, pos, "no shot", flush=True)
                pos += c
        print(lab.get("Score(1)", "LabSaves", "bGameInPlay"))
