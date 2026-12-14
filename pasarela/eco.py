#!/usr/bin/env python3
"""Servidor de eco para probar la pasarela sin robot: devuelve cada byte que recibe.

    python3 eco.py            # escucha en 127.0.0.1:9000
"""
import socket
import sys
import threading

IP = "127.0.0.1"
PUERTO = int(sys.argv[1]) if len(sys.argv) > 1 else 9000


def atender(conexion, direccion):
    with conexion:
        while datos := conexion.recv(16384):
            conexion.sendall(datos)
    print(f"eco: {direccion[0]}:{direccion[1]} desconectado", flush=True)


with socket.create_server((IP, PUERTO)) as servidor:
    print(f"eco escuchando en {IP}:{PUERTO} (Ctrl+C para parar)", flush=True)
    try:
        while True:
            conexion, direccion = servidor.accept()
            print(f"eco: conexión de {direccion[0]}:{direccion[1]}", flush=True)
            threading.Thread(target=atender, args=(conexion, direccion), daemon=True).start()
    except KeyboardInterrupt:
        print("eco detenido")
