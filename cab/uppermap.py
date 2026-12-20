"""Upper flipper map: right orbit shots that come round to the upper left flipper, which flips when the ball passes y.
usage: bmlab.py uppermap.py [from to step repeats]"""
from shotmap import PICK, new_ball


def run(Lab, args):
    a, b, c, n = (float(x) for x in args[:4]) if len(args) > 3 else (930, 1010, 10, 2)
    with Lab(options={"PuP_Pack": 1}, name="uppermap") as lab:
        new_ball(lab)
        y = a
        while y <= b:
            done = 0
            for _ in range(int(n) * 4):
                if lab.vbs("LabUpper = %s\n" % y + PICK % ("L", .80)) != ["ok"]:
                    lab.sleep(.4)
                    continue
                fired = lab.until("LabUpper = 0", 6, .1)
                lab.sleep(1.8)
                ev = lab.events()
                lab.vbs("LabUpper = 0")
                if not fired:
                    continue
                t, what = next((ms, e) for ms, e in ev if e.startswith("lab-upper"))
                hits = [e for ms, e in ev if ms > t and not e.startswith("lab-") and ("switch" in e or "ky" in e or "umper" in e or "VUK" in e or "VKU" in e)]
                print("y %4d %s  %s" % (y, what, ", ".join(hits[:6])), [e[10:] for ms, e in ev if "track" in e][::3] if done == 0 else "", flush=True)
                done += 1
                if done >= n:
                    break
            y += c
