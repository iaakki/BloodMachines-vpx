def run(Lab, args):
    with Lab(options={"PuP_Pack": 1}, name="hello") as lab:
        print(lab.vbs("Dim qb")); lab.seq = max(lab.seq, 1)
        print("HasPuP", lab.get("HasPuP", "PuPMode", "GameTime", "Version" if 0 else "LabTicks"))
        print(lab.balls())
        lab.key("AddCreditKey"); lab.sleep(.5); lab.key("StartGameKey"); lab.sleep(6)
        print(lab.get("bGameInPlay", "BallsOnPlayfield", "bBallInPlungerLane"), lab.balls())
        lab.vbs("LabBlock = True")
        lab.key("PlungerKey", 1.5); lab.sleep(4)
        print(lab.balls()); print(lab.events()[-25:])
        print(lab.grab("pf"), lab.grab("dmd", True))
        lab.sleep(10); print(lab.balls(), lab.get("LabSaves", "Score(1)"))
