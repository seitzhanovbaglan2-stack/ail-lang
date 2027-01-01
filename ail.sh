#!/bin/sh
exec python3 -S -E "$(dirname "$(readlink -f "$0")")/ail.py" "$@"
