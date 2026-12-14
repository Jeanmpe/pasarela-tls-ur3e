#!/usr/bin/env python3
"""
Prueba de aceptación «cuatro clientes a la vez y uno bloqueado» (P10).

Abre a la vez, con el certificado de cliente-a:
  · 3 clientes normales, que leen el estado del robot y cuentan los mensajes por segundo;
  · 1 cliente BLOQUEADO: hace el handshake y después no lee nunca (el robot le sigue enviando);
  · además, 1 conexión TCP muda que ni siquiera saluda (la pasarela la corta a los 10 s).
Si la pasarela está bien hecha, los 3 normales reciben ~10 mensajes/s todo el tiempo.

Uso (Windows, venv del visualizador):
    python prueba_concurrencia.py [segundos]
"""
import json
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "."))
from cliente_seguro import CONFIG_POR_DEFECTO, ClienteSeguro, ErrorExplicado, crear_contexto_cliente  # noqa: E402

DURACION = int(sys.argv[1]) if len(sys.argv) > 1 else 20

with open(CONFIG_POR_DEFECTO, encoding="utf-8") as f:
    cfg = json.load(f)
ctx = crear_contexto_cliente(cfg)          # contraseña una sola vez para todos
destino = (cfg["pasarela_ip"], cfg["pasarela_puerto"])
cuentas = {}
parar = threading.Event()


def normal(n):
    c = ClienteSeguro(*destino, ctx)
    try:
        c.conectar()
        cuentas[n] = []
        inicio = segundo = time.monotonic()
        recibidos = 0
        while not parar.is_set():
            recibidos += len(c.recibir_mensajes())
            if time.monotonic() - segundo >= 1:
                cuentas[n].append(recibidos)
                recibidos, segundo = 0, time.monotonic()
    except ErrorExplicado as e:
        print(f"cliente {n}: [{e.titulo}] {e.explicacion}")
    finally:
        c.cerrar()


def bloqueado():
    c = ClienteSeguro(*destino, ctx)
    c.conectar()
    print("cliente BLOQUEADO conectado: no va a leer nada")
    parar.wait()
    c.cerrar()


mudo = socket.create_connection(destino)
print("conexión TCP muda abierta (no saluda)")
hilos = [threading.Thread(target=bloqueado)] + [threading.Thread(target=normal, args=(n,)) for n in (1, 2, 3)]
for h in hilos:
    h.start()
for t in range(DURACION):
    time.sleep(1)
    print(f"t={t + 1:3d}s  " + "  ".join(f"cliente {n}: {v[-1] if v else 0:3d} msg/s" for n, v in sorted(cuentas.items())))
parar.set()
for h in hilos:
    h.join(5)
mudo.close()
print("\nResumen (mensajes por segundo):")
for n, v in sorted(cuentas.items()):
    if v:
        print(f"  cliente {n}: media {sum(v) / len(v):.1f} · mínimo {min(v)} · máximo {max(v)}")
