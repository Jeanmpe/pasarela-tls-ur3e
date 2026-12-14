# Fase 4 · Cliente seguro (parte del E3)

Código en `fase4/` (hoy carpeta `cliente/`):
- `primaria.py`: copia **sin cambios** del cliente de la práctica del visualizador. El original no se toca.
- `cliente_seguro.py`: hereda `ClientePrimaria` y solo sustituye el transporte (`conectar`, `recibir_mensajes` para explicar errores, `cerrar` con close_notify).
- `cliente_config.json`: IP y puerto de la pasarela y del robot, y rutas de la CA, el certificado y la clave. No lleva contraseña.

Se ejecuta con el venv del visualizador:

```
python cliente_seguro.py [config] [--directo] [--visor] [--medir N] [--cert NOMBRE] [--ca RUTA] [--ip IP]
```

## Requisitos
| Req. | Cómo se cumple |
|---|---|
| C1 | JSON con IP, puerto y rutas; contraseña con `getpass` |
| C2 | `load_cert_chain` con el certificado y la clave de cliente-a |
| C3 | `SSLContext(PROTOCOL_TLS_CLIENT)`: cadena contra `ca.crt` (sin CA del sistema), `server_hostname` = IP → comprueba la SAN, y OpenSSL comprueba el uso serverAuth |
| C4 | `minimum_version = TLSv1_3` |
| C5 | Al conectar muestra versión, suite, sujeto, emisor, SAN, caducidad y tiempos de TCP y del handshake |
| C6 | La decodificación (`recibir_mensajes`, `extraer_angulos`, `leer_version`) es la de `primaria.py`, heredada |
| C7 | `--directo` (o `"modo": "directo"`): TCP en claro al robot |
| C8 | Mensajes distintos para: pasarela inalcanzable · conexión rechazada · certificado de la pasarela no válido (con motivo: CA, SAN, caducado, uso) · certificado del cliente rechazado · cierre tras el handshake (no autorizado o robot no disponible) · versión TLS · conexión perdida |
| C9 | El rechazo del certificado del cliente se detecta en la **primera lectura**; el cliente avisa de que espera esa primera respuesta |
| C10 | `--medir N`: envía N programas URScript mínimos (`textmsg`, sin movimiento) y mide el tiempo hasta el mensaje del robot (tipo 20) que contiene el nombre del programa. Se compara directo frente a pasarela |

## Pruebas automáticas (PKI desechable + robot falso que imita la interfaz primaria)
| Prueba | Mensaje del cliente | ¿OK? |
|---|---|---|
| cliente-a vía pasarela | Versión, suite, sujeto, SAN y caducidad; versión del robot y ángulos | Sí |
| `--medir 3` vía pasarela / directo | 3/3 respuestas (en local: unos 4 ms frente a 1 ms) | Sí |
| cliente-b | «La pasarela cerró la conexión tras el handshake… no estás en la lista de autorizados…» | Sí |
| cliente-mal | «Certificado del cliente rechazado por la pasarela (probable)…» (lo detecta en la primera lectura) | Sí |
| `--ca publico/ca-otra.crt` | «Certificado de la pasarela no válido: no está firmado por TU CA (self-signed certificate in certificate chain)» | Sí |
| IP sin equipo (192.168.1.250) | «No se llega a la pasarela (inalcanzable)… timed out» | Sí |
| Puerto sin servidor | «Conexión rechazada por la pasarela» | Sí |
| El robot se cae con el cliente conectado | «La pasarela cerró la conexión…»; la pasarela registra «el destino cerró la conexión» | Sí |

Pendiente: repetir con la PKI real y URSim (Fase 5). Hay que confirmar allí que URSim responde a la medida de `--medir`.
