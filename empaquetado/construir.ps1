# Genera Pasarela.exe y Cliente.exe (Windows 10/11 de 64 bits, no necesitan Python instalado).
# Uso, desde esta carpeta:   powershell -ExecutionPolicy Bypass -File construir.ps1
# La primera vez crea el entorno .venv con PyInstaller y el visor UR3e (PyBullet).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$raiz = Split-Path $PSScriptRoot -Parent
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    py -3.13 -m venv .venv
    & $py -m pip install --upgrade pip
    & $py -m pip install pyinstaller .\ur3e_rg2-0.1.0-py3-none-any.whl
}
# Borra los temporales de una compilación anterior; reintenta porque el antivirus a veces
# bloquea unos segundos los ficheros recién creados (por eso no se usa --clean de PyInstaller).
function Limpiar-Temporales($nombre) {
    for ($i = 1; $i -le 10; $i++) {
        try { Remove-Item -Recurse -Force "build\$nombre" -ErrorAction Stop; return } catch {
            if (-not (Test-Path "build\$nombre")) { return }
            Start-Sleep -Seconds 2
        }
    }
    throw "No se pudo borrar build\$nombre (¿está abierto el .exe o lo bloquea el antivirus?)"
}
$comun = @("--noconfirm", "--onefile", "--console", "--workpath", "build", "--specpath", "build",
           "--distpath", "$raiz\ejecutables", "--exclude-module", "tkinter", "--exclude-module", "matplotlib")

# Pasarela: solo biblioteca estándar
Limpiar-Temporales "Pasarela"
& $py -m PyInstaller @comun --name Pasarela --paths "$raiz\pasarela" `
    --distpath "$raiz\ejecutables\Pasarela" "$raiz\pasarela\menu_pasarela.py"

# Cliente: incluye PyBullet y el modelo 3D del UR3e (URDF y mallas)
Limpiar-Temporales "Cliente"
& $py -m PyInstaller @comun --name Cliente --paths "$raiz\cliente" `
    --distpath "$raiz\ejecutables\Cliente" --collect-data UR3e_rg2 --hidden-import UR3e_rg2.dynamic_ur3e `
    "$raiz\cliente\menu_cliente.py"
