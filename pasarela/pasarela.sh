#!/usr/bin/env bash
# Linux: abre el menú de la pasarela. Una vez: chmod +x pasarela.sh
# Solo necesita python3 (viene con cualquier Linux): la pasarela usa únicamente la biblioteca estándar.
cd "$(dirname "$(readlink -f "$0")")"
exec python3 menu_pasarela.py
