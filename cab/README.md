# Play tests in the real VPX

Test harness only, nothing here ships with the table. `make_lab.py` adds hooks and `lab.vbs` to a copy of the script;
`bmlab.py` runs on the cab, starts that copy in VPX and plays it.

    CAB=user@host ./deploy.sh [script.vbs]              # from the dev machine
    cd ~/bm-lab && python3 bmlab.py modes.py     # on the cab: all seven missions

| scenario | does |
|---|---|
| `shotmap.py`, `linemap.py`, `gunmap.py`, `uppermap.py` | find which aim makes which shot → `aims.json` |
| `play.py [minutes]` | plays a normal game |
| `modes.py [1234567]` | every mission, started with a real VUK1 shot |
| `wizard.py` | wizard mode (missions and multiballs set as done first) |
| `multiball.py` | Mima, Corey and Tracy multiball (locks/letters set as collected first) |
| `checks.py pup\|scores\|menu <keys>` | PuP Auto/Off/On; 2 players and the last scores in attract mode; F12 menu |

Not real play: outlanes and the middle are blocked, Mima loops, bumpers and the hatch are launched directly, the sky loop is
a raised switch event.
