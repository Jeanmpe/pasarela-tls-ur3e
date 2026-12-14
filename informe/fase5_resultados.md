# Fase 5 · Pasarela con el robot (URSim) · pruebas de aceptación

Fecha: 2026-12-11. Robot: URSim e-Series 5.25.2 en una VM VirtualBox en modo puente, en 192.168.1.11:30001.
Único cambio respecto a la Fase 3: `destino_ip` y `destino_puerto` en `fase3/config_pasarela.json` (hoy `pasarela/config_pasarela.json`). No se tocó el código.

| # | Prueba | Resultado | ¿OK? |
|---|---|---|---|
| 1 | Mismas operaciones, directo y vía pasarela | Mismos ángulos y misma versión (5.25.2.0) en los dos modos; la sesión vía pasarela empieza en la postura exacta en que acabó la directa. Con `--visor`, el UR3e de PyBullet sigue a PolyScope | Sí |
| 2 | cliente-b | Handshake correcto y cierre inmediato; registro `RECHAZADO: CN cliente-b no autorizado`; el cliente explica el cierre tras el handshake | Sí |
| 3 | Sin certificado | Rechazo en el handshake: `PEER_DID_NOT_RETURN_A_CERTIFICATE` en la pasarela; alerta `CERTIFICATE_REQUIRED` en la primera lectura del cliente (C9) | Sí |
| 4 | Certificado con serverAuth (cliente-mal) | `unsuitable certificate purpose` en la pasarela; alerta `UNSUPPORTED_CERTIFICATE` en el cliente | Sí |
| 5 | Robot desconectado con un cliente conectado | Hicieron falta 3 intentos. **1.º (casa):** al cerrar PolyScope el robot dejó de enviar sin cerrar TCP y la pasarela no lo detectaba; se añadió `tiempo_sin_datos_destino_s`. **2.º (laboratorio):** el cliente (3 s) se rendía antes que la pasarela (5 s); se ajustó a pasarela 2 s y cliente 6 s. **3.º (laboratorio, cable de la VM desconectado):** la pasarela registra `CERRADO: el destino no envía datos desde hace 2 s (¿robot caído?)` y el cliente informa «La pasarela cerró la conexión». Extras: al conectar con el robot sin red → `destino inalcanzable (timed out)`, y el cliente lo explica; Ctrl+C en la pasarela con una sesión abierta → `pasarela detenida (1 sesiones cerradas)` (P16) | Sí |
| 6 | 4 clientes y uno bloqueado | El cliente bloqueado (handshake hecho, no lee nunca) y una conexión TCP muda (cortada a los 10 s, `tiempo de handshake agotado`) no afectan: los 3 clientes normales reciben 18 mensajes/s constantes durante 20 s | Sí |
| 7 | CA de otro estudiante | El cliente falla en la validación: «no está firmado por TU CA (self-signed certificate in certificate chain)»; la pasarela registra `TLSV1_ALERT_UNKNOWN_CA` | Sí |
| 8 | Diferencia de tiempo (20 peticiones URScript) | Directo: mediana **22,3 ms** (media 40,7). Pasarela: mediana **30,2 ms** (media 40,9). Coste de la pasarela + TLS ≈ **8 ms** por petición. Abrir la conexión: +7,5 ms de handshake TLS | Sí |

## Observaciones
- **Interpretación de la prueba 8.** La media está dominada por picos de unos 100–130 ms que aparecen en los dos modos. Vienen del propio URSim al lanzar cada programa, no de la red. Por eso la mediana es la medida representativa. Los ~8 ms extra se reparten entre el salto adicional (Windows → WSL → robot) y el cifrado y descifrado.
- **Primer intento de la prueba 6.** Coincidió con el robot no disponible: la pasarela registró `No route to host` a los 3 s. Los clientes, que esperaban solo 3 s, se rindieron con «Sin datos» antes de recibir el cierre explicado. Se alargó la espera de la primera respuesta del cliente a 8 s, más que los 5 s que la pasarela tarda como mucho en conectar con el robot. Así el cliente ve el mensaje correcto: «La pasarela cerró la conexión tras el handshake… o no ha podido conectar con el robot».
- **Por qué 18 mensajes/s y no 10.** El contador suma todos los mensajes completos de la interfaz primaria, no solo los de estado (tipo 16): esta versión de URSim envía además otros tipos de mensaje. Lo importante es que la cifra es la misma en los tres clientes y no baja mientras el cliente bloqueado sigue conectado.

## Evidencias
- `evidencias/fase5_cliente.txt`: salida del cliente en cada prueba.
- `evidencias/fase5_pasarela.log`: registro completo de la pasarela.
