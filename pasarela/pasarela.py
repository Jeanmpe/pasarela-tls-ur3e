#!/usr/bin/env python3
"""
Pasarela TLS para el robot UR3e (práctica de seguridad, Fase 3).

    cliente ──TLS 1.3 + certificado──▶ PASARELA ──TCP en claro──▶ robot (o servidor de eco)

Uso en terminal (Linux, WSL o Windows):
    python3 pasarela.py config_pasarela.json
Uso con menú: doble clic en «ejecutables/Pasarela/Pasarela.exe» (Windows, sin Python)
o «pasarela.sh» (Linux); los dos abren menu_pasarela.py, que usa este mismo módulo.

La contraseña de la clave privada se pide al arrancar con getpass (no se ve al
escribirla): no está ni en el código ni en la configuración (P2).
Las rutas relativas del fichero de configuración se toman desde la carpeta de ese
fichero, para poder llevar la carpeta completa a otro PC.

Hilos (ver informe/fase2_diseno.md):
    · principal ("portero"): acepta conexiones y crea un hilo de sesión por cliente
    · sesión ("encargado"): handshake, autorización, conexión con el destino,
      lanza las dos cintas y, al final, cierra todo de forma ordenada
    · cinta cliente→destino y cinta destino→cliente: copian bytes sin mirarlos
"""

import getpass
import json
import logging
import os
import select
import socket
import ssl
import sys
import threading

TAM_BLOQUE = 16384          # bytes que se leen de una vez (no tiene por qué ser un mensaje entero, P12)
ESPERA_CINTA_S = 0.5        # cada cuánto mira la cinta del cliente si hay que parar
ESPERA_ACCEPT_S = 1.0       # cada cuánto mira el portero si hay que parar (Ctrl+C)

registro = logging.getLogger("pasarela")


class ErrorConfiguracion(Exception):
    """Fallo al leer la configuración o al cargar el certificado y la clave."""


# ─────────────────────────────────────────────────────────────────────
# Configuración y contexto TLS
# ─────────────────────────────────────────────────────────────────────
RUTAS = ("certificado", "clave", "ca", "registro")


def leer_configuracion(ruta):
    try:
        with open(ruta, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        raise ErrorConfiguracion(f"No se pudo leer {ruta}: {e}")
    return completar_configuracion(cfg, os.path.dirname(os.path.abspath(ruta)))


def completar_configuracion(cfg, carpeta_base):
    """Comprueba los campos, pone valores por defecto y convierte rutas relativas en absolutas."""
    cfg = dict(cfg)
    obligatorios = ["escucha_ip", "escucha_puerto", "destino_ip", "destino_puerto",
                    "certificado", "clave", "ca", "autorizados"]
    faltan = [c for c in obligatorios if c not in cfg]
    if faltan:
        raise ErrorConfiguracion(f"Faltan campos en la configuración: {', '.join(faltan)}")
    if cfg["escucha_ip"] in ("", "0.0.0.0", "::"):
        raise ErrorConfiguracion("escucha_ip debe ser la IP concreta de la pasarela, no todas las direcciones (P1)")
    cfg.setdefault("tiempo_handshake_s", 10)
    cfg.setdefault("tiempo_conexion_destino_s", 5)
    cfg.setdefault("max_clientes", 8)
    cfg.setdefault("tiempo_sin_datos_destino_s", 2)   # 0 = sin límite
    cfg.setdefault("registro", "pasarela.log")
    for clave in RUTAS:
        cfg[clave] = os.path.normpath(os.path.join(carpeta_base, os.path.expanduser(cfg[clave])))
    return cfg


def ips_del_certificado(ruta):
    """IP que lleva la SAN de un certificado (para avisar si no coincide con la IP de escucha)."""
    try:
        datos = ssl._ssl._test_decode_cert(ruta)    # decodificador interno de Python, solo lectura
    except (OSError, ssl.SSLError, AttributeError):
        return None
    return [v for k, v in datos.get("subjectAltName", ()) if k == "IP Address"]


def aviso_permisos_clave(ruta):
    """En Linux la clave debería ser -rw------- (solo su dueño). En Windows no se comprueba."""
    if os.name != "posix":
        return None
    try:
        modo = os.stat(ruta).st_mode & 0o777
    except OSError:
        return None
    if modo & 0o077:
        return f"la clave {ruta} tiene permisos {oct(modo)}: deberían ser 0o600 (chmod 600)"
    return None


FORMATO_REGISTRO = logging.Formatter("%(asctime)s | %(message)s", "%Y-%m-%d %H:%M:%S")


def configurar_registro(fichero, por_pantalla=True):
    formato = FORMATO_REGISTRO
    registro.setLevel(logging.INFO)
    for viejo in list(registro.handlers):          # al volver a arrancar desde la ventana
        registro.removeHandler(viejo)
        viejo.close()
    manejadores = [logging.FileHandler(fichero, encoding="utf-8")]
    if por_pantalla:
        manejadores.append(logging.StreamHandler())
    for manejador in manejadores:
        manejador.setFormatter(formato)
        registro.addHandler(manejador)


def crear_contexto(cfg, contrasena=None):
    """Contexto de SERVIDOR hecho a mano (no create_default_context: cargaría las CA del sistema).

    La contraseña solo se usa aquí, para descifrar la clave privada en memoria; después se
    descarta. Si no se pasa (modo terminal), se pide con getpass sin mostrarla."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3        # P3: solo TLS 1.3
    ctx.verify_mode = ssl.CERT_REQUIRED                 # P4: certificado obligatorio
    try:
        ctx.load_verify_locations(cafile=cfg["ca"])     # P5: solo la CA del laboratorio
    except (OSError, ssl.SSLError) as e:
        raise ErrorConfiguracion(f"No se pudo leer la CA {cfg['ca']}: {e}")
    if contrasena is None:
        contrasena = getpass.getpass(f"Contraseña de {cfg['clave']}: ")
    try:
        ctx.load_cert_chain(cfg["certificado"], cfg["clave"], password=contrasena)  # P2
    except FileNotFoundError as e:
        raise ErrorConfiguracion(f"No existe el fichero {e.filename}")
    except (OSError, ssl.SSLError) as e:
        raise ErrorConfiguracion("No se pudo cargar el certificado o la clave: ¿contraseña incorrecta "
                                 f"o certificado y clave que no son pareja? ({e})")
    finally:
        del contrasena
    # P6 (clientAuth): OpenSSL rechaza solo los certificados de cliente sin ese uso.
    return ctx


def cn_del_certificado(cert):
    for rdn in cert.get("subject", ()):
        for clave, valor in rdn:
            if clave == "commonName":
                return valor
    return None


# ─────────────────────────────────────────────────────────────────────
# Una sesión = un cliente
# ─────────────────────────────────────────────────────────────────────
class Sesion:
    def __init__(self, pasarela, crudo, direccion):
        self.p = pasarela
        self.crudo = crudo                  # socket TCP recién aceptado
        self.tls = None                     # socket TLS tras el handshake
        self.destino = None                 # socket TCP hacia el robot
        self.origen = f"{direccion[0]}:{direccion[1]}"
        self.cn = "-"
        self.version = "-"
        self.suite = "-"
        self.fin = threading.Event()        # lo activa la primera cinta que termina (o Ctrl+C)
        self.motivo = None
        self.cerrojo = threading.Lock()     # para que el motivo se apunte una sola vez
        self.turno_tls = threading.Lock()   # una sola operación a la vez sobre la conexión TLS
        self.enviados = 0                   # cliente → destino
        self.recibidos = 0                  # destino → cliente
        self.hilo = threading.Thread(target=self.ejecutar, name=f"sesion-{self.origen}")

    def log(self, texto):
        registro.info(f"{self.origen} | {self.cn} | {self.version} | {self.suite} | {texto}")

    def terminar(self, motivo):
        """Lo llaman las cintas o el portero: avisa de que la sesión debe acabar (una sola vez)."""
        with self.cerrojo:
            if self.motivo is None:
                self.motivo = motivo
        self.fin.set()

    # ---- hilo de sesión ("encargado") --------------------------------
    def ejecutar(self):
        try:
            if not self.saludar():
                return
            if self.cn not in self.p.cfg["autorizados"]:                       # P7
                self.log(f"RECHAZADO: CN {self.cn} no autorizado")
                self.cerrar_tls()
                return
            if not self.conectar_destino():                                    # P13
                self.cerrar_tls()
                return
            self.reenviar()
        except Exception as e:                                                 # nunca tumbar la pasarela
            self.log(f"ERROR inesperado: {e!r}")
            self.cerrar_tls()
        finally:
            self.p.quitar_sesion(self)

    def saludar(self):
        self.crudo.settimeout(self.p.cfg["tiempo_handshake_s"])               # P8
        try:
            self.tls = self.p.ctx.wrap_socket(self.crudo, server_side=True)
        except (socket.timeout, TimeoutError):
            self.log("RECHAZADO: tiempo de handshake agotado")
        except ssl.SSLError as e:
            motivo = getattr(e, "verify_message", None) or e.reason or str(e)
            self.log(f"RECHAZADO en el handshake: {motivo}")
        except OSError as e:
            self.log(f"RECHAZADO: conexión perdida en el handshake ({e})")
        else:
            self.cn = cn_del_certificado(self.tls.getpeercert()) or "?"
            self.version = self.tls.version()
            self.suite = self.tls.cipher()[0]
            self.log("handshake correcto")
            return True
        self.crudo.close()
        return False

    def conectar_destino(self):
        destino = (self.p.cfg["destino_ip"], self.p.cfg["destino_puerto"])
        try:
            self.destino = socket.create_connection(destino, timeout=self.p.cfg["tiempo_conexion_destino_s"])
        except OSError as e:
            self.log(f"CERRADO: destino {destino[0]}:{destino[1]} inalcanzable ({e})")
            return False
        # El robot envía su estado sin parar (10 Hz). Si se calla, se ha caído aunque no haya
        # cerrado la conexión TCP (p. ej., se apaga la VM o se corta el cable): se detecta por tiempo.
        self.destino.settimeout(self.p.cfg["tiempo_sin_datos_destino_s"] or None)
        # El socket TLS lo usan dos cintas. Una conexión TLS no admite dos operaciones a la vez,
        # así que se usa por turnos (self.turno_tls) y en modo «no bloqueante»: nadie se queda
        # esperando con el turno cogido; la espera se hace fuera, con select().
        self.tls.setblocking(False)
        self.log(f"CONECTADO al destino {destino[0]}:{destino[1]}")
        return True

    def reenviar(self):
        cintas = [
            threading.Thread(target=self.cinta_cliente_a_destino, name=f"c→d {self.origen}"),
            threading.Thread(target=self.cinta_destino_a_cliente, name=f"d→c {self.origen}"),
        ]
        for c in cintas:
            c.start()
        self.fin.wait()                                                         # P14: basta con que acabe una

        # 1) Cerrar el lado del destino: despierta a la cinta destino→cliente.
        try:
            self.destino.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.destino.close()
        # 2) Esperar a las cintas. La del cliente mira self.fin cada 0,5 s.
        for c in cintas:
            c.join(timeout=3)
        # 3) Cierre TLS ordenado con el cliente (close_notify), ya sin otros hilos usándolo.
        self.cerrar_tls()
        self.log(f"CERRADO: {self.motivo} (cliente→destino {self.enviados} B, destino→cliente {self.recibidos} B)")

    def cerrar_tls(self):
        """Envía close_notify (cierre ordenado) y cierra el socket del cliente."""
        if self.tls is None:
            return
        try:
            self.tls.settimeout(1)       # vuelve a modo bloqueante (máx. 1 s); ya no hay cintas
            self.tls.unwrap()            # envía close_notify y espera el del cliente (máx. 1 s)
        except (OSError, ValueError):
            pass                         # el cliente ya no está: no pasa nada
        finally:
            self.tls.close()

    # ---- las dos cintas --------------------------------------------
    def cinta_cliente_a_destino(self):
        try:
            while not self.fin.is_set():
                with self.turno_tls:
                    try:
                        datos = self.tls.recv(TAM_BLOQUE)
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
                        datos = None                                            # aún no hay nada
                if datos is None:
                    select.select([self.tls], [], [], ESPERA_CINTA_S)           # esperar SIN el turno
                    continue
                if not datos:                                                   # P15: 0 bytes
                    self.terminar(f"{self.cn} cerró la conexión")
                    return
                self.destino.sendall(datos)                                     # P12: tal cual
                self.enviados += len(datos)
        except ssl.SSLEOFError:
            self.terminar(f"{self.cn} cortó la conexión sin close_notify")
        except OSError as e:
            self.terminar(f"error en la cinta cliente→destino: {e}")
        finally:
            self.fin.set()

    def enviar_al_cliente(self, datos):
        """sendall por turnos: escribe lo que se pueda y, si la red está llena, espera sin el turno."""
        pendiente = memoryview(datos)
        while pendiente:
            if self.fin.is_set():
                raise ConnectionAbortedError("sesión cerrándose")
            with self.turno_tls:
                try:
                    n = self.tls.send(pendiente)
                except (ssl.SSLWantWriteError, ssl.SSLWantReadError):
                    n = 0
            if n:
                pendiente = pendiente[n:]
            else:
                select.select([], [self.tls], [], ESPERA_CINTA_S)

    def cinta_destino_a_cliente(self):
        try:
            while True:
                datos = self.destino.recv(TAM_BLOQUE)
                if not datos:                                                   # P15
                    self.terminar("el destino cerró la conexión")
                    return
                self.enviar_al_cliente(datos)                                   # TLS lo cifra
                self.recibidos += len(datos)
        except (socket.timeout, TimeoutError):
            self.terminar(f"el destino no envía datos desde hace {self.p.cfg['tiempo_sin_datos_destino_s']} s (¿robot caído?)")
        except OSError as e:
            self.terminar("cierre local" if self.fin.is_set() else f"error en la cinta destino→cliente: {e}")
        finally:
            self.fin.set()


# ─────────────────────────────────────────────────────────────────────
# La pasarela (hilo principal, "portero")
# ─────────────────────────────────────────────────────────────────────
class Pasarela:
    def __init__(self, cfg, contrasena=None):
        self.cfg = cfg
        self.ctx = crear_contexto(cfg, contrasena)
        self.sesiones = set()
        self.cerrojo = threading.Lock()
        self.parar = threading.Event()      # la ventana lo activa con el botón «Detener»

    def numero_sesiones(self):
        with self.cerrojo:
            return len(self.sesiones)

    def quitar_sesion(self, sesion):
        with self.cerrojo:
            self.sesiones.discard(sesion)

    def servir(self):
        escucha = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            # En Windows, SO_REUSEADDR dejaría a otro programa «robar» el puerto: se pide exclusividad
            escucha.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            escucha.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            escucha.bind((self.cfg["escucha_ip"], self.cfg["escucha_puerto"]))      # P1
        except OSError as e:
            escucha.close()
            raise ErrorConfiguracion(f"No se puede escuchar en {self.cfg['escucha_ip']}:{self.cfg['escucha_puerto']} "
                                     f"({e}). ¿Esa IP es de este PC? ¿Hay otra pasarela abierta?")
        escucha.listen()
        escucha.settimeout(ESPERA_ACCEPT_S)
        registro.info(f"pasarela escuchando en {self.cfg['escucha_ip']}:{self.cfg['escucha_puerto']} → "
                      f"destino {self.cfg['destino_ip']}:{self.cfg['destino_puerto']} · "
                      f"autorizados: {', '.join(self.cfg['autorizados'])}")
        try:
            while not self.parar.is_set():
                try:
                    crudo, direccion = escucha.accept()
                except (socket.timeout, TimeoutError):
                    continue                     # vuelta para que Ctrl+C se atienda enseguida
                with self.cerrojo:
                    llenos = len(self.sesiones) >= self.cfg["max_clientes"]
                    if not llenos:
                        sesion = Sesion(self, crudo, direccion)
                        self.sesiones.add(sesion)
                if llenos:
                    registro.info(f"{direccion[0]}:{direccion[1]} | - | - | - | RECHAZADO: máximo de clientes alcanzado")
                    crudo.close()
                    continue
                sesion.hilo.start()              # P10: cada cliente en su propio hilo
        except KeyboardInterrupt:
            pass
        finally:
            self.detener(escucha)

    def detener(self, escucha):                                                  # P16
        escucha.close()
        with self.cerrojo:
            abiertas = list(self.sesiones)
        for s in abiertas:
            s.terminar("pasarela detenida")
        for s in abiertas:
            s.hilo.join(timeout=15)
        registro.info(f"pasarela detenida ({len(abiertas)} sesiones cerradas)")


def main():
    if len(sys.argv) != 2:
        sys.exit("Uso: python3 pasarela.py config_pasarela.json")
    try:
        cfg = leer_configuracion(sys.argv[1])
        configurar_registro(cfg["registro"])
        if aviso := aviso_permisos_clave(cfg["clave"]):
            registro.info(f"AVISO: {aviso}")
        Pasarela(cfg).servir()
    except ErrorConfiguracion as e:
        sys.exit(f"[Error] {e}")


if __name__ == "__main__":
    main()
