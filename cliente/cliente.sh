#!/usr/bin/env bash
# Linux: abre el menú del cliente. Una vez: chmod +x cliente.sh
# El visor 3D necesita PyBullet:  python3 -m pip install ../empaquetado/ur3e_rg2-0.1.0-py3-none-any.whl
cd "$(dirname "$(readlink -f "$0")")"
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" menu_cliente.py
