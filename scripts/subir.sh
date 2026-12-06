#!/usr/bin/env bash
# Sube archivos a un release del repositorio privado, creándolo si no existe.
# Uso: scripts/subir.sh <tag> <archivo>...   (requiere DATA_REPO y GH_TOKEN)
set -euo pipefail
tag="$1"; shift

# Varios jobs pueden intentar crear el mismo release a la vez: reintentar.
for i in 1 2 3 4 5; do
  if gh release view "$tag" -R "$DATA_REPO" >/dev/null 2>&1; then break; fi
  gh release create "$tag" -R "$DATA_REPO" --title "$tag" \
     --notes "Archivos generados automáticamente por el recolector." >/dev/null 2>&1 || true
  sleep $((i * 3))
done
gh release view "$tag" -R "$DATA_REPO" >/dev/null

for f in "$@"; do
  for i in 1 2 3; do
    if gh release upload "$tag" "$f" -R "$DATA_REPO" --clobber >/dev/null; then
      echo "subido: $(basename "$f")"; break
    fi
    [ "$i" = 3 ] && { echo "no se pudo subir $(basename "$f")"; exit 1; }
    sleep $((i * 10))
  done
done
