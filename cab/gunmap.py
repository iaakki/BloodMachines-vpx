"""Gun map: fires the laser cannon at many angles and lists what the ball hits.
usage: bmlab.py gunmap.py [from to step]"""
import play
from shotmap import new_ball


def run(Lab, args):
    a, b, c = (float(x) for x in args[:3]) if len(args) > 2 else (6, 66, 3)
    with Lab(options={"PuP_Pack": 1}, name="gunmap") as lab:
        new_ball(lab)
        lab.vbs("Dim qn")
        g = a
        while g <= b:
            # put a ball into the gun; the gun cannot be loaded during the start of a mission
            if lab.vbs("Set LabBall = Nothing\nFor Each qb In GetBalls : If Abs(qb.velx) + Abs(qb.vely) > .05 And qb.z > 0 And qb.z < 60 And qb.y > 450 And qb.x < 860 Then Set LabBall = qb\nNext\n"
                       "If LabBall Is Nothing Then\nOut \"none\"\nElse\nLabEvents = \"\" : LabGun = %s : SetLazerReady : Lab_Shot LabBall, \"R\", .835 : Out \"ok\"\nEnd If" % g) != ["ok"]:
                lab.sleep(.4)
                continue
            ok = lab.until("LabGun < 0", 14, .1)
            lab.sleep(2)
            ev = lab.events()
            t = next((ms for ms, e in ev if e.startswith("lab-gun")), None)
            lab.vbs("LabGun = -1")
            print("gun %5.1f %s" % (g, [e for ms, e in ev if t and ms > t and ("switch" in e or "umper" in e or "VUK" in e or "VKU" in e or "ky" in e or "LightShot" in e)][:6] if ok else "not fired"), flush=True)
            g += c
