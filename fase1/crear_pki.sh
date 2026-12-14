#!/usr/bin/env bash
# =====================================================================
# Fase 1 · Crear la PKI de la práctica (CA + certificados) con OpenSSL
# =====================================================================
# Se ejecuta DENTRO de Ubuntu (WSL), no en Windows:
#   bash /mnt/d/MUAECI/redes_de_comunicacion_industriales/proyectos/pactica_seguridad/fase1/crear_pki.sh
#
# Crea todo en ~/pki (carpeta personal de Ubuntu). Las claves privadas
# NO se guardan en D:\ porque allí chmod 600 no tiene efecto.
#
# Las órdenes son las del enunciado (Fase 1, pasos 1 a 9) más los dos
# extras de la guía (cliente-mal con uso de servidor y una CA ajena).
# Todo lo que sale por pantalla queda también en ~/pki/registro_fase1.txt
# para el entregable E1.
# =====================================================================
set -euo pipefail

PKI="$HOME/pki"
OTRA="$HOME/pki-otra"

pausa()  { echo; read -rp "──── Pulsa Intro para seguir ────" _; }
titulo() { echo; echo "══════════════════════════════════════════════════════"; echo "  $1"; echo "══════════════════════════════════════════════════════"; }
nota()   { echo "  » $*"; }

if [ -e "$PKI/ca-privado/ca.key" ]; then
    echo "Ya existe una CA en $PKI/ca-privado/ca.key."
    echo "No la sobrescribo: si quieres empezar de cero, bórrala tú antes (rm -r ~/pki ~/pki-otra)."
    exit 1
fi

echo "Este guion crea tu PKI en $PKI."
read -rp "Tu número de estudiante (la N de «CA Robot Lab - estudiante N»): " N
read -rp "IP de la pasarela, la que irá en la SAN [192.168.1.9]: " IP
IP="${IP:-192.168.1.9}"
echo
echo "Contraseñas que te pedirá OpenSSL (al teclear NO se ve nada, es normal):"
echo "  · la de la CA: al crearla (2 veces) y cada vez que firme un certificado;"
echo "  · la de cada clave de equipo: al crearla (2 veces) y al usarla."
echo "Consejo: una contraseña para la CA y otra distinta para las claves de los equipos. Apúntalas."
pausa

mkdir -p "$PKI"
cd "$PKI"
exec > >(tee -a "$PKI/registro_fase1.txt") 2>&1
echo "Registro de la Fase 1 · $(date '+%Y-%m-%d %H:%M') · $(openssl version)"
echo "N = $N · IP de la pasarela = $IP"

# ---------------------------------------------------------------------
titulo "Paso 1 · Carpetas (una por equipo o uso)"
mkdir -p ca-privado publico pasarela cliente-a cliente-b cliente-mal
chmod 700 ca-privado
ls -ld ca-privado publico pasarela cliente-a cliente-b cliente-mal
nota "ca-privado tiene permisos drwx------: solo tú puedes entrar."

# ---------------------------------------------------------------------
titulo "Paso 2 · Crear la CA (clave + certificado autofirmado)"
nota "Te pedirá la CONTRASEÑA DE LA CA dos veces."
openssl req -x509 -newkey rsa:2048 -sha256 -days 730 \
    -keyout ca-privado/ca.key -out publico/ca.crt \
    -subj "/CN=CA Robot Lab - estudiante $N" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
echo
openssl x509 -in publico/ca.crt -noout -subject -issuer -dates -ext basicConstraints,keyUsage
nota "Fíjate: subject e issuer son iguales (autofirmado) y pone CA:TRUE."
pausa

# ---------------------------------------------------------------------
titulo "Paso 3 · Ficheros de extensiones (las condiciones que impone la CA)"
cat > pasarela.ext <<FIN
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = IP:$IP
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
FIN
cat > cliente.ext <<'FIN'
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = clientAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
FIN
echo "--- pasarela.ext"; cat pasarela.ext
echo "--- cliente.ext";  cat cliente.ext

# ---------------------------------------------------------------------
titulo "Paso 4 · Clave privada + solicitud (CSR) de cada equipo"
nota "Cada equipo te pedirá SU contraseña dos veces."
nota "cliente-mal se llama «cliente-a» a propósito: servirá para demostrar"
nota "que la pasarela lo rechaza por el USO (serverAuth), no por el nombre."
for par in pasarela:pasarela-ur3e cliente-a:cliente-a cliente-b:cliente-b cliente-mal:cliente-a; do
    dir="${par%%:*}"; cn="${par##*:}"
    echo; echo "→ $dir (CN=$cn)"
    openssl req -new -newkey rsa:2048 \
        -keyout "$dir/$dir.key" -out "$dir/$dir.csr" \
        -subj "/CN=$cn"
    openssl req -in "$dir/$dir.csr" -noout -verify -subject
done
pausa

# ---------------------------------------------------------------------
titulo "Paso 5 · La CA firma cada solicitud"
nota "Cada firma te pedirá la CONTRASEÑA DE LA CA."
echo; echo "→ pasarela"
openssl x509 -req -in pasarela/pasarela.csr \
    -CA publico/ca.crt -CAkey ca-privado/ca.key \
    -CAserial ca-privado/ca.srl -CAcreateserial \
    -days 365 -sha256 -extfile pasarela.ext \
    -out pasarela/pasarela.crt
for dir in cliente-a cliente-b; do
    echo; echo "→ $dir"
    openssl x509 -req -in "$dir/$dir.csr" \
        -CA publico/ca.crt -CAkey ca-privado/ca.key -CAserial ca-privado/ca.srl \
        -days 365 -sha256 -extfile cliente.ext -out "$dir/$dir.crt"
done
echo; echo "→ cliente-mal (firmado a propósito con pasarela.ext: uso de SERVIDOR)"
openssl x509 -req -in cliente-mal/cliente-mal.csr \
    -CA publico/ca.crt -CAkey ca-privado/ca.key -CAserial ca-privado/ca.srl \
    -days 365 -sha256 -extfile pasarela.ext -out cliente-mal/cliente-mal.crt
for dir in pasarela cliente-a cliente-b cliente-mal; do
    echo; echo "--- $dir.crt"
    openssl x509 -in "$dir/$dir.crt" -noout -subject -issuer -ext subjectAltName,extendedKeyUsage
done
nota "La pasarela debe decir «TLS Web Server Authentication» y su IP en la SAN;"
nota "cliente-a y cliente-b, «TLS Web Client Authentication» y sin SAN."
pausa

# ---------------------------------------------------------------------
titulo "Paso 6 · Proteger las claves"
chmod 600 ca-privado/ca.key pasarela/pasarela.key cliente-a/cliente-a.key cliente-b/cliente-b.key cliente-mal/cliente-mal.key
ls -l ca-privado pasarela cliente-a cliente-b cliente-mal
echo
echo "Primera línea de pasarela.key: $(head -1 pasarela/pasarela.key)"
nota "Las .key deben salir como -rw------- y empezar por BEGIN ENCRYPTED PRIVATE KEY."
nota "Ahora openssl pkey debe PEDIRTE la contraseña de la pasarela (prueba de que está cifrada):"
openssl pkey -in pasarela/pasarela.key -noout && echo "OK: la clave está cifrada y la contraseña es correcta."
pausa

# ---------------------------------------------------------------------
titulo "Paso 7 · Verificar la cadena y que cada clave es pareja de su certificado"
openssl verify -CAfile publico/ca.crt pasarela/pasarela.crt cliente-a/cliente-a.crt cliente-b/cliente-b.crt
echo
nota "Huella de la clave pública sacada del CERTIFICADO y de la CLAVE (deben coincidir)."
nota "La segunda te pide la contraseña de la pasarela."
H1=$(openssl x509 -in pasarela/pasarela.crt -noout -pubkey | openssl sha256)
H2=$(openssl pkey -in pasarela/pasarela.key -pubout | openssl sha256)
echo "certificado: $H1"
echo "clave:       $H2"
[ "$H1" = "$H2" ] && echo "OK: son pareja." || echo "¡NO coinciden!"

titulo "Extra · Una CA «de otro estudiante» (en $OTRA)"
nota "Te pedirá una contraseña para esta CA de pruebas (dos veces)."
mkdir -p "$OTRA"
openssl req -x509 -newkey rsa:2048 -sha256 -days 730 \
    -keyout "$OTRA/ca-otra.key" -out "$OTRA/ca-otra.crt" \
    -subj "/CN=CA Otro estudiante" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
chmod 600 "$OTRA/ca-otra.key"
cp "$OTRA/ca-otra.crt" publico/ca-otra.crt
echo
nota "Verificar tu pasarela con la CA ajena DEBE fallar (unable to get local issuer certificate):"
openssl verify -CAfile publico/ca-otra.crt pasarela/pasarela.crt || echo "→ Ha fallado, como se esperaba."
pausa

# ---------------------------------------------------------------------
titulo "Paso 9 · Inventario de certificados (para el E1)"
{
for c in publico/ca.crt pasarela/pasarela.crt cliente-a/cliente-a.crt cliente-b/cliente-b.crt; do
    echo "=== $c"
    openssl x509 -in "$c" -noout -subject -issuer -serial -dates -fingerprint -sha256
    openssl x509 -in "$c" -noout -ext keyUsage,extendedKeyUsage,subjectAltName 2>/dev/null || true
    echo
done
} | tee inventario.txt

# ---------------------------------------------------------------------
titulo "Copia para el cliente de Windows"
DEST_WIN="/mnt/c/Users/Jeanmpe/pki_cliente"
read -rp "¿Copio ca.crt, ca-otra.crt y los certificados y claves de cliente-a, cliente-b y cliente-mal a C:\\Users\\Jeanmpe\\pki_cliente? [s/N] " r
if [[ "${r,,}" == s* ]]; then
    mkdir -p "$DEST_WIN/publico" "$DEST_WIN/cliente-a" "$DEST_WIN/cliente-b" "$DEST_WIN/cliente-mal"
    cp publico/ca.crt publico/ca-otra.crt "$DEST_WIN/publico/"
    for dir in cliente-a cliente-b cliente-mal; do cp "$dir/$dir.crt" "$dir/$dir.key" "$DEST_WIN/$dir/"; done
    nota "Copiado. NUNCA se copian ca.key ni pasarela.key fuera de Ubuntu."
fi

titulo "Fase 1 (pasos 1-7 y 9) terminada"
echo "  · PKI en:            $PKI"
echo "  · Registro (E1):     $PKI/registro_fase1.txt"
echo "  · Inventario (E1):   $PKI/inventario.txt"
echo "  · Falta el paso 8 (prueba de humo con s_server / s_client): lo hacemos juntos."
