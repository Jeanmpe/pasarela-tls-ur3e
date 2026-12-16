# Pasarela TLS para el robot UR3e

Práctica de seguridad · **Redes de Comunicación Industriales** (MUAECI)
Autor: **Jean Michael Pelayo García** · diciembre de 2026

El robot UR3e (o su simulador URSim) solo habla TCP en claro por su interfaz primaria (puerto 30001).
Este proyecto pone delante una **pasarela** que exige **TLS 1.3 con autenticación mutua** (mTLS):
solo pasa quien presenta un certificado firmado por la CA del laboratorio **y** está en la lista de
autorizados. El robot no se modifica.

```
 Cliente (cliente-a)          PASARELA                        Robot UR3e / URSim
 ───────────────────  TLS 1.3 ───────────────────  TCP     ────────────────────
 Cliente.exe        ─────────▶ Pasarela.exe       ───────▶  10.172.18.152:30001
 visor 3D PyBullet    cifrado  10.172.18.200:3000  en claro (sin cambios)
```

📄 **Informe de entrega (E1, E2, E3, pruebas):** [`informe/Informe_pasarela_TLS_UR3e.pdf`](informe/Informe_pasarela_TLS_UR3e.pdf)
💾 **Ejecutables para Windows (sin instalar Python):** pestaña [Releases](../../releases/latest)

## Estructura

| Carpeta | Contenido |
|---|---|
| [`fase1/`](fase1) | Creación de la PKI con OpenSSL (`crear_pki.sh`) y renovación del certificado de la pasarela cuando cambia su IP (`renovar_pasarela.sh`) |
| [`pasarela/`](pasarela) | Pasarela: `pasarela.py` (núcleo TLS, hilos y reenvío), `menu_pasarela.py` (menú de consola), configuración y servidor de eco de pruebas |
| [`cliente/`](cliente) | Cliente: `cliente_seguro.py` (TLS y diagnóstico de errores), `primaria.py` (decodificación de la interfaz primaria), `menu_cliente.py`, prueba de concurrencia |
| [`ejecutables/`](ejecutables) | Configuración, instrucciones (`LEEME.txt`) y certificados **públicos** de las carpetas que se llevan a cada PC |
| [`empaquetado/`](empaquetado) | `construir.ps1`: genera `Pasarela.exe` y `Cliente.exe` con PyInstaller |
| [`informe/`](informe) | Informe en PDF, notas de cada fase, certificados del E1 y evidencias (registros, salidas, capturas de Wireshark; la de la demostración es `evidencias/captura_demo_tls.pcapng`) |

## Ejecución

### Opción 1 · Ejecutables de Windows (recomendada)
1. Descargar `Pasarela-windows.zip` y/o `Cliente-windows.zip` desde [Releases](../../releases/latest) y descomprimir.
2. Copiar las claves privadas en la carpeta `certificados/` (no se distribuyen, ver *Seguridad*).
3. Doble clic en `Pasarela.exe` o `Cliente.exe`: se abre un menú numerado en la consola.
   - **Pasarela:** la cabecera indica con ✔/✘ si la IP de escucha está en la SAN del certificado. Opción `1` para arrancar (pide la contraseña de la clave).
   - **Cliente:** opción `1` (ángulos del robot) o `2` (con visor 3D). Opción `6` lanza las pruebas de aceptación (cliente-b, cliente-mal, sin certificado, CA ajena).

### Opción 2 · Python (Linux, WSL o Windows)
Requiere Python ≥ 3.10. La pasarela solo usa la biblioteca estándar.

```bash
# Pasarela (menú o línea de órdenes)
cd pasarela
python3 menu_pasarela.py                 # o: ./pasarela.sh
python3 pasarela.py config_pasarela.json

# Cliente (el visor 3D necesita: pip install pybullet empaquetado/ur3e_rg2-0.1.0-py3-none-any.whl)
cd cliente
python3 menu_cliente.py                  # o: ./cliente.sh
python3 cliente_seguro.py cliente_config.json [--visor] [--medir N] [--directo] [--cert cliente-b]
```

### Crear la PKI (una vez, en Linux/WSL)
```bash
bash fase1/crear_pki.sh                              # CA, pasarela, cliente-a, cliente-b, cliente-mal y CA ajena en ~/pki
bash fase1/renovar_pasarela.sh 10.172.18.200 192.168.1.9   # si cambia la IP de la pasarela
```

## Configuración

Cada programa lee un JSON (ejemplo de la pasarela, [`ejecutables/Pasarela/config_pasarela.json`](ejecutables/Pasarela/config_pasarela.json)):

```json
{
  "escucha_ip": "10.172.18.200",   "escucha_puerto": 3000,
  "destino_ip": "10.172.18.152",   "destino_puerto": 30001,
  "certificado": "certificados/pasarela.crt",
  "clave": "certificados/pasarela.key",
  "ca": "certificados/ca.crt",
  "autorizados": ["cliente-a"],
  "tiempo_handshake_s": 10, "tiempo_conexion_destino_s": 5,
  "max_clientes": 8, "tiempo_sin_datos_destino_s": 2,
  "registro": "pasarela.log"
}
```

Las rutas relativas se resuelven desde la carpeta del JSON. Los JSON de `pasarela/` y `cliente/`
apuntan a la PKI del equipo de desarrollo (`~/pki` en WSL); para otro equipo basta cambiar esas rutas.

## Seguridad

- **No hay claves privadas, `.p12` ni contraseñas en el repositorio** (ver [`.gitignore`](.gitignore)). Solo certificados públicos.
- La contraseña de cada clave se pide al arrancar con `getpass`, se usa para descifrar la clave en memoria (`load_cert_chain`) y se descarta.
- `ca.key` no sale nunca del equipo donde se creó la CA (`~/pki/ca-privado`, permisos 700/600).
- Los contextos TLS se construyen a mano (`SSLContext`): solo TLS 1.3, solo la CA del laboratorio, `CERT_REQUIRED` en la pasarela y comprobación de la IP (SAN) en el cliente.

## Regenerar los ejecutables
```powershell
powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1
```
