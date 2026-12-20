#!/usr/bin/env python3
"""Make the test script for the cab: the normal script plus lab.vbs and its hooks.

usage: make_lab.py script.vbs out.vbs
"""
import os
import re
import sys

src, dst = sys.argv[1:]
text = open(src, "rb").read().decode("latin-1").replace("\r\n", "\n")


def hook(sub, code):
    """Put code on the first line of a sub."""
    global text
    text, n = re.subn(r"(?im)^([ \t]*sub[ \t]+%s\b[^\n]*\n)" % sub, lambda m: m.group(1) + code + "\n", text)
    assert n == 1, (sub, n)


hook("GameTimer_Timer", "\tLab_Tick")
hook("SwitchWasHit", "\tLabEvent \"switch \" & " + re.search(r"(?im)^\s*sub\s+SwitchWasHit\s*\(\s*(?:byval\s+)?(\w+)", text).group(1))
for n in "123":
    hook("Bumper%s_Hit" % n, "\tLabEvent \"Bumper%s\"" % n)
for n in ("SkyloopTrigger_hit", "MimaLock_Hit"):
    hook(n, "\tLabEvent \"%s\"" % n)
i = re.search(r"(?im)^sub WriteToLog\(label, message\)\n", text)
text = text[:i.end()] + "\tLabEvent label & \" \" & message\n" + text[i.end():]
text += open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab.vbs"), encoding="latin-1").read()
open(dst, "wb").write(text.replace("\n", "\r\n").encode("latin-1"))
