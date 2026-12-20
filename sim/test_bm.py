"""Build: cmake -S . -B build && cmake --build build     Run: python3 -m pytest -q
Other script version: BM_SCRIPT=... BM_OBJECTS=... (make the list with tools/vpx_objects.py)"""
import math
import re

import pytest

import bm


@pytest.fixture
def t():
    with bm.Table(strict=False) as table:
        table.known = len(table.errors)
        yield table
        assert table.errors[table.known:] == []


def start(t, players=1):
    t.new_game(players)
    t.plunge()


@pytest.mark.parametrize("nr", range(1, 8))
def test_mission(t, nr):
    start(t)
    t.start_mission(nr)
    t.play_mission(nr)
    t.advance(500)
    assert t.light("cLightMission%d" % nr) == 1
    assert t.var("CurrentMission") == 0


@pytest.mark.parametrize("name", ["Mima", "Corey", "Tracy"])
def test_multiball(t, name):
    start(t)
    getattr(t, name.lower() + "_multiball")()
    t.end_multiball()
    assert t.light("cLight%sMB" % name) == 1


def test_wizard(t):
    start(t)
    t.play_to_wizard()
    t.play_wizard()
    t.until("WizardPhase = 0", 120000)
    assert t.var("bGameInPlay") and not t.var("Tilted")


@pytest.mark.parametrize("players", [1, 2, 3, 4])
def test_full_game(t, players):
    t.new_game(players)
    turns = []
    t.finish_game(lambda t, p, b: turns.append(p))
    assert turns == list(range(1, players + 1)) * 3


@pytest.mark.parametrize("held", [1, 0])  # GaldorLock keeps the winning ball, or misses it
def test_balls_drained_during_credits(t, held):
    start(t)
    t.do("cLightMissionWizard.state = 2 : StartWizard")
    t.play_wizard()
    while len(t.in_play) > held:
        t.drain()
        t.advance(100)
    t.until("WizardPhase = 0", 120000)
    t.until(lambda: t.in_play, 15000)
    t.advance(3000)
    assert len(t.in_play) == 1 == t.var("BallsOnPlayfield")
    t.drain_ball()
    t.until(lambda: t.where("lane"), 20000)
    assert t.var("BallsRemaining(1)") == 2


def scores(t, players):
    return ["{:,}".format(t.var("Score(%d)" % p)) for p in range(1, players + 1)]


def overlay(t, ms):
    """Texts shown on the attract overlay. The in-game score labels under it do not count."""
    seen = []
    for _ in range(int(ms / 100)):
        seen += [v for k, v in t.dmd().items() if k.startswith("overlaytext") and v not in seen]
        t.advance(100)
    return seen


def play_different_scores(t, players):
    t.new_game(players)
    t.finish_game(lambda t, p, b: (t.bumper, t.ramp, t.sky, t.vuk2)[p - 1]())
    assert len(set(scores(t, players))) == players


@pytest.mark.parametrize("players", [1, 2, 4])
def test_attract_shows_every_score(t, players):
    play_different_scores(t, players)
    assert set(scores(t, players)) <= set(overlay(t, 40000))


@pytest.mark.parametrize("wait", [0, 9000, 33000])  # at once, among high scores, during a video
def test_both_flippers_recall_scores(t, wait):
    play_different_scores(t, 3)
    t.advance(wait)
    t.down(bm.LEFT)
    t.down(bm.RIGHT)
    assert set(scores(t, 3)) <= set(overlay(t, 7000))
    t.up(bm.LEFT)
    t.up(bm.RIGHT)
    t.new_game()  # and a game still starts from there
    assert t.var("bGameInPlay")


def test_loads_without_pinup_player(t):
    assert t.load_errors == []


def test_no_magna_cheat(t):
    start(t)
    t.key(bm.RIGHT_MAGNA, 8000)
    assert not t.var("bWizardMode")


def test_staged_flipper():
    with bm.Table(strict=False, options={"Staged Flippers": 1}) as t:
        start(t)
        n = len(t.errors)
        t.key(t.var("KeyUpperLeft"))
        assert t.errors[n:] == []


def finish_phase2(t):
    start(t)
    t.do("cLightMissionWizard.state = 2 : StartWizard")
    t.wizard_phase1()
    t.expire_ballsaver()
    while t.var("WizardOrbShotCount") > 0:
        t.left_orbit()


def test_drain_before_phase3_ends_wizard(t):
    finish_phase2(t)
    t.drain()
    for _ in range(100):
        t.advance(200)
        assert t.var("WizardPhase") != 3
    assert not t.var("bWizardMode")


def test_extra_ball_before_phase3_continues_wizard(t):
    finish_phase2(t)
    t.do("AwardExtraBall")
    t.drain()
    while not t.var("BallsOnPlayfield"):
        assert t.var("WizardPhase") == 2
        t.advance(50)
    t.until("WizardPhase = 3", 5000)
    t.plunge()
    t.wizard_phase3()


def test_phase2_is_scored_once(t):
    finish_phase2(t)
    t.advance(100)
    n = t.var("Score(1)")
    t.right_orbit()
    assert t.var("Score(1)") - n < t.var("score_WizardPhase2Passed")


def test_mission1_awards_what_it_shows(t):
    start(t)
    t.start_mission(1)
    t.play_mission(1)
    want = 2 * t.var("score_Mission1_ShotHit") + t.var("score_Mission1_AllShots")
    assert t.var("Mission1Points(1)") == want


def test_extra_ball_keeps_player_and_ball(t):
    start(t, 2)
    t.do("AwardExtraBall")
    t.drain_ball()
    t.until(lambda: t.where("lane"), 20000)
    assert (t.var("CurrentPlayer"), t.var("BallsRemaining(1)")) == (1, 3)
    t.plunge()
    t.drain_ball()
    t.until(lambda: t.where("lane"), 20000)
    assert (t.var("CurrentPlayer"), t.var("BallsRemaining(1)")) == (2, 2)


def test_ball_saver_returns_ball(t):
    start(t)
    t.drain()
    t.until(lambda: t.in_play, 15000)
    assert t.var("BallsRemaining(1)") == 3 and not t.var("EOB_Bonus")


def test_tilt_loses_ball_and_bonus(t):
    start(t, 2)
    t.ramp()
    for _ in range(6):
        t.key(bm.TILT)
    assert t.var("Tilted")
    score = t.var("Score(1)")
    t.bumper()
    t.drain()
    t.until(lambda: t.where("lane"), 30000)
    assert t.var("Score(1)") == score
    assert t.var("CurrentPlayer") == 2 and not t.var("Tilted")


def test_high_score_entry(t):
    t.new_game(2)

    def ball(t, player, nr):
        t.do("Score(%d) = %d" % (player, 60000000 * player))
    t.finish_game(ball)
    assert t.var("HighScore(0)") >= 120000000 and t.var("HighScore(1)") >= 60000000
    assert t.var("HighScoreName(0)") == "ABC" == t.var("HighScoreName(1)")


def test_scorbit_claim_without_pup(t):
    start(t)
    t.do('Scorbit_PlayerClaimed 1, "ABC"')
    t.advance(5000)


def test_lights_kept_per_player(t):
    start(t, 2)
    t.start_mission(3)
    t.play_mission(3)
    t.drain_ball()
    t.plunge()
    assert t.var("CurrentPlayer") == 2 and t.light("cLightMission3") != 1
    t.drain_ball()
    t.plunge()
    assert t.var("CurrentPlayer") == 1 and t.light("cLightMission3") == 1


def test_endless_game_is_stopped():
    with bm.Table(strict=False, max_game=30) as t:
        with pytest.raises(bm.Runaway):
            while True:
                t.advance(1000)
    with bm.Table(strict=False, max_wall=3) as t:
        with pytest.raises(bm.Runaway):
            while True:
                t.var("Score(1)")
    assert t.log.maxlen


OPTIONS = {  # menu name: (variable, all values)
    "Music Volume": ("MusicVol", (0, .4, 1)), "Callout Volume": ("CalloutVol", (0, .4, 1)),
    "Mechanical Sound Volume": ("VolumeDial", (0, .4, 1)), "Ramp Roll Volume": ("RampRollVolume", (0, .4, 1)),
    "Gun Motor Volume": ("GunMotorSoundLevel", (0, .4, 1)), "Startup Tune": ("StartupTune", (0, 1)),
    "Shaker Motor": ("ShakerMotor", (0, 1, 2, 3)), "Shaker Intensity": ("ShakerIntensity", (0, 1, 2)),
    "DMD Color": ("DMDColor", (1, 2, 3)), "Flipper Style": ("FlipperStyle", (1, 2, 3)),
    "Plunger Lane Style": ("PlungerLaneStyle", (1, 2)), "Warm GI": ("OptionWarmGi", (0, 1)),
    "Dynamic Ball Shadows": ("DynamicBallShadowsOn", (0, 1)), "Ambient Ball Shadow": ("AmbientBallShadowOn", (0, 1, 2)),
    "Flasher Blooms": ("FlasherBloomsEnabled", (0, 1)), "Insert Blooms": ("bInsertBlooms", (0, 1)),
    "Pupil Latency": ("PupilLatency", (0, 1)), "Staged Flippers": ("StagedFlipperMod", (0, 1)),
    "Sling Corner Spin": ("bSlingSpin", (0, 1))}


def test_option_defaults_match_script(t):
    """Without saved options nothing changes from the values at the top of the script."""
    for line in t.source[:250]:
        m = re.match(r"Dim (\w+) : \1 = ([^'\s]+)", line)
        if m and m.group(1) in [v for v, _ in OPTIONS.values()]:
            assert t.var("%s = %s" % m.groups()) or abs(t.var(m.group(1)) - float(m.group(2))) < 1e-6, line
    assert not [e for e in t.log if e["k"] == "bad-option"]


def test_options_change_during_game(t):
    start(t)
    for name, (var, values) in OPTIONS.items():
        before, seen = t.var(var), set()
        for v in values:
            t.option(name, v)
            t.ramp()
            seen.add(t.var(var))
        assert len(seen) == len(values), name
    assert t.in_play


def test_options_apply_to_objects(t):
    start(t)
    t.option("Flipper Style", 3)
    assert t.var("lflip.image") == "flippers03"
    t.option("Plunger Lane Style", 1)
    assert t.var("pPlungerlaneMetal1.visible") and not t.var("pPlungerlaneMetal2.visible")
    red = t.var("FlexDMD.Color")
    t.option("DMD Color", 1)
    assert t.var("FlexDMD.Color") != red
    t.option("Music Volume", .5)
    assert t.var("oPlayer1.settings.volume") == 50


def test_startup_tune_option():
    for on in (0, 1):
        with bm.Table(options={"Startup Tune": on}, strict=False) as t:
            t.advance(1000)
            assert (t.var("CurrentSong") == 5) == bool(on)


# ---- nFozzy physics ----------------------------------------------------------
def put(t, ball, **props):
    for k, v in props.items():
        t._cmd("ballset %d %s %s" % (ball, k, v))


def ball_var(t, ball, prop):
    return t.var("BallProp(%d, \"%s\")" % (ball, prop))


@pytest.fixture
def phys(t):
    """One ball in play, and a way to read it."""
    start(t)
    t.do("Function BallProp(id, p) : Dim b : For Each b In GetBalls : If b.id = id Then BallProp = Eval(\"b.\" & p) : End If : Next : End Function")
    t.b = t.ball()
    return t


def flip_shot(t, side, pos, above=30, raised=False, speed=-40):
    """Ball at pos (0 = pivot, 1 = tip) on a flipper, flip, ball leaves the trigger. Returns velx, vely."""
    name, trig, obj = {"L": ("LeftFlipper", "TriggerLF", "LF"), "R": ("RightFlipper", "TriggerRF", "RF")}[side]
    x0, y0, length = (t.var(name + "." + p) for p in ("x", "y", "length"))
    a = math.radians(t.var(name + ".startangle"))
    put(t, t.b, x=x0 + pos * length * math.sin(a), y=y0 - pos * length * math.cos(a) - above, velx=0.0001, vely=0)
    t.event(trig + "_Hit", t.b)
    if raised:
        t.do("%s.currentangle = %s.endangle" % (name, name))
    t.do(obj + ".Fire")
    put(t, t.b, velx=0.0001, vely=speed)
    t.event(trig + "_UnHit", t.b)
    result = ball_var(t, t.b, "velx"), ball_var(t, t.b, "vely")
    t.do(name + ".RotateToStart")
    t.advance(100)
    return result


@pytest.mark.parametrize("side,sign", [("L", -1), ("R", 1)])
def test_polarity(phys, side, sign):
    for pos, polarity, velocity in ((.5, -5.25, 1), (.8, -3, .968)):
        vx, vy = flip_shot(phys, side, pos)
        assert vy == pytest.approx(-40 * velocity, abs=.01)
        assert abs(vx) == pytest.approx(-polarity * velocity, abs=.02)
        assert vx * sign > 0  # left flipper: to the left, right flipper: to the right


def test_no_polarity_when_far_or_raised(phys):
    assert flip_shot(phys, "L", .5, above=90)[0] == pytest.approx(0, abs=.01)
    assert flip_shot(phys, "L", .5, raised=True)[0] == pytest.approx(0, abs=.01)


def catch(t, dist, parm, velx):
    """Ball hits the left flipper at the moment it is up."""
    t.do("LeftFlipper.currentangle = LFEndAngle : LFCount = GameTime")
    put(t, t.b, x=t.var("LeftFlipper.x") + dist, velx=velx, vely=8)
    t.event("LeftFlipper_Collide", t.b, parm)
    result = ball_var(t, t.b, "velx"), ball_var(t, t.b, "vely")
    t.do("LeftFlipper.RotateToStart")
    t.advance(100)
    return result


def test_live_catch(phys):
    assert catch(phys, 60, 4, 5) == (0, 0)                              # caught
    assert catch(phys, 20, 4, 5) == pytest.approx((5 * .55, 8 * .55))   # near the pivot: only slowed down
    assert catch(phys, 60, 2, 5) == (5, 8)                              # too gentle for a live catch


def test_cradle_collision(phys):
    t = phys
    t.do("CreateMultiballTimer.enabled = False : AddMultiball 1")
    t.until(lambda: len(t.in_play) == 2, 20000)
    a, b = t.in_play
    t.do("LeftFlipper.currentangle = LFEndAngle : Function Pick(id) : Dim q : For Each q In GetBalls : If q.id = id Then Set Pick = q : End If : Next : End Function")
    x, y = t.var("LeftFlipper.x"), t.var("LeftFlipper.y")
    ang = math.radians(t.var("LFEndAngle"))
    put(t, a, x=x + 60 * math.sin(ang), y=y - 60 * math.cos(ang) - 30, velx=3, vely=4)
    for up, want in ((True, 3 * .4), (False, 3)):
        put(t, b, x=476, y=1000, velx=0, vely=3)
        put(t, a, velx=3)
        if not up:
            t.do("LeftFlipper.currentangle = LeftFlipper.startangle")
        t.do("OnBallBallCollision Pick(%d), Pick(%d), 5" % (a, b))
        assert t.var("Pick(%d).velx" % a) == pytest.approx(want)


@pytest.mark.parametrize("speed,cor", [(0, None), (3.77, .97), (15.84, .874), (56, .64)])
def test_rubber_dampener(phys, speed, cor):
    t = phys
    put(t, t.b, velx=speed, vely=0, velz=0)
    t.do("Cor.Update")
    put(t, t.b, velx=-speed * .9 - .01, vely=0, z=40)  # any bounce; high enough to skip the target bouncer
    t.event("dPosts_Hit", t.b, 0)
    if cor:
        assert abs(ball_var(t, t.b, "velx")) == pytest.approx(speed * cor, rel=.002)


PACK = """ScreenNum,ScreenDes,PlayList,PlayFile,Loopit,Active,Priority,CustomPos
12,"fullscreenpop","","",,%s,,"5,0,0,100,100"
1,"DMD","","",,%s,,"5,0,0,100,100"
5,overlay,PuPOverlays,"Reset PupAlpha.png",,off,,
"""
PACK_ON, PACK_OFF = PACK % ("ForcePop", "ForceOn"), PACK % ("off", "off")  # off: the pack's "Option 3 - flexdmd_noPuP"
AUTO, OFF, ON = 0, 1, 2


@pytest.mark.parametrize("mode,pup,pack,uses_pup", [
    (AUTO, False, None, False), (AUTO, "windows", None, False), (AUTO, "vpx", None, False),
    (AUTO, "windows", PACK_ON, True), (AUTO, "vpx", PACK_ON, True),
    (AUTO, "windows", PACK_OFF, False), (AUTO, "vpx", PACK_OFF, False), (AUTO, False, PACK_ON, False),
    (OFF, "vpx", PACK_ON, False), (OFF, "windows", PACK_ON, False), (OFF, False, None, False),
    (ON, "vpx", PACK_ON, True), (ON, "windows", None, True), (ON, False, None, False)])
def test_pup_mode(mode, pup, pack, uses_pup):
    with bm.Table(pup=pup, pack=pack, options={"PuP Pack": mode}) as t:
        assert t.var("HasPuP") == uses_pup
        assert t.var("FlexDMD.Run") != uses_pup
        if pup:  # VPX starts the pack "bloodmach" by itself; in Flex mode the script has to ask for another one to stop it
            packs = [e["pack"] for e in t.log if e["k"] == "pup"]
            assert (packs[-1] == "bloodmach") == uses_pup
        start(t)
        t.ramp()
        assert t.var("Score(1)") > 0


def slam(t, hold=3100):
    """Left flipper button + Start. Past 3 s the table resets."""
    t.down(bm.LEFT)
    t.down(bm.START)
    t.advance(hold)
    t.up(bm.START)
    t.up(bm.LEFT)


def wizard_at(phase):
    def go(t):
        t.play_to_wizard()
        for i in range(1, phase):
            getattr(t, "wizard_phase%d" % i)()
        t.advance(3000)
    return go


def multiball(name):
    def go(t):
        getattr(t, name + "_multiball")()
        t.start_multiball()
        t.advance(5000)
    return go


def mission(nr):
    def go(t):
        t.start_mission(nr)
        t.advance(4000)
    return go


def tilt(t):
    for _ in range(5):
        t.key(bm.TILT)
    assert t.var("Tilted")


def ball_in_gun(t):
    b = t.ball()
    t.switch("swOpenGunTrigger", b)
    t.advance(300)
    t._place(b, "Sw45")
    t.event("swCloseGunTrigger_hit", b)
    t.event("Sw45_hit", b)
    t.advance(1500)


def ball_at_flipper(t):
    for side in ("LF", "RF"):
        t.event("Trigger%s_Hit" % side, t.ball())


def end_of_ball(t):
    t.ramp()
    t.expire_ballsaver()
    t.drain()
    t.advance(4000)


SLAM_FROM = {"plunged": lambda t: None, "tilt": tilt, "gun": ball_in_gun, "flipper": ball_at_flipper, "end of ball": end_of_ball,
             **{"mission %d" % n: mission(n) for n in range(1, 8)}, **{n: multiball(n) for n in ("mima", "corey", "tracy")},
             **{"wizard %d" % n: wizard_at(n) for n in range(1, 6)}}


def table_state(t):
    """What must be like after loading: lights, timers, what is dropped, balls, and the variables that rule the game."""
    with open(bm.OBJECTS, encoding="latin-1") as f:
        types = {c[0].lower(): c[1] for c in (line.rstrip("\n").split("\t") for line in f) if len(c) > 1}
    objects = t._cmd("objects")
    s = {k: v for k, v in objects.items() if types.get(k.split(".")[0]) == "Light" and k.endswith(".state")}
    s.update({k: bool(v) for k, v in objects.items() if types.get(k.split(".")[0]) == "Wall" and k.endswith(".isdropped")})
    s["timers"] = sorted(n for n, _ in t._cmd("timers"))
    s["balls"] = sorted(t.balls.values())
    for v in ("bGameInPlay", "bAttractMode", "bMultiBallMode", "bMultiballReady", "bMissionMode", "bWizardMode", "WizardPhase", "Tilted",
              "BallsOnPlayfield", "bBallInPlungerLane", "PointMultiplier", "SpinnerMultiplier", "bFlippersEnabled", "bPortalFlippersEnabled",
              "PlayersPlayingGame + 0", "CurrentMission + 0", "MissionTimeCurrent > 999", "hsbModeActive", "VorMag.MagnetOn + 0",
              "MiMag.MagnetOn + 0", "GrabMag.MagnetOn + 0", "bumper1.threshold = 666", "NumLocksMima", "MimaCount"):
        s[v] = t.var(v)
    return s


def settled(t):
    """State in attract; lights and timers that come and go there are left out."""
    a = []
    for _ in range(6):
        t.advance(1700)
        a.append(table_state(t))
    moving = set(a[0]["timers"]).union(*[x["timers"] for x in a]) - set(a[0]["timers"]).intersection(*[x["timers"] for x in a])
    for x in a:
        x["timers"] = [n for n in x["timers"] if n not in moving]
    return {k: v for k, v in a[-1].items() if all(x.get(k) == v for x in a)}


@pytest.fixture(scope="module")
def fresh():
    with bm.Table() as t:
        t.until("IntroOver", 30000)
        t.advance(10000)
        return settled(t)


@pytest.mark.parametrize("where", SLAM_FROM)
def test_slam_tilt_is_like_a_new_start(t, fresh, where):
    start(t, 2)
    SLAM_FROM[where](t)
    slam(t)
    assert t.var("Slammed")
    t.until("not Slammed", 5000)
    t.advance(10000)
    now = settled(t)
    assert {k: (v, now[k]) for k, v in fresh.items() if k in now and now[k] != v} == {}
    start(t)                                   # and the next game is a normal one
    assert t.var("PlayersPlayingGame") == 1 and t.var("CurrentPlayer") == 1 and t.var("Balls") == 1
    t.start_mission(2)
    t.play_mission(2)
    t.advance(500)
    assert t.light("cLightMission2") == 1
    t.drain_ball()
    t.finish_game()


def test_slam_tilt_saves_no_score(t):
    start(t)
    best = t.var("HighScore(0)")
    t.do("Score(1) = 999999999")
    slam(t)
    t.advance(5000)
    assert not t.var("hsbModeActive") and t.var("HighScore(0)") == best


def test_slam_tilt_during_high_score_entry(t):
    t.new_game()
    t.do("Score(1) = 999999999")
    for _ in range(3):
        t.plunge()
        t.drain_ball()
        if t.var("BallsRemaining(1)") <= 0:
            break
    t.until("hsbModeActive", 60000)
    slam(t)
    t.advance(5000)
    assert t.var("bAttractMode") and not t.var("hsbModeActive")
    start(t)


def test_slam_tilt_in_attract(t):
    t.until("IntroOver", 30000)
    t.advance(3000)
    slam(t)
    t.advance(5000)
    assert t.var("bAttractMode") and not t.var("bGameInPlay")
    start(t)


def test_slam_tilt_key(t):
    start(t)
    t.key(199)
    t.advance(5000)
    assert t.var("bAttractMode") and not t.var("bGameInPlay")


@pytest.mark.parametrize("first,second", [(bm.START, bm.LEFT), (bm.LEFT, bm.START)])
def test_slam_tilt_either_button_first(t, first, second):
    start(t)
    t.down(first)
    t.advance(500)
    t.down(second)
    t.advance(2900)
    assert not t.var("Slammed")
    t.advance(200)
    assert t.var("Slammed")


def test_start_works_with_left_flipper_held(t):
    t.new_game()
    t.key(bm.COIN)
    slam(t, 1000)                              # too short for a slam tilt: Start counts when released
    assert t.var("PlayersPlayingGame") == 2 and not t.var("Slammed")
    t.advance(5000)
    assert t.var("bGameInPlay") and not t.var("Slammed")
