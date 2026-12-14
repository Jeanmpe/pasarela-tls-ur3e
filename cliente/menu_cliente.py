#!/usr/bin/env python3
"""
Menú en terminal del cliente seguro (es lo que abre «Cliente.exe»).

No repite la lógica: usa cliente_seguro.py (y este, primaria.py), lo mismo que
    python cliente_seguro.py [--directo] [--visor] [--medir N] ...
El menú permite conectar por la pasarela o directo, abrir el visor 3D de PyBullet, medir
tiempos y lanzar las pruebas de aceptación sin escribir comandos.

La contraseña de la clave se pide UNA vez por certificado mientras el programa esté abierto:
la clave descifrada se queda en memoria (dentro del contexto TLS) hasta que sales.
"""
import glob
import json
import os
import sys
import time

if getattr(sys, "frozen", False):                  # dentro de Cliente.exe (PyInstaller)
    CARPETA = os.path.dirname(sys.executable)
else:
    CARPETA = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, CARPETA)
import cliente_seguro as nucleo  # noqa: E402
from primaria import (TIPO_MENSAJE_ESTADO, TIPO_MENSAJE_ROBOT, ID_ROBOT_INICIAL,  # noqa: E402
                      angulos_para_simulador, UR3eRG2, MOTIVO_SIN_VISOR)

os.system("")                                      # activa los colores ANSI en la consola de Windows
for _flujo in (sys.stdout, sys.stderr):          # ═ ✔ ° se ven en cualquier consola (o se sustituyen)
    try:
        _flujo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
VERDE, ROJO, AMARILLO, GRIS, NEGRITA, FIN = "\033[32m", "\033[31m", "\033[33m", "\033[90m", "\033[1m", "\033[0m"
GRADOS = 57.29577951308232


def limpiar():
    os.system("cls" if os.name == "nt" else "clear")


def preguntar(texto, actual=None):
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
    print(f"\n{titulo}")
    for i, o in enumerate(opciones, 1):
        print(f"  {i}) {o}")
    r = preguntar("Número (Intro = cancelar)")
    if r.isdigit() and 1 <= int(r) <= len(opciones):
        return opciones[int(r) - 1]
    return None


def cn_certificado(ruta):
    import ssl
    try:
        d = ssl._ssl._test_decode_cert(ruta)
    except (OSError, ssl.SSLError, AttributeError):
        return None
    cn = ", ".join(v for rdn in d["subject"] for k, v in rdn if k == "commonName")
    return f"{cn} (caduca {d.get('notAfter', '?')})"


class Menu:
    def __init__(self):
        self.ruta = None
        self.cfg = {}
        self.contextos = {}        # (crt, key, ca, sin_cert) -> contexto TLS con la clave ya descifrada
        self.visor = None
        ficheros = self.configs()
        preferido = os.path.join(CARPETA, "cliente_config.json")
        if preferido in ficheros:
            self.cargar(preferido)
        elif ficheros:
            self.cargar(ficheros[0])

    @staticmethod
    def configs():
        return sorted(glob.glob(os.path.join(CARPETA, "cliente_config*.json")))

    def cargar(self, ruta):
        try:
            with open(ruta, encoding="utf-8-sig") as f:
                self.cfg = json.load(f)
            self.ruta = ruta
        except (OSError, ValueError) as e:
            print(f"{ROJO}No se pudo leer {ruta}: {e}{FIN}")
            pausa()

    def cfg_abs(self):
        return nucleo.completar_rutas(self.cfg, os.path.dirname(self.ruta or CARPETA))

    # ---------- pantalla principal ----------
    def cabecera(self):
        limpiar()
        print(f"{NEGRITA}══════════ CLIENTE SEGURO · UR3e ══════════{FIN}")
        if not self.ruta:
            print(f"{ROJO}No hay ningún cliente_config*.json en {CARPETA}{FIN}\n")
            return
        c = self.cfg_abs()
        print(f"Configuración  : {os.path.basename(self.ruta)}")
        print(f"Pasarela       : {c.get('pasarela_ip')}:{c.get('pasarela_puerto')}")
        print(f"Robot (directo): {c.get('robot_ip')}:{c.get('robot_puerto')}")
        cert = cn_certificado(c.get("certificado", ""))
        print(f"Mi certificado : {cert or ROJO + 'no se puede leer ' + c.get('certificado', '') + FIN}")
        if not os.path.isfile(c.get("ca", "")):
            print(f"{ROJO}Falta la CA: {c.get('ca')}{FIN}")
        claves_cargadas = sum(1 for k in self.contextos if not k[3])
        print(f"Clave en memoria: {'sí (no se volverá a pedir la contraseña)' if claves_cargadas else 'no'}")
        if UR3eRG2:
            modo = "compatible (OpenGL 2)" if self.cfg.get("visor_compatible") else "normal"
            print(f"Visor 3D       : disponible · modo gráfico {modo} (2 = con el robot, v = probarlo)\n")
        else:
            print(f"Visor 3D       : {ROJO}no disponible: PyBullet no se pudo cargar ({MOTIVO_SIN_VISOR}){FIN}\n")

    def bucle(self):
        acciones = {
            "1": ("Conectar por la pasarela (TLS) y ver los ángulos", lambda: self.sesion("pasarela")),
            "2": ("Conectar por la pasarela con el visor 3D", lambda: self.sesion("pasarela", visor=True)),
            "3": ("Medir tiempos por la pasarela", lambda: self.sesion("pasarela", medir=True)),
            "4": ("Conectar DIRECTO al robot (sin TLS, para comparar)", lambda: self.sesion("directo")),
            "5": ("Medir tiempos en directo", lambda: self.sesion("directo", medir=True)),
            "6": ("Pruebas de aceptación (certificados de prueba)", self.pruebas),
            "7": ("Cambiar la IP de la pasarela / del robot", self.cambiar_ips),
            "8": ("Elegir mi certificado", self.elegir_certificado),
            "9": ("Elegir otra configuración / guardar", self.configuracion),
            "v": ("Probar el visor 3D sin robot (comprobar que este PC lo muestra)", self.probar_visor),
            "g": ("Modo gráfico del visor: normal / compatible (si no se abre o se ve mal)", self.cambiar_modo_grafico),
            "0": ("Salir", None),
        }
        while True:
            self.cabecera()
            for tecla, (texto, _) in acciones.items():
                print(f"  {tecla}) {texto}")
            r = preguntar("\nOpción")
            if r == "0":
                return
            r = r.lower()
            if r in acciones and (self.ruta or r in ("9", "v", "g")):
                try:
                    acciones[r][1]()
                except KeyboardInterrupt:
                    print("\n(cancelado)")
                    pausa()

    # ---------- conexión ----------
    def contexto(self, cfg):
        llave = (cfg["certificado"], cfg["clave"], cfg["ca"], bool(cfg.get("sin_certificado")))
        if llave not in self.contextos:
            if not llave[3]:
                print("La contraseña no se verá al escribirla; solo se pide esta vez mientras el programa siga abierto.")
            self.contextos[llave] = nucleo.crear_contexto_cliente(cfg)      # getpass dentro
            if not llave[3]:
                print(f"{VERDE}Clave descifrada y guardada en memoria.{FIN}")
        return self.contextos[llave]

    def sesion(self, modo, visor=False, medir=False, cambios=None):
        cfg = self.cfg_abs()
        cfg.update(cambios or {})
        cliente = None
        n = 0
        if medir:
            r = preguntar("¿Cuántas peticiones?", 20)
            n = int(r) if r.isdigit() and int(r) > 0 else 20
        if visor and UR3eRG2 is None:
            print(f"{AMARILLO}El visor 3D no está disponible ({MOTIVO_SIN_VISOR}): se conecta sin él.{FIN}")
            visor = False
        try:
            if modo == "directo":
                cliente = nucleo.ClienteSeguro(cfg["robot_ip"], cfg["robot_puerto"])
            else:
                cliente = nucleo.ClienteSeguro(cfg["pasarela_ip"], cfg["pasarela_puerto"], self.contexto(cfg))
            print(f"\nConectando con {cliente.ip}:{cliente.puerto}…")
            cliente.conectar()
            nucleo.mostrar_sesion(cliente)
            if medir:
                nucleo.medir(cliente, n)
            else:
                if visor and self.visor is None:
                    visor = self.abrir_visor()
                self.mostrar_angulos(cliente, visor)
        except nucleo.ErrorExplicado as e:
            print(f"\n{ROJO}[{e.titulo}]{FIN} {e.explicacion}")
        except (ValueError, OSError) as e:
            print(f"\n{ROJO}[Conexión]{FIN} {e}")
        except KeyboardInterrupt:
            print(f"\n{GRIS}Desconectando{' (cierre TLS ordenado)' if modo == 'pasarela' else ''}…{FIN}")
        finally:
            if cliente:
                cliente.cerrar()
        pausa()

    def mostrar_angulos(self, cliente, visor):
        print(f"\nRecibiendo datos del robot. Pulsa {NEGRITA}Ctrl+C{FIN} para desconectar.\n")
        ultimo = 0.0
        primera = True
        while True:
            for mensaje in cliente.recibir_mensajes():
                if primera:
                    primera = False
                    print(f"{VERDE}● Conectado: llegan datos{FIN}")
                tipo = cliente.leer_cabecera(mensaje)[1]
                if tipo == TIPO_MENSAJE_ROBOT and (v := cliente.leer_version(mensaje)):
                    print(f"[Robot] software {v}")
                elif tipo == TIPO_MENSAJE_ESTADO:
                    angulos = cliente.extraer_angulos(mensaje)
                    if angulos is None:
                        continue
                    if visor and self.visor:
                        try:
                            self.visor.move_robot(ID_ROBOT_INICIAL, angulos_para_simulador(angulos))
                        except Exception:              # la ventana de PyBullet se ha cerrado
                            print(f"\n{AMARILLO}Visor 3D cerrado; sigo mostrando los ángulos.{FIN}")
                            self.visor, visor = None, False
                    if time.monotonic() - ultimo >= 0.2:
                        texto = "  ".join(f"J{i} {a * GRADOS:8.2f}°" for i, a in enumerate(angulos))
                        print(f"\r{texto}", end="", flush=True)
                        ultimo = time.monotonic()

    def abrir_visor(self):
        """Abre la ventana de PyBullet. Si falla, explica el motivo y devuelve False (se sigue sin visor)."""
        print("Abriendo el visor 3D (ventana de PyBullet)… Las líneas «Vendor / Renderer / Version» que "
              "escribe PyBullet dicen qué tarjeta gráfica y qué OpenGL ha encontrado.")
        if self.cfg.get("visor_compatible"):
            import functools
            import UR3e_rg2.BulletGym as gym          # PyBullet con OpenGL 2: tarjetas antiguas o genéricas
            gym.p.connect = functools.partial(gym.p.connect, options="--opengl2")
            print("Modo gráfico compatible (OpenGL 2).")
        try:
            self.visor = UR3eRG2()
            return True
        except Exception as e:
            self.visor = None
            print(f"\n{ROJO}No se pudo abrir el visor 3D: {type(e).__name__}: {e}{FIN}")
            print(f"{GRIS}Causa más habitual: la tarjeta gráfica de este PC no da OpenGL 3 (controlador genérico "
                  "«Microsoft Basic Display», máquina virtual o escritorio remoto). Instala el controlador del "
                  "fabricante de la tarjeta gráfica, o prueba la opción g (modo compatible) y vuelve a abrir "
                  f"el programa. La conexión sigue sin visor.{FIN}")
            return False

    def cambiar_modo_grafico(self):
        self.cfg["visor_compatible"] = not self.cfg.get("visor_compatible", False)
        modo = "COMPATIBLE (OpenGL 2)" if self.cfg["visor_compatible"] else "NORMAL"
        print(f"\nModo gráfico del visor: {modo}. Guárdalo con la opción 9 para que se quede.")
        if self.visor is not None:
            print(f"{AMARILLO}El visor ya está abierto: cierra el programa y vuelve a abrirlo para aplicarlo.{FIN}")
        pausa()

    def probar_visor(self):
        if UR3eRG2 is None:
            print(f"{ROJO}El visor 3D no está disponible: PyBullet no se pudo cargar.{FIN}\n  Motivo: {MOTIVO_SIN_VISOR}")
            pausa()
            return
        import math
        if self.visor is None and not self.abrir_visor():
            pausa()
            return
        try:
            print("Moviendo el UR3e durante 6 s…")
            t0 = time.monotonic()
            while time.monotonic() - t0 < 6:
                t = time.monotonic() - t0
                angulos = [0.6 * math.sin(t + i) for i in range(6)]
                self.visor.move_robot(ID_ROBOT_INICIAL, angulos_para_simulador(angulos))
                time.sleep(0.05)
            print(f"{VERDE}✔ El visor 3D funciona en este PC.{FIN}")
        except Exception as e:                       # sin OpenGL, ventana cerrada…
            self.visor = None
            print(f"{ROJO}El visor no se pudo abrir o mover: {e}{FIN}")
            print(f"{GRIS}Suele deberse a un PC sin aceleración gráfica (máquina virtual, escritorio remoto).{FIN}")
        pausa()

    # ---------- pruebas de aceptación ----------
    def pruebas(self):
        base = self.cfg_abs().get("carpeta_pki", "")
        ca = os.path.join(base, "publico", "ca.crt")
        par = lambda n: {"certificado": os.path.join(base, n, f"{n}.crt"), "clave": os.path.join(base, n, f"{n}.key")}
        casos = {
            "cliente-b: certificado válido pero NO autorizado": {**par("cliente-b"), "ca": ca},
            "cliente-mal: certificado con uso de servidor (serverAuth)": {**par("cliente-mal"), "ca": ca},
            "Sin certificado de cliente": {**par("cliente-a"), "ca": ca, "sin_certificado": True},
            "CA de otro estudiante (no confío en la pasarela)": {**par("cliente-a"),
                                                                "ca": os.path.join(base, "publico", "ca-otra.crt")},
        }
        print(f"\n{GRIS}Carpeta de certificados de prueba: {base}{FIN}")
        eleccion = elegir("¿Qué prueba? (todas deben ser RECHAZADAS)", list(casos))
        if eleccion:
            self.sesion("pasarela", cambios=casos[eleccion])

    # ---------- configuración ----------
    def cambiar_ips(self):
        print(f"\n{GRIS}Pasarela: la IP del PC donde corre la pasarela. Robot: solo para el modo directo.{FIN}")
        self.cfg["pasarela_ip"] = preguntar("IP de la pasarela", self.cfg.get("pasarela_ip"))
        p = preguntar("Puerto de la pasarela", self.cfg.get("pasarela_puerto", 3000))
        self.cfg["pasarela_puerto"] = int(p) if p.isdigit() else self.cfg.get("pasarela_puerto", 3000)
        self.cfg["robot_ip"] = preguntar("IP del robot", self.cfg.get("robot_ip"))

    def elegir_certificado(self):
        base = self.cfg_abs().get("carpeta_pki", "")
        nombres = sorted(n for n in os.listdir(base) if os.path.isfile(os.path.join(base, n, f"{n}.crt"))) \
            if os.path.isdir(base) else []
        if not nombres:
            print(f"{ROJO}No hay certificados en {base}{FIN}")
            pausa()
            return
        n = elegir("Certificados disponibles:", nombres)
        if n:
            rel = self.cfg.get("carpeta_pki", "")
            self.cfg["certificado"] = os.path.join(rel, n, f"{n}.crt")
            self.cfg["clave"] = os.path.join(rel, n, f"{n}.key")

    def configuracion(self):
        accion = elegir("Configuración:", ["Elegir otro fichero", "Guardar los cambios"])
        if accion == "Elegir otro fichero":
            nombre = elegir("Ficheros:", [os.path.basename(f) for f in self.configs()])
            if nombre:
                self.cargar(os.path.join(CARPETA, nombre))
        elif accion == "Guardar los cambios":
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
        with open(os.path.join(CARPETA, "cliente_error.txt"), "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        pausa()
    finally:
        os._exit(0)                     # cierra también la ventana de PyBullet si estaba abierta
