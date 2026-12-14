import socket
import struct
import math
import json
import os
import sys
import time
MOTIVO_SIN_VISOR = ""
try:
    from UR3e_rg2.dynamic_ur3e import UR3eRG2
except Exception as _e:      # [Práctica TLS] único cambio en esta copia: el cliente seguro funciona
    UR3eRG2 = None           # también en un PC donde PyBullet no carga (sin visor 3D), y dice por qué
    MOTIVO_SIN_VISOR = f"{type(_e).__name__}: {_e}"

# Fichero de configuración: está en la misma carpeta que este script
CARPETA_SCRIPT = os.path.dirname(os.path.abspath(__file__))
FICHERO_ROBOTS = os.path.join(CARPETA_SCRIPT, "robots.json")

#Configuración de conexión TCP
PUERTO_PRIMARIO = 30001              # Puerto TCP de la interfaz primaria (10 Hz)
TIEMPO_LIMITE_SOCKET = 3.0           # Segundos sin recibir nada antes de dar la conexión por perdida
ESPERA_RECONEXION = 2.0              # Segundos de pausa entre intentos de reconexión
LONGITUD_MAXIMA_SEGURA = 65536       # Límite de 64 kB para detectar pérdida de alineación

# Formatos binarios para el módulo struct (siempre en big-endian '>')
FORMATO_CABECERA = ">iB"             # int32 (longitud, 4 B) + uint8 (tipo, 1 B)
TAMANO_CABECERA = 5                  # Tamaño de cualquier cabecera de mensaje o subpaquete
FORMATO_BLOQUE_ARTICULACION = ">dddffffB"  # 3 doubles (24 B) + 4 floats (16 B) + 1 uint8 (1 B)
TAMANO_BLOQUE_ARTICULACION = struct.calcsize(FORMATO_BLOQUE_ARTICULACION)  # 41 bytes
NUMERO_ARTICULACIONES = 6            # Articulaciones del brazo UR3e (0 a 5)
TAMANO_SUBPAQUETE_ARTICULAR = TAMANO_CABECERA + (NUMERO_ARTICULACIONES * TAMANO_BLOQUE_ARTICULACION)  # 251 bytes

# Identificadores de tipos en el protocolo primario
TIPO_MENSAJE_ESTADO = 16             # Robot State Message
TIPO_MENSAJE_ROBOT = 20              # Robot Message (versión, errores, textos...)
SUBTIPO_VERSION = 3                  # Robot Message de tipo versión (llega al conectar)
TIPO_SUBPAQUETE_ARTICULAR = 1        # Joint Data (datos de las articulaciones)

FACTOR_RADIANES_A_GRADOS = 180.0 / math.pi

# Configuración del visualizador PyBullet
ID_ROBOT_INICIAL = 0                 # Identificador del primer UR3e creado por UR3eRG2()
# Si al comprobar el convenio de ángulos alguna articulación de PyBullet tiene
# un origen desplazado respecto a URSim, se corrige aquí (en radianes):
DESFASE_CONVENIO_ANGULOS = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

# Comprobaciones de los hitos (True = se imprimen en la consola)
MOSTRAR_BYTES_RECV = False           # Hito A1: bytes que devuelve cada recv()
MOSTRAR_MENSAJES = False             # Hito A2: longitud y tipo de cada mensaje completo
MOSTRAR_SUBPAQUETES = False          # Hito A3: tipo y tamaño de cada subpaquete
MOSTRAR_ANGULOS = True               # Hito A4: los 6 q_actual en grados


# FUNCIONES AUXILIARES (también las usan los demás scripts)
def cargar_robots(ruta_fichero=FICHERO_ROBOTS):
    #Lee el json y devuelve la lista de robots configurados
    with open(ruta_fichero, "r", encoding="utf-8") as fichero:
        datos = json.load(fichero)
    robots = datos.get("robots", [])
    if not robots:
        raise ValueError("el fichero no contiene ningún robot en la clave 'robots'")
    return robots

def angulos_en_grados(angulos_radianes):
    # Texto con los 6 ángulos en grados, para comparar con la pestaña Mover de PolyScope
    return " | ".join([f"J{i}: {angulo * FACTOR_RADIANES_A_GRADOS:7.2f}°" for i, angulo in enumerate(angulos_radianes)])

def angulos_para_simulador(angulos_radianes):
    # Aplica la corrección de convenio y devuelve una LISTA NUEVA: move_robot() falla con
    # tuplas y además modifica la lista que recibe (le añade 6 valores)
    return [angulos_radianes[i] + DESFASE_CONVENIO_ANGULOS[i] for i in range(NUMERO_ARTICULACIONES)]


# CLASE CLIENTE DE LA INTERFAZ PRIMARIA
class ClientePrimaria:
    """Conexión TCP con la interfaz primaria de un UR3e: socket + buffer + decodificación.

    tiempo_real.py hereda de esta clase y solo cambia lo que es distinto en su
    interfaz (puerto, cabecera de 4 bytes y la forma de sacar q_actual).
    """

    PUERTO = PUERTO_PRIMARIO
    TAMANO_CABECERA = TAMANO_CABECERA    # Bytes necesarios para leer longitud (y tipo)
    LONGITUD_MINIMA = TAMANO_CABECERA    # Un mensaje más corto indica desalineación
    TAMANO_LECTURA = 4096                # Bytes máximos a leer en cada llamada a recv()

    def __init__(self, ip, puerto=None):
        self.ip = ip
        self.puerto = puerto if puerto else self.PUERTO
        self.socket_cliente = None
        self.buffer_recepcion = bytearray()
        self.bytes_ultimo_recv = 0         # Para el hito A1
        self.aviso_tamano_dado = False     # Para no repetir el mismo aviso 10 veces por segundo

    def conectar(self):
        # Abre la conexión TCP y empieza con el buffer vacío
        self.socket_cliente = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket_cliente.settimeout(TIEMPO_LIMITE_SOCKET)
        self.socket_cliente.connect((self.ip, self.puerto))
        self.buffer_recepcion = bytearray()

    def cerrar(self):
        if self.socket_cliente is not None:
            self.socket_cliente.close()
            self.socket_cliente = None

    def recibir_mensajes(self):
        # Hace UN recv(), añade los bytes al buffer y devuelve la lista de mensajes COMPLETOS
        # (puede ser una lista vacía, con uno o con varios mensajes)
        datos_recibidos = self.socket_cliente.recv(self.TAMANO_LECTURA)

        # Si recv() devuelve 0 bytes, el controlador cerró la conexión (ej. reinicio de URSim)
        if not datos_recibidos:
            raise ConnectionError("el robot cerró la conexión TCP")

        self.bytes_ultimo_recv = len(datos_recibidos)
        self.buffer_recepcion.extend(datos_recibidos)

        mensajes = []
        while len(self.buffer_recepcion) >= self.TAMANO_CABECERA:
            # Leemos la longitud (primeros 4 bytes) SIN quitarla del buffer
            longitud_mensaje = struct.unpack_from(">i", self.buffer_recepcion, 0)[0]

            # Si la longitud es incoherente, el buffer perdió la alineación
            if longitud_mensaje < self.LONGITUD_MINIMA or longitud_mensaje > LONGITUD_MAXIMA_SEGURA:
                raise ValueError(f"pérdida de alineación en el buffer (longitud leída: {longitud_mensaje} B)")

            # Si aún faltan bytes por llegar para completar el mensaje, esperamos al siguiente recv()
            if len(self.buffer_recepcion) < longitud_mensaje:
                break

            # Extraemos el mensaje completo y lo eliminamos del buffer
            mensajes.append(bytes(self.buffer_recepcion[:longitud_mensaje]))
            del self.buffer_recepcion[:longitud_mensaje]

        return mensajes

    @staticmethod
    def leer_cabecera(mensaje, posicion=0):
        # Devuelve (longitud, tipo) del mensaje o subpaquete que empieza en 'posicion'
        return struct.unpack_from(FORMATO_CABECERA, mensaje, posicion)

    def recorrer_subpaquetes(self, mensaje):
        # Devuelve una lista (posicion, tamano, tipo) con los subpaquetes de un mensaje de estado
        subpaquetes = []
        posicion_actual = TAMANO_CABECERA  # Saltamos los 5 primeros bytes de cabecera del mensaje

        while posicion_actual + TAMANO_CABECERA <= len(mensaje):
            tamano_subpaquete, tipo_subpaquete = self.leer_cabecera(mensaje, posicion_actual)

            # Validación: el subpaquete no puede medir menos que su cabecera ni salirse del mensaje
            if tamano_subpaquete < TAMANO_CABECERA or posicion_actual + tamano_subpaquete > len(mensaje):
                print("  [Error] Subpaquete con longitud inválida. Se deja de leer el mensaje.")
                break

            subpaquetes.append((posicion_actual, tamano_subpaquete, tipo_subpaquete))
            posicion_actual += tamano_subpaquete    # Saltamos al siguiente subpaquete

        return subpaquetes

    def extraer_angulos(self, mensaje):
        # Devuelve los 6 q_actual (rad) de un mensaje de estado, o None si no los trae
        longitud_mensaje, tipo_mensaje = self.leer_cabecera(mensaje)
        if tipo_mensaje != TIPO_MENSAJE_ESTADO:
            return None

        for posicion, tamano, tipo in self.recorrer_subpaquetes(mensaje):
            if tipo == TIPO_SUBPAQUETE_ARTICULAR:
                return self.decodificar_articulaciones(mensaje, posicion, tamano)
        return None

    def decodificar_articulaciones(self, mensaje, posicion_subpaquete, tamano_subpaquete):
        # Verificamos que el tamaño del subpaquete sea exactamente 251 bytes (5 + 6 * 41)
        if tamano_subpaquete != TAMANO_SUBPAQUETE_ARTICULAR:
            if not self.aviso_tamano_dado:
                print(f"  [Aviso] El subpaquete tipo 1 mide {tamano_subpaquete} B "
                      f"(se esperaban {TAMANO_SUBPAQUETE_ARTICULAR} B). ¿Otra versión del robot?")
                self.aviso_tamano_dado = True
            return None

        angulos_radianes = []
        for indice_articulacion in range(NUMERO_ARTICULACIONES):
            # Byte exacto donde empieza el bloque de 41 bytes de la articulación j
            inicio_articulacion = posicion_subpaquete + TAMANO_CABECERA + (TAMANO_BLOQUE_ARTICULACION * indice_articulacion)
            datos_articulacion = struct.unpack_from(FORMATO_BLOQUE_ARTICULACION, mensaje, inicio_articulacion)
            angulos_radianes.append(datos_articulacion[0])   # El primer double es q_actual

        return angulos_radianes

    @staticmethod
    def leer_version(mensaje):
        # Mensaje de tipo 20 y subtipo 3: versión del software (llega una sola vez, al conectar)
        # Formato: timestamp(8) source(1) subtipo(1) tamaño_nombre(1) nombre mayor(1) menor(1) bugfix(4) build(4)
        if len(mensaje) < 16 or mensaje[14] != SUBTIPO_VERSION:
            return None
        tamano_nombre = mensaje[15]
        if len(mensaje) < 26 + tamano_nombre:
            return None
        mayor, menor, bugfix, build = struct.unpack_from(">BBii", mensaje, 16 + tamano_nombre)
        return f"{mayor}.{menor}.{bugfix}.{build}"


def imprimir_subpaquetes(cliente, mensaje):
    # Hito A3: tipo y tamaño de cada subpaquete; la suma debe ser la longitud del mensaje menos 5
    longitud_mensaje, _ = cliente.leer_cabecera(mensaje)
    subpaquetes = cliente.recorrer_subpaquetes(mensaje)
    suma = sum(tamano for _, tamano, _ in subpaquetes)
    texto = " ".join(f"[tipo {tipo}: {tamano} B]" for _, tamano, tipo in subpaquetes)
    comprobacion = "OK" if suma == longitud_mensaje - TAMANO_CABECERA else "NO CUADRA"
    print(f"[A3] {texto} -> suma {suma} B, L-5 = {longitud_mensaje - TAMANO_CABECERA} B: {comprobacion}")


def ejecutar_primaria():
    # El fichero de configuración se puede pasar como argumento: python primaria.py otro.json
    ruta_config = sys.argv[1] if len(sys.argv) > 1 else FICHERO_ROBOTS
    try:
        ip_robot = cargar_robots(ruta_config)[0]["ip"]  # Usamos el primer robot del fichero
    except (OSError, ValueError, KeyError) as error:
        print(f"[Error] No se pudo leer '{ruta_config}': {error}")
        return

    # Inicializamos el visualizador PyBullet (crea un primer robot con ID 0)
    print("Iniciando el visualizador PyBullet (UR3eRG2)...")
    visualizador = UR3eRG2()
    print("Ventana de PyBullet lista.\n")

    cliente = ClientePrimaria(ip_robot)

    try:
        # Bucle externo de reconexión: si URSim se reinicia o se cae la red, el programa no se cuelga
        while True:
            try:
                print(f"Intentando conectar con {cliente.ip}, puerto:{cliente.puerto}...")
                cliente.conectar()
                print("¡Conectado a la interfaz primaria! Recibiendo estado a 10 Hz...\n")

                # Bucle de lectura continua del flujo TCP
                while True:
                    mensajes = cliente.recibir_mensajes()
                    if MOSTRAR_BYTES_RECV:
                        print(f"[A1] recv() devolvió {cliente.bytes_ultimo_recv} bytes -> {len(mensajes)} mensaje(s) completo(s)")

                    for mensaje in mensajes:
                        longitud_mensaje, tipo_mensaje = cliente.leer_cabecera(mensaje)
                        if MOSTRAR_MENSAJES:
                            print(f"[A2] Mensaje completo: longitud {longitud_mensaje} B, tipo {tipo_mensaje}")

                        if tipo_mensaje == TIPO_MENSAJE_ROBOT:
                            version = cliente.leer_version(mensaje)
                            if version:
                                print(f"[Sistema] Mensaje de versión recibido (tipo 20): software {version}")

                        elif tipo_mensaje == TIPO_MENSAJE_ESTADO:
                            if MOSTRAR_SUBPAQUETES:
                                imprimir_subpaquetes(cliente, mensaje)
                            angulos_actuales = cliente.extraer_angulos(mensaje)
                            if angulos_actuales is not None:
                                if MOSTRAR_ANGULOS:
                                    print(f"q_actual (grados) -> [ {angulos_en_grados(angulos_actuales)} ]")
                                # Hito A5: movemos el robot 0 de PyBullet con los ángulos recibidos
                                visualizador.move_robot(ID_ROBOT_INICIAL, angulos_para_simulador(angulos_actuales))

            except (OSError, ValueError, struct.error) as error:
                # OSError incluye: conexión rechazada, timeout y conexión cerrada por el robot
                print(f"[Red] Sin comunicación con el robot ({error}). Reintentando en {ESPERA_RECONEXION} s...")
            finally:
                cliente.cerrar()  # Cerramos siempre el socket actual antes de reintentar

            time.sleep(ESPERA_RECONEXION)

    except KeyboardInterrupt:
        print("\nEjecución finalizada correctamente por el usuario (Ctrl+C).")


if __name__ == "__main__":
    ejecutar_primaria()
