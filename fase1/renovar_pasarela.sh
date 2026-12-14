#!/usr/bin/env bash
# =====================================================================
# Vuelve a firmar el certificado de la PASARELA con otras IP en la SAN.
# Se usa al cambiar de red (casa ↔ laboratorio). La CA, los clientes y la
# clave de la pasarela NO cambian: solo se emite un certificado nuevo
# para la misma clave (se reutiliza la solicitud pasarela.csr).
#
#   bash renovar_pasarela.sh 10.172.18.145 192.168.1.9
#
# Te pedirá la contraseña de la CA.
# =====================================================================
set -euo pipefail
[ $# -ge 1 ] || { echo "Uso: bash $0 IP1 [IP2 ...]"; exit 1; }
cd "$HOME/pki"

SAN=$(printf "IP:%s," "$@"); SAN=${SAN%,}
cp pasarela/pasarela.crt "pasarela/pasarela.crt.antes-$(date +%Y%m%d-%H%M%S)"
cat > pasarela.ext <<FIN
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = $SAN
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
FIN

echo "Nueva SAN: $SAN"
echo "Contraseña de la CA:"
openssl x509 -req -in pasarela/pasarela.csr \
    -CA publico/ca.crt -CAkey ca-privado/ca.key -CAserial ca-privado/ca.srl \
    -days 365 -sha256 -extfile pasarela.ext -out pasarela/pasarela.crt

openssl verify -CAfile publico/ca.crt pasarela/pasarela.crt
openssl x509 -in pasarela/pasarela.crt -noout -subject -serial -ext subjectAltName,extendedKeyUsage
echo "Listo. Reinicia la pasarela para que cargue el certificado nuevo."
