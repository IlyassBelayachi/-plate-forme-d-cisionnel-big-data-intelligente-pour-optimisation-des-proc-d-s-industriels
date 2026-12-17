#!/bin/sh
# Télécharge le modèle de base puis crée « agent-procede » avec le contexte métier.
set -eu
BASE=$(awk '/^FROM /{print $2}' /config/Modelfile.base)
echo "Téléchargement de $BASE (plusieurs minutes la première fois)..."
ollama pull "$BASE"
{
  cat /config/Modelfile.base
  printf 'SYSTEM """Tu es l’agent d’aide à la décision du Projet 37. Réponds en français.\n'
  cat /config/contexte_procede.md
  printf '"""\n'
} > /tmp/Modelfile
ollama create agent-procede -f /tmp/Modelfile
ollama list
echo "Modèle agent-procede prêt."
