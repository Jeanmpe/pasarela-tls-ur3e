# Fase 1 · PKI y prueba de humo (entregable E1)

Fecha: 2026-12-11 · OpenSSL 3.5.5 (pasarela, WSL Ubuntu) / 3.5.9 (cliente, Windows)

## Montaje
| Papel | Equipo | IP |
|---|---|---|
| Pasarela | WSL2 Ubuntu en modo espejo | 192.168.1.9:3000 |
| Cliente | Windows (mismo PC) | 192.168.1.9 |
| Robot | URSim_1 (VirtualBox, puente) | 192.168.1.11:30001 |

## PKI creada (~/pki)
- CA: `CN=CA Robot Lab - estudiante 16` (autofirmada, CA:TRUE, keyCertSign/cRLSign, 730 días).
- `pasarela-ur3e`: serverAuth, SAN `IP:192.168.1.9`.
- `cliente-a`, `cliente-b`: clientAuth.
- Extras de prueba: `cliente-mal` (CN=cliente-a pero con uso serverAuth) y CA ajena `CA Otro estudiante`.
- Claves privadas RSA 2048 cifradas, permisos 600; `ca.key` en `ca-privado/` (700). Ninguna clave en el entregable.
- `openssl verify`: pasarela, cliente-a y cliente-b → OK.
- Detalle completo: `evidencias/registro_fase1.txt`, `evidencias/inventario.txt`, `evidencias/*.ext`.

## Prueba de humo (s_server en WSL ↔ s_client en Windows)
Servidor: `openssl s_server -accept 192.168.1.9:3000 -tls1_3 -cert pasarela/pasarela.crt -key pasarela/pasarela.key -CAfile publico/ca.crt -Verify 1 -verify_return_error`

| Prueba | Resultado observado | ¿Esperado? |
|---|---|---|
| cliente-a correcto | `Verify return code: 0 (ok)`, TLSv1.3, `TLS_AES_256_GCM_SHA384`, grupo `X25519MLKEM768`; mensajes en ambos sentidos | Sí |
| a · sin certificado | `tlsv13 alert certificate required` (alerta 116), tras dar el cliente el handshake por bueno | Sí |
| b · CA ajena en el cliente | `verify error:num=19: self-signed certificate in certificate chain` | Sí |
| c · `-verify_ip 192.168.1.50` | `verify error:num=64: IP address mismatch` | Sí |
| d · `-tls1_2` | `tlsv1 alert protocol version` (alerta 70) | Sí |

Observaciones:
- En TLS 1.3 el rechazo del certificado de cliente llega después del handshake, en la primera lectura (relevante para C9).
- En b y c es el cliente quien corta: la pasarela nunca llega a recibir certificado de cliente.

## Captura Wireshark
`evidencias/fase1_wireshark_prueba_humo.png` — interfaz «Adapter for loopback traffic capture», filtro `tcp.port == 3000`.
- Conexión buena (puerto 59491): Server Hello + Change Cipher Spec, después solo `Application Data` (certificados y datos cifrados, ilegibles).
- Conexiones a/b/c (55299, 63859, 60262): handshake y cierre con FIN al poco.
- Conexión d (60297): solo 7 bytes de respuesta (la alerta de versión) y cierre: no hay Server Hello.
