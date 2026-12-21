import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
for dossier in ("src/serving", "src/transform", "src/analytics", "src/generator"):
    sys.path.insert(0, str(RACINE / dossier))
