"""Short checks in the real VPX. usage: bmlab.py checks.py pup|scores|menu"""
import time

import play


def pup(Lab):
    for mode, what in ((0, "Auto"), (1, "Off"), (2, "On")):
        with Lab(options={"PuP_Pack": mode}, name="pup%d" % mode) as lab:
            lab.sleep(12)
            r = lab.get("PuPMode", "HasPuP", "FlexDMD.Run", "PuPlayer.GetRoot")
            lab.grab("attract", True)
            play.start_game(lab)
            lab.key("PlungerKey", 1.4)
            lab.sleep(6)
            lab.grab("game", True)
            log = lab.log()
            print(what, r, "score", lab.get("Score(1)"), "| PUP start/stop lines:", log.count("PUP Manager start"), log.count("PUP Manager stop"),
                  "| script errors:", log.count("Script Error") + log.count("Runtime error"), flush=True)
        time.sleep(3)


def scores(Lab):
    with Lab(options={"PuP_Pack": 1}, name="scores") as lab:
        play.start_game(lab, 2)
        lab.vbs("LabBlock = False")
        end, n = time.monotonic() + 420, 0
        while time.monotonic() < end:
            s = lab.get("bGameInPlay", "hsbModeActive", "bBallInPlungerLane", "CurrentPlayer", "bAttractMode")
            if s[1] == "True":
                lab.key("StartGameKey")
                lab.sleep(.4)
            elif s[4] == "True":
                break
            elif s[2] == "True":
                n += 1
                lab.key("PlungerKey", 1.4)
                lab.sleep(3 + 1.5 * (n % 2))            # different scores for the players
                lab.vbs("bBallSaverActive = False\nFor Each qb In GetBalls : If qb.y > 450 And qb.x < 880 And qb.z > 0 Then Lab_Put qb, 438, 2060, 0, 10\nNext")
            lab.sleep(.5)
        print("balls played", n, "attract", lab.get("bAttractMode"), "scores", lab.get("Score(1)", "Score(2)"), flush=True)
        lab.sleep(8)
        for k in ("Shift_L", "Shift_R"):        # both flippers, real keys through the window
            play_key(lab, k, "down")
        for i in range(4):
            lab.sleep(1.1)
            lab.grab("both%d" % i, True)
        for k in ("Shift_L", "Shift_R"):
            play_key(lab, k, "up")


def play_key(lab, sym, state):
    import legacyfit as lf
    lf.key(lab.env, sym, state)


def menu(Lab, keys):
    """F12 options menu with real keys: u d (Ctrl), l r (Shift), x (Escape), s (Start = save). The first page's only item is the Live Editor,
    which writes to the global ini: never press l/r on it."""
    sym = {"u": "Control_L", "d": "Control_R", "l": "Shift_L", "r": "Shift_R", "x": "Escape", "s": "1"}
    with Lab(options={"PuP_Pack": 1}, name="menu") as lab:
        lab.until("IntroOver", 30)
        lab.realkey("F12")
        lab.sleep(1)
        for i, k in enumerate(keys):
            lab.realkey(sym[k], .3)
            lab.sleep(.5)
            lab.grab("%02d%s" % (i, k))
            print(i, k, lab.get("DMDColor", "MusicVol"), flush=True)


def run(Lab, args):
    {"pup": pup, "scores": scores, "menu": menu}[args[0]](Lab, *args[1:])
