# Fase 3 · Pasarela contra servidor de eco (parte del E3)

Fecha: 2026-12-11 · Python 3.14 (WSL Ubuntu) · código en `fase3/` (hoy carpeta `pasarela/`)

## Montaje
`s_client` (Windows, cliente) ──TLS 1.3──▶ `pasarela.py` 192.168.1.9:3000 (WSL) ──TCP──▶ `eco.py` 127.0.0.1:9000 (WSL)

## Prueba con la PKI real
| Prueba | Cliente | Pasarela (registro) | Eco | ¿Esperado? |
|---|---|---|---|---|
| cliente-a | Cada línea vuelve idéntica («Hola robotito», «ECO»…) | `handshake correcto` → `CONECTADO al destino` → `CERRADO: cliente-a cerró la conexión (49 B / 49 B)` | conexión y desconexión | Sí (P7, P11, P12, P14) |
| cliente-b | Handshake bien y cierre inmediato | `RECHAZADO: CN cliente-b no autorizado` | **no recibe conexión** | Sí (P7: no se abre C2) |
| cliente-mal (CN=cliente-a con uso serverAuth) | `read:errno=113` (la pasarela corta) | `RECHAZADO en el handshake: unsuitable certificate purpose` | no recibe conexión | Sí (P6: se rechaza por el uso aunque el CN sea válido) |
| cliente-a de nuevo | «Esta si hace ECO» vuelve | `CONECTADO al destino` | nueva conexión | Sí |

Observaciones:
- 49 B en los dos sentidos: lo que entra es exactamente lo que sale (P12).
- cliente-b sí completa el handshake (su certificado es válido); se le rechaza después, por **autorización** (lista de CN), no por autenticación.
- cliente-mal se rechaza antes, en el **handshake**: OpenSSL comprueba el uso extendido clientAuth.
- El registro guarda hora, IP:puerto, CN, versión, suite y motivo (P9).

## Pruebas automáticas (PKI desechable, 10/10 OK)
Eco troceado · 4 clientes × 2 MB a la vez íntegros con un cliente mudo conectado (P10, P12) · cliente-b, sin certificado, cliente-mal y TLS 1.2 rechazados (P3–P7) · cliente mudo cortado por tiempo (P8) · destino caído y destino inalcanzable → cierre ordenado del cliente (P13–P15) · Ctrl+C con 2 sesiones → close_notify a ambas y fin (P16).

Problema encontrado y resuelto: con carga, las dos cintas usaban el socket TLS a la vez y la conexión se corrompía (`bad record mac`). Se añadió un turno (`Lock`) por sesión con socket TLS no bloqueante y espera con `select()` (ver `fase2_diseno.md`, apartado 3).

## Evidencias
- `evidencias/fase3_pasarela.log` — registro de la pasarela
- `evidencias/fase3_terminales.txt` — salida de las tres terminales
