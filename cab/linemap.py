"""Launches the ball directly (no flipper) from x,y at many angles: finds the line of a shot.
usage: bmlab.py linemap.py x y speed from to step       angle in degrees, 0 = up the table, 90 = right"""
import math
from shotmap import new_ball

FREE = "Set LabBall = Nothing\nFor Each qb In GetBalls : If Abs(qb.velx) + Abs(qb.vely) > .05 And qb.z > 0 And qb.z < 60 And qb.y > 450 And qb.x < 880 Then Set LabBall = qb\nNext\n"


def launch(lab, x, y, speed, angle):
    a = math.radians(angle)
    return lab.vbs(FREE + "If LabBall Is Nothing Then\nOut \"none\"\nElse\nLabEvent \"lab-launch\" : LabTrace = 45 : LabBall.z = 25 : "
                   "Lab_Put LabBall, %s, %s, %.2f, %.2f : Out \"ok\"\nEnd If" % (x, y, speed * math.sin(a), -speed * math.cos(a))) == ["ok"]


def run(Lab, args):
    x, y, v, a, b, c = (float(q) for q in args[:6])
    with Lab(options={"PuP_Pack": 1}, name="linemap") as lab:
        new_ball(lab)
        while a <= b:
            lab.events()
            while not launch(lab, x, y, v, a):
                lab.sleep(.4)
            lab.sleep(2)
            ev = lab.events()
            t = [ms for ms, e in ev if e == "lab-launch"][-1]
            print("angle %5.1f  %s" % (a, ", ".join("%s+%d" % (e, ms - t) for ms, e in ev if ms >= t and ("switch" in e or "ky" in e or "umper" in e or "V" in e[:1] or "save" in e))[:200]), " ".join(e[10:] for ms, e in ev if "trace" in e)[:420], flush=True)
            a += c
