#!/usr/bin/env python3
"""
Menú en terminal de la pasarela TLS (es lo que abre «Pasarela.exe»).

No repite la lógica: usa pasarela.py, el mismo módulo que se lanza con
    python3 pasarela.py config_pasarela.json
El menú solo sirve para elegir y retocar la configuración, comprobar el certificado y
arrancar o parar la pasarela sin escribir comandos.

La configuración (config*.json) se busca en la carpeta del ejecutable; las rutas relativas
de dentro (por ejemplo «certificados/pasarela.crt») se toman desde esa misma carpeta.
"""
import glob
import json
import os
import socket
import ssl
import subprocess
import sys

if getattr(sys, "frozen", False):                  # dentro de Pasarela.exe (PyInstaller)
    CARPETA = os.path.dirname(sys.executable)
else:
    CARPETA = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, CARPETA)
import pasarela as nucleo  # noqa: E402

os.system("")                                      # activa los colores ANSI en la consola de Windows
for _flujo in (sys.stdout, sys.stderr):          # ═ ✔ ° se ven en cualquier consola (o se sustituyen)
    try:
        _flujo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
VERDE, ROJO, AMARILLO, GRIS, NEGRITA, FIN = "\033[32m", "\033[31m", "\033[33m", "\033[90m", "\033[1m", "\033[0m"


# ─────────────────────────────────────────────────────────────────────
# Utilidades de consola
# ─────────────────────────────────────────────────────────────────────
def limpiar():
    os.system("cls" if os.name == "nt" else "clear")


def preguntar(texto, actual=None):
    """Pide un dato; con Intro se queda el valor actual."""
    sufijo = f" [{actual}]" if actual not in (None, "") else ""
    try:
        r = input(f"{texto}{sufijo}: ").strip().lstrip("\ufeff")
    except EOFError:
        r = ""
    return r if r else ("" if actual is None else str(actual))


def pausa():
    try:
        input(f"\n{GRIS}Pulsa Intro para volver al menú…{FIN}")
    except EOFError:
        pass


def elegir(titulo, opciones):
    """Lista numerada; devuelve el elemento elegido o None."""
    print(f"\n{titulo}")
    for i, o in enumerate(opciones, 1):
        print(f"  {i}) {o}")
    r = preguntar("Número (Intro = cancelar)")
    if r.isdigit() and 1 <= int(r) <= len(opciones):
        return opciones[int(r) - 1]
    return None


def ips_locales():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    if os.name == "posix":
        try:
            ips.update(subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split())
        except (OSError, subprocess.SubprocessError):
            pass
    return sorted(ip for ip in ips if ":" not in ip and not ip.startswith(("169.254.", "127.")))


def datos_certificado(ruta):
    try:
        d = ssl._ssl._test_decode_cert(ruta)        # decodificador interno de Python, solo lectura
    except (OSError, ssl.SSLError, AttributeError):
        return None
    return {
        "cn": ", ".join(v for rdn in d["subject"] for k, v in rdn if k == "commonName"),
        "emisor": ", ".join(v for rdn in d["issuer"] for k, v in rdn if k == "commonName"),
        "ips": [v for k, v in d.get("subjectAltName", ()) if k == "IP Address"],
        "caduca": d.get("notAfter", "?"),
    }


# ─────────────────────────────────────────────────────────────────────
# Menú
# ─────────────────────────────────────────────────────────────────────
class Menu:
    def __init__(self):
        self.ruta = None
        self.cfg = {}
        ficheros = self.configs()
        preferido = os.path.join(CARPETA, "config_pasarela.json")
        if preferido in ficheros:
            self.cargar(preferido)
        elif ficheros:
            self.cargar(ficheros[0])

    @staticmethod
    def configs():
        return sorted(glob.glob(os.path.join(CARPETA, "config*.json")))

    def cargar(self, ruta):
        try:
            with open(ruta, encoding="utf-8-sig") as f:
                self.cfg = json.load(f)
            self.ruta = ruta
        except (OSError, ValueError) as e:
            print(f"{ROJO}No se pudo leer {ruta}: {e}{FIN}")
            pausa()

    def ruta_abs(self, clave):
        valor = self.cfg.get(clave, "")
        return os.path.normpath(os.path.join(os.path.dirname(self.ruta or CARPETA), os.path.expanduser(valor)))

    def cabecera(self):
        limpiar()
        print(f"{NEGRITA}══════════ PASARELA TLS · UR3e ══════════{FIN}")
        if not self.ruta:
            print(f"{ROJO}No hay ningún config*.json en {CARPETA}{FIN}\n")
            return
        c = self.cfg
        print(f"Configuración : {os.path.basename(self.ruta)}")
        print(f"Escucha en    : {c.get('escucha_ip')}:{c.get('escucha_puerto')}   (los clientes se conectan aquí)")
        print(f"Robot destino : {c.get('destino_ip')}:{c.get('destino_puerto')}")
        print(f"Autorizados   : {', '.join(c.get('autorizados', []))}")
        cert = datos_certificado(self.ruta_abs("certificado"))
        if cert is None:
            print(f"Certificado   : {ROJO}no se puede leer {self.ruta_abs('certificado')}{FIN}")
        elif c.get("escucha_ip") in cert["ips"]:
            print(f"Certificado   : {VERDE}✔ la IP de escucha está en su SAN ({', '.join(cert['ips'])}){FIN}")
        else:
            print(f"Certificado   : {ROJO}✘ la IP {c.get('escucha_ip')} NO está en su SAN ({', '.join(cert['ips'])}): "
                  f"los clientes rechazarán la conexión{FIN}")
        for clave in ("clave", "ca"):
            if not os.path.isfile(self.ruta_abs(clave)):
                print(f"{ROJO}Falta el fichero {clave}: {self.ruta_abs(clave)}{FIN}")
        print()

    def bucle(self):
        acciones = {
            "1": ("Arrancar la pasarela", self.arrancar),
            "2": ("Cambiar la IP de escucha (IP de este PC)", self.cambiar_escucha),
            "3": ("Cambiar la IP / puerto del robot", self.cambiar_destino),
            "4": ("Cambiar los clientes autorizados", self.cambiar_autorizados),
            "5": ("Ver el certificado y los ficheros", self.ver_certificado),
            "6": ("Elegir otra configuración", self.elegir_config),
            "7": ("Guardar la configuración", self.guardar),
            "0": ("Salir", None),
        }
        while True:
            self.cabecera()
            for tecla, (texto, _) in acciones.items():
                print(f"  {tecla}) {texto}")
            r = preguntar("\nOpción")
            if r == "0":
                return
            if r in acciones and (self.ruta or r == "6"):
                try:
                    acciones[r][1]()
                except KeyboardInterrupt:
                    print("\n(cancelado)")
                    pausa()

    # ---------- acciones ----------
    def arrancar(self):
        try:
            cfg = nucleo.completar_configuracion(self.cfg, os.path.dirname(self.ruta))
            nucleo.configurar_registro(cfg["registro"])
            if aviso := nucleo.aviso_permisos_clave(cfg["clave"]):
                print(f"{AMARILLO}AVISO: {aviso}{FIN}")
            print(f"La contraseña no se verá al escribirla. Pulsa {NEGRITA}Ctrl+C{FIN} para detener la pasarela.\n")
            pasarela = nucleo.Pasarela(cfg)        # pide la contraseña (getpass) y descifra la clave
            print(f"{VERDE}Clave cargada. Registro también en {cfg['registro']}{FIN}\n")
            pasarela.servir()                      # hasta Ctrl+C; luego cierre ordenado
        except nucleo.ErrorConfiguracion as e:
            print(f"\n{ROJO}[Error] {e}{FIN}")
        except KeyboardInterrupt:
            print("\n(cancelado)")
        pausa()

    def cambiar_escucha(self):
        ips = ips_locales()
        ip = elegir("IP de este PC (la que tiene que estar en la SAN del certificado):", ips + ["Escribir otra…"])
        if ip == "Escribir otra…":
            ip = preguntar("IP de escucha", self.cfg.get("escucha_ip"))
        if ip:
            self.cfg["escucha_ip"] = ip
            self.cfg["escucha_puerto"] = int(preguntar("Puerto de escucha", self.cfg.get("escucha_puerto", 3000)))

    def cambiar_destino(self):
        print("\nURSim: la IP que muestra PolyScope (Configuración → Red). Robot real: la de su placa.")
        self.cfg["destino_ip"] = preguntar("IP del robot", self.cfg.get("destino_ip"))
        p = preguntar("Puerto (30001 = interfaz primaria)", self.cfg.get("destino_puerto", 30001))
        if p.isdigit():
            self.cfg["destino_puerto"] = int(p)

    def cambiar_autorizados(self):
        actual = ", ".join(self.cfg.get("autorizados", []))
        r = preguntar("CN de los clientes autorizados, separados por comas", actual)
        self.cfg["autorizados"] = [x.strip() for x in r.split(",") if x.strip()]

    def ver_certificado(self):
        print()
        for clave, nombre in (("certificado", "Certificado"), ("clave", "Clave privada"), ("ca", "CA")):
            ruta = self.ruta_abs(clave)
            estado = f"{VERDE}existe{FIN}" if os.path.isfile(ruta) else f"{ROJO}NO EXISTE{FIN}"
            print(f"{nombre:<14}: {ruta}  ({estado})")
        cert = datos_certificado(self.ruta_abs("certificado"))
        if cert:
            print(f"\nNombre (CN)   : {cert['cn']}")
            print(f"Firmado por   : {cert['emisor']}")
            print(f"IP en la SAN  : {', '.join(cert['ips'])}")
            print(f"Caduca        : {cert['caduca']}")
            print(f"\n{GRIS}Si cambias de red, la IP nueva tiene que estar en la SAN: renueva el certificado con "
                  f"fase1/renovar_pasarela.sh en el PC de la CA y copia el .crt nuevo.{FIN}")
        pausa()

    def elegir_config(self):
        ficheros = self.configs()
        nombre = elegir("Configuraciones en esta carpeta:", [os.path.basename(f) for f in ficheros])
        if nombre:
            self.cargar(os.path.join(CARPETA, nombre))

    def guardar(self):
        nombre = preguntar("Nombre del fichero", os.path.basename(self.ruta))
        if not nombre.endswith(".json"):
            nombre += ".json"
        ruta = os.path.join(CARPETA, nombre)
        try:
            with open(ruta, "w", encoding="utf-8", newline="\n") as f:
                json.dump(self.cfg, f, indent=2, ensure_ascii=False)
                f.write("\n")
            self.ruta = ruta
            print(f"{VERDE}Guardado en {ruta}{FIN}")
        except OSError as e:
            print(f"{ROJO}No se pudo guardar: {e}{FIN}")
        pausa()


if __name__ == "__main__":
    try:
        Menu().bucle()
    except KeyboardInterrupt:
        pass
    except Exception:                   # error inesperado: que la consola NO se cierre sin explicarlo
        import traceback
        traceback.print_exc()
        with open(os.path.join(CARPETA, "pasarela_error.txt"), "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        pausa()
