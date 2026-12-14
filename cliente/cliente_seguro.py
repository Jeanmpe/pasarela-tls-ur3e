#!/usr/bin/env python3
"""
Cliente seguro del UR3e (práctica de seguridad, Fase 4).

Reutiliza el cliente de la interfaz primaria (primaria.py, copiado SIN CAMBIOS de la
práctica del visualizador) y solo cambia el TRANSPORTE (C6):
    · modo pasarela: TLS 1.3 con certificado de cliente → pasarela:3000
    · modo directo : TCP en claro → robot:30001 (para comparar, C7)

Uso (Windows, con el venv del visualizador):
    python cliente_seguro.py                      # vía pasarela, muestra los ángulos
    python cliente_seguro.py --directo            # directo al robot, sin TLS
    python cliente_seguro.py --visor              # además mueve el UR3e de PyBullet
    python cliente_seguro.py --medir 20           # 20 peticiones y sus tiempos (C10)
    python cliente_seguro.py --cert cliente-b     # probar otro certificado de pki_cliente
    python cliente_seguro.py --ca publico/ca-otra.crt
"""

import argparse
import getpass
import json
import os
import socket
import ssl
import statistics
import struct
import sys
import time

# primaria.py importa el visualizador (PyBullet) al cargarse; aquí solo se usa con --visor
from primaria import (ClientePrimaria, TIPO_MENSAJE_ESTADO, TIPO_MENSAJE_ROBOT, ID_ROBOT_INICIAL,
                      angulos_en_grados, angulos_para_simulador)

CARPETA = os.path.dirname(os.path.abspath(__file__))
CONFIG_POR_DEFECTO = os.path.join(CARPETA, "cliente_config.json")
TIEMPO_CONEXION_S = 5.0
TIEMPO_PRIMERA_RESPUESTA_S = 8.0    # > lo que la pasarela tarda como mucho en conectar con el robot (5 s)
TIEMPO_SIN_DATOS_S = 6.0            # después; mayor que el límite de la pasarela (2 s) para que ella avise primero


# ─────────────────────────────────────────────────────────────────────
# Errores explicados al usuario (C8)
# ─────────────────────────────────────────────────────────────────────
class ErrorExplicado(Exception):
    """Error con un título corto y una explicación para el operador."""
    def __init__(self, titulo, explicacion):
        super().__init__(f"{titulo}: {explicacion}")
        self.titulo = titulo
        self.explicacion = explicacion


# Alertas TLS con las que la pasarela rechaza el certificado del CLIENTE
ALERTAS_CERT_CLIENTE = ("CERTIFICATE_REQUIRED", "UNKNOWN_CA", "BAD_CERTIFICATE", "UNSUPPORTED_CERTIFICATE",
                        "CERTIFICATE_UNKNOWN", "CERTIFICATE_EXPIRED", "CERTIFICATE_REVOKED", "DECRYPT_ERROR")


def explicar_error_lectura(error, mensajes_recibidos):
    """C8/C9: en TLS 1.3 el rechazo de NUESTRO certificado llega en la primera lectura."""
    texto = str(error)
    if isinstance(error, ssl.SSLError) and any(a in texto.upper() for a in ALERTAS_CERT_CLIENTE):
        return ErrorExplicado("Certificado del cliente rechazado por la pasarela",
                              f"la pasarela respondió con la alerta «{error.reason}». Revisa que tu certificado "
                              "esté firmado por la CA del laboratorio y tenga uso clientAuth.")
    if mensajes_recibidos == 0 and isinstance(error, (ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError)):
        return ErrorExplicado("Certificado del cliente rechazado por la pasarela (probable)",
                              f"la pasarela cortó la conexión nada más terminar el handshake ({error}). "
                              "Es lo que ocurre cuando no acepta el certificado (por ejemplo, uso serverAuth).")
    if isinstance(error, socket.timeout):
        if mensajes_recibidos == 0:
            return ErrorExplicado("Sin respuesta", "la conexión se abrió pero no llega ningún dato del robot.")
        return ErrorExplicado("Sin datos", f"no llega nada desde hace {TIEMPO_SIN_DATOS_S:.0f} s: ¿se ha caído la red o el robot?")
    return ErrorExplicado("Conexión perdida", texto)


# ─────────────────────────────────────────────────────────────────────
# Transporte: lo ÚNICO que cambia respecto a primaria.py
# ─────────────────────────────────────────────────────────────────────
RUTAS_CLIENTE = ("carpeta_pki", "ca", "certificado", "clave")


def leer_configuracion_cliente(ruta):
    """Lee el JSON; las rutas relativas se toman desde la carpeta del propio JSON (portabilidad)."""
    try:
        with open(ruta, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        raise ErrorExplicado("Configuración no válida", f"no se pudo leer {ruta}: {e}")
    return completar_rutas(cfg, os.path.dirname(os.path.abspath(ruta)))


def completar_rutas(cfg, carpeta_base):
    cfg = dict(cfg)
    for clave in RUTAS_CLIENTE:
        if cfg.get(clave):
            cfg[clave] = os.path.normpath(os.path.join(carpeta_base, os.path.expanduser(cfg[clave])))
    return cfg


def crear_contexto_cliente(cfg, contrasena=None, informar=print):
    """C2–C4. Contexto de cliente hecho a mano: solo la CA del laboratorio (nada del sistema).

    La contraseña solo sirve para descifrar la clave privada en memoria; después se descarta.
    Sin contraseña (modo terminal) se pide con getpass sin mostrarla (C1)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)   # ya activa CERT_REQUIRED y check_hostname (SAN)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3    # C4
    try:
        ctx.load_verify_locations(cafile=cfg["ca"]) # C3: cadena solo contra la CA del laboratorio
    except (OSError, ssl.SSLError) as e:
        raise ErrorExplicado("No se pudo leer la CA", f"{cfg['ca']}: {e}")
    if cfg.get("sin_certificado"):                  # solo para la prueba de aceptación «sin certificado»
        informar("[Prueba] Conectando SIN certificado de cliente")
        return ctx
    if contrasena is None:
        contrasena = getpass.getpass(f"Contraseña de {cfg['clave']}: ")    # C1: sin mostrarla
    try:
        ctx.load_cert_chain(cfg["certificado"], cfg["clave"], password=contrasena)   # C2
    except FileNotFoundError as e:
        raise ErrorExplicado("Falta un fichero", f"no existe {e.filename}")
    except (OSError, ssl.SSLError):
        raise ErrorExplicado("No se pudo cargar tu clave", "¿contraseña incorrecta o certificado y clave que no son pareja?")
    finally:
        del contrasena
    # C3 (uso serverAuth): OpenSSL lo comprueba en el certificado del servidor por defecto.
    return ctx


class ClienteSeguro(ClientePrimaria):
    """ClientePrimaria con transporte elegible. La decodificación de mensajes se hereda tal cual."""

    def __init__(self, ip, puerto, ctx_tls=None):
        super().__init__(ip, puerto)
        self.ctx_tls = ctx_tls            # None = modo directo (TCP en claro)
        self.mensajes_recibidos = 0
        self.tiempos = {}

    def conectar(self):
        destino = "la pasarela" if self.ctx_tls else "el robot"
        t0 = time.perf_counter()
        try:
            crudo = socket.create_connection((self.ip, self.puerto), timeout=TIEMPO_CONEXION_S)
        except ConnectionRefusedError:
            raise ErrorExplicado(f"Conexión rechazada por {destino}",
                                 f"{self.ip}:{self.puerto} responde pero no hay nadie escuchando en ese puerto "
                                 "(¿está arrancada la pasarela / el robot?).")
        except (socket.timeout, TimeoutError, OSError) as e:
            raise ErrorExplicado(f"No se llega a {destino} (inalcanzable)",
                                 f"no se llega a {self.ip}:{self.puerto} ({e}). Revisa la IP, la red y el cortafuegos.")
        self.tiempos["tcp_ms"] = (time.perf_counter() - t0) * 1000

        if self.ctx_tls is None:
            self.socket_cliente = crudo
        else:
            t1 = time.perf_counter()
            try:
                # server_hostname = la IP: Python comprueba que esté en la SAN del certificado (C3)
                self.socket_cliente = self.ctx_tls.wrap_socket(crudo, server_hostname=self.ip)
            except ssl.SSLCertVerificationError as e:
                crudo.close()
                raise ErrorExplicado("Certificado de la pasarela no válido", motivo_certificado(e))
            except ssl.SSLError as e:
                crudo.close()
                if "PROTOCOL_VERSION" in str(e).upper() or "UNSUPPORTED_PROTOCOL" in str(e).upper():
                    raise ErrorExplicado("Versión de TLS no admitida", f"no se pudo negociar TLS 1.3 ({e.reason}).")
                raise ErrorExplicado("Fallo en el handshake TLS", str(e))
            except (socket.timeout, TimeoutError, OSError) as e:
                crudo.close()
                raise ErrorExplicado("Handshake interrumpido", f"la pasarela cortó durante el saludo ({e}).")
            self.tiempos["tls_ms"] = (time.perf_counter() - t1) * 1000
        self.socket_cliente.settimeout(TIEMPO_PRIMERA_RESPUESTA_S)
        self.buffer_recepcion = bytearray()

    def recibir_mensajes(self):
        try:
            mensajes = super().recibir_mensajes()      # la misma lectura de primaria.py
        except ConnectionError as e:
            if isinstance(e, (ConnectionResetError, ConnectionAbortedError)):
                raise explicar_error_lectura(e, self.mensajes_recibidos)
            # recv devolvió 0 bytes
            if self.ctx_tls is not None and self.mensajes_recibidos == 0:
                raise ErrorExplicado("La pasarela cerró la conexión tras el handshake",
                                     "tu certificado es válido, pero no estás en la lista de autorizados "
                                     "o la pasarela no ha podido conectar con el robot. Mira su registro.")
            quien = "La pasarela" if self.ctx_tls else "El robot"
            raise ErrorExplicado(f"{quien} cerró la conexión",
                                 "el otro extremo terminó la sesión (¿robot desconectado o pasarela detenida?).")
        except (ssl.SSLError, socket.timeout, OSError) as e:
            raise explicar_error_lectura(e, self.mensajes_recibidos)
        if mensajes and self.mensajes_recibidos == 0:
            self.socket_cliente.settimeout(TIEMPO_SIN_DATOS_S)
        self.mensajes_recibidos += len(mensajes)
        return mensajes

    def enviar_urscript(self, texto):
        self.socket_cliente.sendall(texto.encode("utf-8"))

    def cerrar(self):
        if self.socket_cliente is not None and self.ctx_tls is not None:
            try:
                self.socket_cliente.settimeout(1)
                self.socket_cliente.unwrap()           # close_notify: cierre ordenado
            except (OSError, ValueError):
                pass
        super().cerrar()


def motivo_certificado(error):
    m = (error.verify_message or str(error)).lower()
    if "mismatch" in m:
        return f"la IP a la que te conectas no está en la SAN del certificado ({error.verify_message})."
    if "self-signed" in m or "local issuer" in m:
        return f"no está firmado por TU CA del laboratorio ({error.verify_message}). ¿CA de otro estudiante?"
    if "expired" in m:
        return f"ha caducado ({error.verify_message})."
    if "purpose" in m:
        return f"no tiene uso de servidor, serverAuth ({error.verify_message})."
    return error.verify_message or str(error)


# ─────────────────────────────────────────────────────────────────────
# Información al conectar (C5)
# ─────────────────────────────────────────────────────────────────────
def datos_sesion(cliente):
    """C5: lo que se enseña al operador al conectar (también lo usa la ventana)."""
    t = cliente.tiempos
    if cliente.ctx_tls is None:
        return {"Modo": f"DIRECTO (TCP en claro) a {cliente.ip}:{cliente.puerto}",
                "Tiempos": f"TCP {t['tcp_ms']:.1f} ms"}
    s = cliente.socket_cliente
    cert = s.getpeercert()
    return {
        "Modo": f"PASARELA {cliente.ip}:{cliente.puerto}",
        "Versión TLS": s.version(),
        "Suite": s.cipher()[0],
        "Pasarela": ", ".join(f"{k}={v}" for rdn in cert["subject"] for k, v in rdn),
        "Emisor": ", ".join(f"{k}={v}" for rdn in cert["issuer"] for k, v in rdn),
        "SAN": ", ".join(f"{k}:{v}" for k, v in cert.get("subjectAltName", ())),
        "Caduca": cert["notAfter"],
        "Tiempos": f"TCP {t['tcp_ms']:.1f} ms + handshake TLS {t['tls_ms']:.1f} ms",
    }


def mostrar_sesion(cliente):
    datos = datos_sesion(cliente)
    print(f"Conectado a {datos.pop('Modo')}")
    for clave, valor in datos.items():
        print(f"  {clave:<12}: {valor}")
    if cliente.ctx_tls is None:
        return
    print("Esperando la primera respuesta (en TLS 1.3 es aquí donde se sabe si la pasarela acepta tu certificado)...")


# ─────────────────────────────────────────────────────────────────────
# Medida de tiempos de petición-respuesta (C10)
# ─────────────────────────────────────────────────────────────────────
def medir(cliente, n, informar=print):
    """Envía n programas URScript mínimos (sin movimiento) y mide cuánto tarda el robot en
    responder con el mensaje que anuncia ese programa (tipo 20, que contiene su nombre)."""
    print = informar                                   # en la ventana, los resultados van a su registro
    print(f"\nMidiendo {n} peticiones (programa URScript sin movimiento → mensaje del robot)...")
    tiempos = []
    for i in range(1, n + 1):
        nombre = f"ping_{i}_{int(time.time()) % 100000}"
        t0 = time.perf_counter()
        cliente.enviar_urscript(f"def {nombre}():\n  textmsg(\"{nombre}\")\nend\n")
        respuesta = None
        while respuesta is None and time.perf_counter() - t0 < 3.0:
            for m in cliente.recibir_mensajes():
                if cliente.leer_cabecera(m)[1] == TIPO_MENSAJE_ROBOT and nombre.encode() in m:
                    respuesta = (time.perf_counter() - t0) * 1000
                    break
        if respuesta is None:
            print(f"  {i:3d}: sin respuesta en 3 s")
        else:
            tiempos.append(respuesta)
            print(f"  {i:3d}: {respuesta:7.1f} ms")
        time.sleep(0.3)
    if tiempos:
        print(f"Resultado: {len(tiempos)}/{n} respuestas · media {statistics.mean(tiempos):.1f} ms · "
              f"mediana {statistics.median(tiempos):.1f} ms · mín {min(tiempos):.1f} · máx {max(tiempos):.1f} ms")
    return tiempos


# ─────────────────────────────────────────────────────────────────────
# Programa principal
# ─────────────────────────────────────────────────────────────────────
def leer_argumentos():
    a = argparse.ArgumentParser(description="Cliente seguro del UR3e (vía pasarela TLS o directo)")
    a.add_argument("config", nargs="?", default=CONFIG_POR_DEFECTO, help="fichero JSON de configuración")
    a.add_argument("--directo", action="store_true", help="conectar al robot sin TLS (C7)")
    a.add_argument("--visor", action="store_true", help="mover el UR3e de PyBullet")
    a.add_argument("--medir", type=int, metavar="N", help="medir N peticiones y salir (C10)")
    a.add_argument("--cert", metavar="NOMBRE", help="usar otro certificado de la carpeta pki (cliente-b, cliente-mal…)")
    a.add_argument("--ca", metavar="RUTA", help="usar otra CA (p. ej. publico/ca-otra.crt)")
    a.add_argument("--sin-cert", action="store_true", help="prueba: conectar sin certificado de cliente")
    a.add_argument("--ip", help="IP de la pasarela distinta a la de la configuración")
    return a.parse_args()


def preparar(cfg, args):
    if args.cert:
        cfg["certificado"] = os.path.join(cfg["carpeta_pki"], args.cert, f"{args.cert}.crt")
        cfg["clave"] = os.path.join(cfg["carpeta_pki"], args.cert, f"{args.cert}.key")
    if args.ca:
        cfg["ca"] = os.path.join(cfg["carpeta_pki"], args.ca)
    if args.ip:
        cfg["pasarela_ip"] = args.ip
    cfg["sin_certificado"] = args.sin_cert
    if args.directo or cfg.get("modo") == "directo":
        return ClienteSeguro(cfg["robot_ip"], cfg["robot_puerto"])
    return ClienteSeguro(cfg["pasarela_ip"], cfg["pasarela_puerto"], crear_contexto_cliente(cfg))


def main():
    args = leer_argumentos()
    cliente = None
    try:
        cfg = leer_configuracion_cliente(args.config)
        cliente = preparar(cfg, args)
        print(f"Conectando con {cliente.ip}:{cliente.puerto}...")
        cliente.conectar()
        mostrar_sesion(cliente)

        if args.medir:
            medir(cliente, args.medir)
            return

        visor = None
        if args.visor:
            from UR3e_rg2.dynamic_ur3e import UR3eRG2   # falla con un aviso claro si no está PyBullet
            visor = UR3eRG2()
        ultimo = 0.0
        while True:                                   # el mismo bucle de lectura que primaria.py
            for mensaje in cliente.recibir_mensajes():
                tipo = cliente.leer_cabecera(mensaje)[1]
                if tipo == TIPO_MENSAJE_ROBOT and (v := cliente.leer_version(mensaje)):
                    print(f"[Robot] software {v}")
                elif tipo == TIPO_MENSAJE_ESTADO:
                    angulos = cliente.extraer_angulos(mensaje)
                    if angulos is None:
                        continue
                    if visor:
                        visor.move_robot(ID_ROBOT_INICIAL, angulos_para_simulador(angulos))
                    if time.monotonic() - ultimo >= 1.0:          # una línea por segundo
                        print(f"q_actual (grados) -> [ {angulos_en_grados(angulos)} ]")
                        ultimo = time.monotonic()
    except ErrorExplicado as e:
        print(f"\n[{e.titulo}] {e.explicacion}")
        sys.exit(1)
    except (ValueError, struct.error) as e:
        print(f"\n[Datos] mensaje del robot no válido: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nCerrando (Ctrl+C)...")
    finally:
        if cliente:
            cliente.cerrar()


if __name__ == "__main__":
    main()
