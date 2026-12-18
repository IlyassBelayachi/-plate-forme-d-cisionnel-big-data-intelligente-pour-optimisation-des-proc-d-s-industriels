#!/bin/sh
# Télécharge le modèle de base puis crée « agent-procede » avec le contexte métier.
set -eu
BASE=$(tr -d '\r' < /config/Modelfile.base | awk '/^FROM /{print $2}')
echo "Téléchargement de $BASE (plusieurs minutes la première fois)..."
ollama pull "$BASE"
{
  tr -d '\r' < /config/Modelfile.base
  printf 'SYSTEM """Tu es l’agent d’aide à la décision du Projet 37. Réponds en français.\n'
  tr -d '\r' < /config/contexte_procede.md
  printf '"""\n'
} > /tmp/Modelfile
ollama create agent-procede -f /tmp/Modelfile
ollama list
echo "Modèle agent-procede prêt."
