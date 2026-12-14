# Fase 2 · Diseño de la pasarela TLS (entregable E2)

## 1. Conexiones

```mermaid
flowchart LR
    C["Cliente<br/>cliente-a<br/>(Windows / VM Linux)"]
    P["PASARELA<br/>WSL Ubuntu<br/>pasarela-ur3e"]
    R["Robot UR3e<br/>URSim 192.168.1.11"]
    C -- "C1 · TLS 1.3 + mTLS<br/>→ 192.168.1.9:3000<br/>(cifrado)" --> P
    P -- "C2 · TCP en claro<br/>→ destino:30001<br/>(sin cambios en el robot)" --> R
```

```
 Cliente (cliente-a)                 PASARELA                         Robot / eco
 ───────────────────   C1: TLS 1.3   ─────────────────────   C2: TCP   ───────────────
 IP dinámica  ───────────────────▶  192.168.1.9:3000      ─────────▶  192.168.1.11:30001
                 cifrado, mTLS       servidor TLS + cliente TCP          (o 127.0.0.1:9000 en pruebas)
```

| Tramo | Origen → destino | Protocolo | Quién lo abre |
|---|---|---|---|
| C1 | cliente → 192.168.1.9:3000 | TLS 1.3 con certificado en los dos lados | el cliente |
| C2 | pasarela → destino configurable | TCP en claro | la pasarela, **solo** si el cliente está autorizado |

En casa: pasarela 192.168.1.9, robot 192.168.1.11. En el laboratorio solo cambian las IP del fichero de configuración (y la SAN del certificado).

## 2. Hilos

```mermaid
flowchart TB
    subgraph PASARELA
      M["Hilo principal · «portero»<br/>bind 192.168.1.9:3000 · accept()<br/>comprueba cada 1 s si hay que parar"]
      S["Hilo de sesión · «encargado» (uno por cliente)<br/>1 handshake (máx. 10 s)<br/>2 CN en autorizados?<br/>3 conecta con el destino<br/>4 lanza las dos cintas y espera"]
      A["Cinta cliente → robot<br/>tls.recv → robot.sendall"]
      B["Cinta robot → cliente<br/>robot.recv → tls.sendall"]
      X["cerrar_sesion()<br/>una sola vez (Lock)"]
    end
    M -- "por cada accept" --> S
    S --> A
    S --> B
    A -- "0 bytes / error" --> X
    B -- "0 bytes / error" --> X
```

| Hilo | Cuántos | Qué hace | Cuándo termina |
|---|---|---|---|
| Principal («portero») | 1 | Crea el contexto TLS (una vez), pide la contraseña con `getpass`, escucha y acepta. Por cada conexión crea un hilo de sesión. No hace el handshake él, para que un cliente lento no lo bloquee (P10). | Al pulsar Ctrl+C: deja de aceptar, cierra todas las sesiones y espera a los hilos (P16). |
| Sesión («encargado») | 1 por cliente | Handshake con tiempo máximo de 10 s (P8). Lee CN, versión y suite y los registra (P9). Comprueba la lista (P7). Conecta con el destino (P11/P13). Quita el tiempo máximo (`settimeout(None)`), lanza las dos cintas y espera a que acaben. | Cuando acaban las dos cintas, o antes si falla el handshake, el CN o el destino. |
| Cinta cliente → robot | 1 por cliente autorizado | Bucle `recv(4096)` del TLS → `sendall` al robot, sin mirar el contenido (P12). | `recv` devuelve 0 bytes o salta una excepción → `cerrar_sesion()` (P14/P15). |
| Cinta robot → cliente | 1 por cliente autorizado | Bucle `recv(4096)` del robot → `sendall` al TLS. | Igual que la anterior. |

Con 4 clientes: 1 + 4 × 3 = 13 hilos. Cada cliente tiene sus propios hilos, así que uno lento solo se frena a sí mismo (P10).

**Decisión — por qué dos cintas y no una:** `recv` se queda parado esperando. Una sola cinta no podría esperar al cliente y al robot a la vez. Además, el robot envía estado sin que se lo pidan (unas 10 veces por segundo en el puerto 30001).

**Decisión — por qué el handshake va en el hilo de sesión y no en el principal:** si un cliente se conecta y no habla, solo bloquea su propio hilo 10 s, no la puerta de entrada.

## 3. Cierre y turnos

**Un solo cierre.** Las dos cintas pueden detectar el final a la vez. Cada sesión tiene un `threading.Event` llamado `fin` y un `Lock`: la primera cinta que termina apunta el motivo y activa `fin`. **Solo el hilo de sesión cierra**, y lo hace en este orden:
1. `shutdown` y `close` del socket del destino, lo que despierta a la cinta destino→cliente si está parada en `recv`;
2. espera a que las dos cintas terminen (la del cliente revisa `fin` cada 0,5 s);
3. envía `close_notify` al cliente (`unwrap`), que es el cierre TLS ordenado, y cierra.

**Turnos sobre la conexión TLS (decisión tomada al probar).** Una conexión TLS no admite que dos hilos la usen a la vez: con 4 clientes enviando 2 MB, las dos cintas leían y escribían a la vez en el mismo socket TLS y la conexión se corrompía (`bad record mac`). Solución:
- un `Lock` llamado `turno_tls` por sesión: solo una operación TLS a la vez;
- el socket TLS en modo no bloqueante: nadie se queda esperando con el turno cogido, y la espera se hace fuera del turno, con `select()`.

Es como una ventanilla con una sola llave: el que tiene la llave atiende un momento y la devuelve. Nunca se queda dormido con ella.

Las sesiones abiertas se guardan en un conjunto protegido con otro `Lock`, para que Ctrl+C pueda recorrerlas y cerrarlas todas.

## 4. Qué se cierra en cada caso

| # | Situación | Quién lo detecta | Qué hace la pasarela | Registro | Req. |
|---|---|---|---|---|---|
| 1 | El cliente se va | Cinta cliente→robot: `recv` = 0 bytes (o close_notify) | Cierra C2 (robot); la otra cinta despierta y termina | `cliente-a cerró la conexión` | P14, P15 |
| 2 | El robot se cae o cierra | Cinta robot→cliente: 0 bytes, excepción o **2 s sin datos** (el robot emite a 10 Hz; si la VM se cuelga no llega a cerrar TCP) | `close_notify` al cliente y cierra C1 | `el destino cerró / error: …` | P14, P15 |
| 3 | Cliente no autorizado (cliente-b) | Hilo de sesión, tras el handshake | `close_notify` y cierre de C1. **C2 nunca se abre** | `CN cliente-b no autorizado` | P7 |
| 4 | Handshake fallido: sin certificado, CA ajena, uso serverAuth (cliente-mal) o TLS 1.2 | Hilo de sesión: `ssl.SSLError` en el handshake | Cierra el socket TCP (no hay sesión TLS que cerrar) | Motivo de la excepción (p. ej. `unsupported certificate purpose`) | P3–P6 |
| 5 | Cliente conecta y no habla | Hilo de sesión: `socket.timeout` a los 10 s | Cierra el socket | `tiempo de handshake agotado` | P8 |
| 6 | El destino no responde | Hilo de sesión: error en `connect` (tiempo máximo de 5 s) | `close_notify` al cliente y cierre | `destino 192.168.1.11:30001 inalcanzable` | P13 |
| 7 | Ctrl+C en la pasarela | Hilo principal | Cierra el socket de escucha, `cerrar_sesion()` en todas las sesiones, `join` de los hilos | `pasarela detenida (N sesiones cerradas)` | P16 |

## 5. Registro (P9)

Se registra con el módulo `logging`, que se puede usar desde varios hilos a la vez, en un fichero y por pantalla. Una línea por evento:

```
2026-12-11 12:00:01 | 192.168.1.9:59491 | cliente-a | TLSv1.3 | TLS_AES_256_GCM_SHA384 | CONECTADO destino 192.168.1.11:30001
2026-12-11 12:03:10 | 192.168.1.9:59491 | cliente-a | - | - | CERRADO: el cliente cerró la conexión (enviados 210 B, recibidos 1.4 MB)
2026-12-11 12:04:00 | 192.168.1.9:60011 | cliente-b | TLSv1.3 | TLS_AES_256_GCM_SHA384 | RECHAZADO: CN no autorizado
```

## 6. Configuración (fichero JSON, sin contraseña)

```json
{
  "escucha_ip": "192.168.1.9",
  "escucha_puerto": 3000,
  "destino_ip": "127.0.0.1",
  "destino_puerto": 9000,
  "certificado": "/home/jeanmpeubu/pki/pasarela/pasarela.crt",
  "clave": "/home/jeanmpeubu/pki/pasarela/pasarela.key",
  "ca": "/home/jeanmpeubu/pki/publico/ca.crt",
  "autorizados": ["cliente-a"],
  "tiempo_handshake_s": 10,
  "tiempo_conexion_destino_s": 5,
  "max_clientes": 8,
  "tiempo_sin_datos_destino_s": 2,
  "registro": "pasarela.log"
}
```

- En la Fase 3 el destino es el servidor de eco (`127.0.0.1:9000`). En la Fase 5 se cambian solo `destino_ip` = `192.168.1.11` y `destino_puerto` = `30001` (P11).
- `escucha_ip` es una IP concreta, nunca `0.0.0.0` (P1).
- La contraseña de `pasarela.key` se pide al arrancar con `getpass` (P2).
- `cliente-b` no está en `autorizados` (P7).

## 7. Contexto TLS del servidor (P2–P6)

| Ajuste | Valor | Por qué |
|---|---|---|
| `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)` | — | Contexto de servidor creado a mano. **No** se usa `create_default_context`, porque cargaría las CA del sistema. |
| `minimum_version` | `TLSVersion.TLSv1_3` | P3 |
| `verify_mode` | `CERT_REQUIRED` | P4: sin certificado no hay conexión |
| `load_verify_locations(ca)` | solo la CA del laboratorio | P5 |
| `load_cert_chain(crt, key, password)` | contraseña de `getpass` | P2 |
| EKU clientAuth | lo comprueba OpenSSL | P6: se demuestra con `cliente-mal` |
