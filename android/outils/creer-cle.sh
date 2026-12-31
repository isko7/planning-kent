#!/bin/bash
# Crée la clé qui signe l'appli Android (à faire une seule fois, sur Mac, sans rien installer).
# La clé et son mot de passe restent sur cet ordinateur : gardez le dossier « KENT Planning - cle Android » en lieu sûr.
# Sans cette clé, impossible de publier une mise à jour : il faudrait désinstaller l'appli sur chaque téléphone.
set -euo pipefail
umask 077
dossier="$HOME/Documents/KENT Planning - cle Android"
fichier="$dossier/cle.p12"
note="$dossier/mot-de-passe.txt"

# « creer-cle.sh nouvelle » : met l'ancienne clé de côté et en crée une autre. Seulement tant qu'aucune appli n'est installée.
if [ "${1:-}" = nouvelle ] && [ -d "$dossier" ]; then
  mv "$dossier" "$dossier (ancienne, $(date +%Y-%m-%d-%H%M%S))"
fi

if [ -f "$fichier" ]; then
  echo "La clé existe déjà, elle est réutilisée."
else
  mkdir -p "$dossier"
  essai="$(mktemp -d)"
  trap 'rm -rf "$essai"' EXIT
  openssl rand -hex 24 > "$note"
  openssl req -x509 -newkey rsa:4096 -sha256 -nodes -days 18250 -subj "/CN=KENT Planning" -keyout "$essai/cle.pem" -out "$essai/cert.pem" 2>/dev/null
  openssl pkcs12 -export -name kent -inkey "$essai/cle.pem" -in "$essai/cert.pem" \
    -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -passout "file:$note" -out "$essai/cle.p12"
  mv "$essai/cle.p12" "$fichier"
fi

empreinte="$(openssl pkcs12 -in "$fichier" -passin "file:$note" -nokeys 2>/dev/null | openssl x509 -noout -fingerprint -sha256 | cut -d= -f2)"
[ -n "$empreinte" ] || { echo "Clé illisible : $fichier"; exit 1; }

page="https://github.com/isko7/planning-kent/settings/secrets/actions/new"
echo
echo "La page GitHub s'ouvre : $page"
open "$page" || true
echo
base64 < "$fichier" | tr -d '\n' | pbcopy
echo "1/3. SECRET, à coller seulement sur la page GitHub."
echo "     Name : ANDROID_KEYSTORE"
echo "     Secret : Cmd+V, puis « Add secret »."
read -r -p "     Quand c'est enregistré, revenez ici et appuyez sur Entrée. " _ < /dev/tty
echo
tr -d '\n' < "$note" | pbcopy
echo "2/3. SECRET, à coller seulement sur la page GitHub (« New repository secret »)."
echo "     Name : ANDROID_KEYSTORE_PASSWORD"
echo "     Secret : Cmd+V, puis « Add secret »."
read -r -p "     Quand c'est enregistré, revenez ici et appuyez sur Entrée. " _ < /dev/tty
echo
printf %s "$empreinte" | pbcopy
echo "3/3. PAS SECRET : l'empreinte est copiée. Sur Vercel, variable ANDROID_CERT_SHA256 (ou collez-la dans la discussion)."
echo "     $empreinte"
echo
echo "Gardez une copie de ce dossier (clé USB par exemple) : $dossier"
