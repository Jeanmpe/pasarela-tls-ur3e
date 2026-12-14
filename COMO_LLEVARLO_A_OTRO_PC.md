# Pasarela y cliente: ejecutables y portabilidad

## Arrancar
| Qué | Windows (sin Python instalado) | Linux |
|---|---|---|
| Pasarela | doble clic en `ejecutables/Pasarela/Pasarela.exe` | `pasarela/pasarela.sh`: solo necesita `python3`, que trae cualquier Linux |
| Cliente | doble clic en `ejecutables/Cliente/Cliente.exe` (PyBullet incluido) | `cliente/cliente.sh` (el visor 3D necesita instalar el `.whl` de `empaquetado/`) |
| Modo comandos (sigue igual) | `py pasarela.py config_pasarela.json` · `py cliente_seguro.py --visor` | `python3 …` |

Las dos opciones abren un **menú en la consola** que se maneja con números.

- **Los `.exe`** llevan dentro un Python y todo lo necesario. Funcionan en Windows 10/11 de 64 bits.
- **Para volver a generarlos**, tras cambiar el código:
  `powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1`

## Qué copiar a otro PC
Se copia la carpeta entera: `ejecutables/Pasarela` o `ejecutables/Cliente`.

| Fichero | ¿Ya está? | Notas |
|---|---|---|
| `Pasarela.exe` / `Cliente.exe` | sí | |
| `config_*.json` | sí | rutas relativas `certificados/...` |
| `certificados/*.crt`, `ca.crt`, `ca-otra.crt` | sí | públicos |
| `certificados/pasarela.key`, `certificados/cliente-X/cliente-X.key` | **no** | secretos y cifrados; los copias tú y **no van en la entrega** |

`ca.key` no se copia nunca: se queda en `~/pki/ca-privado` del PC donde se creó la CA.

## Cuando cambian las IP (otro PC, otra red, robot real)
1. **Pasarela en una IP nueva:** su certificado tiene que llevar esa IP en la SAN. La cabecera del menú lo marca con ✔ o ✘.
   - Si sale ✘, ejecuta `fase1/renovar_pasarela.sh IP1 IP2 …` en el PC de la CA.
   - Después copia el `pasarela.crt` nuevo a `certificados/`. La clave no cambia.
2. **Menú de la pasarela:**
   - opción 2: la IP de ese PC;
   - opción 3: la del URSim o la del robot real (UR3e del laboratorio: 10.172.21.203–206), puerto 30001;
   - opción 7: guardar.
3. **Menú del cliente:** opción 7, la IP del PC de la pasarela, puerto 3000.
4. **Cortafuegos:** la primera vez Windows pregunta si `Pasarela.exe` puede aceptar conexiones. Permítelo en redes privadas.
5. **URSim en otra máquina:** adaptador en modo puente («bridge»). Su IP está en PolyScope → Configuración → Red.
6. **Robot real:** el PC de la pasarela va en la red del robot. El cliente solo necesita llegar a la pasarela.
7. **Visor 3D en un PC nuevo:** opción `v` del cliente. Necesita gráficos con OpenGL; en máquinas virtuales o escritorio remoto puede fallar, y el resto funciona igual.
