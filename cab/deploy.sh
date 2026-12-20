#!/bin/bash
# Put the harness on the cab. usage: deploy.sh [script.vbs]   (default: this repo's script)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=${CAB:?set CAB=user@host}
O="-q -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=${CAB_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
python3 "$HERE/make_lab.py" "${1:-$HERE/../bloodmachines_vpx_script.vbs}" "$T/lab.vbs"
scp $O "$HERE"/*.py "$HERE"/*.json "$HOST:bm-lab/"
scp $O "$T/lab.vbs" "$HOST:bm-lab/table/lab.vbs"
