#!/usr/bin/env python3
"""Read the true object list and the script out of a .vpx file.

usage: vpx_objects.py table.vpx objects.tsv [script.vbs]
Needs olefile (on Debian/Ubuntu: apt install python3-olefile, run with /usr/bin/python3).
"""
import struct
import sys

import olefile

TYPES = {0: "Wall", 1: "Flipper", 2: "Timer", 3: "Plunger", 4: "TextBox", 5: "Bumper", 6: "Trigger", 7: "Light",
         8: "Kicker", 9: "Decal", 10: "Gate", 11: "Spinner", 12: "Ramp", 17: "DispReel", 18: "LightSeq",
         19: "Primitive", 20: "Flasher", 21: "Rubber", 22: "HitTarget"}


def records(data, pos):
    """(tag, payload) of a BIFF stream. Nested records come out flat."""
    while pos + 8 <= len(data):
        size = struct.unpack_from("<i", data, pos)[0]
        tag = data[pos + 4:pos + 8].rstrip(b"\0").decode("latin-1")
        pos += 8
        if tag == "ENDB":
            return
        if tag == "CODE":
            n = struct.unpack_from("<i", data, pos)[0]
            yield tag, data[pos + 4:pos + 4 + n]
            pos += 4 + n
        elif tag == "FONT":  # raw OLE font, no length
            pos += 3 + 1 + 2 + 4
            n = data[pos - 1 + 1] if pos < len(data) else 0
            pos += 1 + n
        else:
            if size < 4:
                raise ValueError("bad record %r at %d" % (tag, pos))
            yield tag, data[pos:pos + size - 4]
            pos += size - 4


def wide(b):
    n = struct.unpack_from("<i", b)[0]
    return b[4:4 + n].decode("utf-16-le")


def num(b, fmt="<f"):
    return struct.unpack_from(fmt, b)[0]


def item(data):
    kind = TYPES.get(struct.unpack_from("<i", data)[0])
    name, p = None, {}
    timer = kind == "Timer"
    for tag, b in records(data, 4):
        if tag == "NAME":
            name = name or wide(b)
        elif tag == "TMON":
            p["enabled" if timer else "timerenabled"] = int(num(b, "<i") != 0)
        elif tag == "TMIN":
            p["interval" if timer else "timerinterval"] = num(b, "<i")
        elif tag in ("VCEN", "VPOS") and "x" not in p:
            p["x"], p["y"] = struct.unpack_from("<ff", b)
            if len(b) >= 12:
                p["z"] = num(b[8:])
        elif tag == "RADI" and kind in ("Kicker", "Trigger", "Bumper"):
            p["radius"] = num(b)
        elif tag == "STAT" and kind == "Light":
            p["state"] = num(b, "<i")
        elif tag == "BINT" and kind == "Light":
            p["blinkinterval"] = num(b, "<i")
        elif tag == "BPAT" and kind == "Light":
            p["blinkpattern"] = b[4:].decode("latin-1")
        elif tag == "EBLD":
            p["enabled"] = int(num(b, "<i") != 0)
        elif tag in ("TVIS", "VSBL", "FVIS", "VSBT") and kind != "Surface":
            p["visible"] = int(num(b, "<i") != 0)
        elif kind == "Flipper" and tag in ("ANGS", "ANGE", "STRG", "ELAS", "ELFO", "FRTN", "FRIC", "RPUP", "TODA", "TODD", "FLPR"):
            p[{"ANGS": "startangle", "ANGE": "endangle", "STRG": "strength", "ELAS": "elasticity", "ELFO": "elasticityfalloff",
               "FRTN": "return", "FRIC": "friction", "RPUP": "rampup", "TODA": "eostorque", "TODD": "eostorqueangle", "FLPR": "length"}[tag]] = num(b)
        elif kind == "Primitive" and tag.startswith("RTV") and tag[3:].isdigit():
            key = ("rotx", "roty", "rotz", "transx", "transy", "transz", "objrotx", "objroty", "objrotz")
            if int(tag[3:]) < 9:
                p[key[int(tag[3:])]] = num(b)
    if kind == "Flipper":
        p["currentangle"] = p.get("startangle", 0)
    if kind == "Light" and p.get("state") not in (0, 1, 2):
        p["state"] = 0
    return kind, name, p


def main():
    ole = olefile.OleFileIO(sys.argv[1])
    game = ole.openstream("GameStg/GameData").read()
    script, size = b"", {}
    for tag, b in records(game, 0):
        if tag == "CODE":
            script = b
        elif tag in ("RGHT", "BOTM"):
            size[tag] = num(b)
    streams = sorted((s[1] for s in ole.listdir() if s[0] == "GameStg" and len(s) == 2), key=lambda n: (len(n), n))
    out, colls, skipped = [], [], []
    for s in streams:
        data = ole.openstream("GameStg/" + s).read() if s.startswith(("GameItem", "Collection")) else None
        if data is None:
            continue
        if s.startswith("Collection"):
            rec = list(records(data, 0))
            colls.append((next(wide(b) for t, b in rec if t == "NAME"), [wide(b) for t, b in rec if t == "ITEM"]))
            continue
        kind, name, p = item(data)
        if not kind or not name:
            skipped.append((s, kind, name))
            continue
        out.append("%s\t%s\t%s" % (name, kind, " ".join("%s=%s" % (k, "%g" % v if isinstance(v, float) else v)
                                                         for k, v in p.items() if v != "")))
    with open(sys.argv[2], "w", encoding="latin-1") as f:
        f.write("# read from the .vpx by tools/vpx_objects.py\n" + "\n".join(sorted(out, key=str.lower)) + "\n")
        for n, m in colls:
            f.write("@%s\t%s\n" % (n, ",".join(m)))
    if len(sys.argv) > 3:
        with open(sys.argv[3], "wb") as f:
            f.write(script)
    print("%d objects, %d collections, script %d bytes, table %s, skipped %s" % (len(out), len(colls), len(script), size, skipped[:5]))


main()
