"""Recherche documentaire (RAG lexical BM25) dans les rapports produits par la plateforme."""

import argparse
from collections.abc import Iterator
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from typing import Any
import unicodedata


RACINE = Path(__file__).resolve().parents[2]

# Documents produits par le pipeline (Silver, Gold, MLflow, détecteur) et contexte métier.
CORPUS = [
    "docker/ollama/contexte_procede.md",
    "docs/ml/rapport_modele.md",
    "docs/ml/calibration_derive_s1m4.json",
    "docs/ml/reevaluation_s1m4.json",
    "docs/ml/importance_variables.json",
    "docs/quality/rapport_silver_dernier.md",
    "docs/GOUVERNANCE.md",
    "docs/LIMITES.md",
]
MOTS_VIDES = set(
    "a au aux avec ce ces cette dans de des du en est et il la le les leur mais ne ou par pas pour qu que qui "
    "quel quelle quels quelles se son sa ses sur un une y l d s c n j m t est-ce comment combien quoi".split()
)
K1, B = 1.5, 0.75


def jetons(texte: str) -> list[str]:
    texte = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    return [mot for mot in re.findall(r"[a-z0-9]+(?:[.,][0-9]+)?", texte.replace("_", " ")) if mot not in MOTS_VIDES]


def aplatir(valeur: Any, prefixe: str = "") -> Iterator[str]:
    if isinstance(valeur, dict):
        for cle, sous_valeur in valeur.items():
            yield from aplatir(sous_valeur, f"{prefixe}{cle}.")
    elif isinstance(valeur, list) and valeur and all(isinstance(v, (dict, list)) for v in valeur):
        for indice, sous_valeur in enumerate(valeur):
            yield from aplatir(sous_valeur, f"{prefixe}{indice}.")
    else:
        yield f"{prefixe.rstrip('.')} : {json.dumps(valeur, ensure_ascii=False)}"


def decouper(chemin: str, texte: str) -> list[str]:
    """Markdown : un passage par section. JSON : un passage par groupe de 12 lignes clé-valeur."""
    if chemin.endswith(".json"):
        lignes = list(aplatir(json.loads(texte)))
        return ["\n".join(lignes[i:i + 12]) for i in range(0, len(lignes), 12)]
    passages: list[str] = []
    courant: list[str] = []
    for ligne in texte.splitlines():
        if ligne.startswith("#") and courant:
            passages.append("\n".join(courant).strip())
            courant = []
        courant.append(ligne)
    passages.append("\n".join(courant).strip())
    return [p for p in passages if p]


@lru_cache(maxsize=4)
def charger_index(racine: Path = RACINE, corpus: tuple[str, ...] = tuple(CORPUS)
                  ) -> tuple[list[dict[str, Any]], dict[str, int], float]:
    passages: list[dict[str, Any]] = []
    for relatif in corpus:
        chemin = Path(racine) / relatif
        if chemin.exists():
            for texte in decouper(relatif, chemin.read_text(encoding="utf-8")):
                passages.append({"source": relatif, "texte": texte, "jetons": jetons(texte)})
    frequences: dict[str, int] = {}
    for passage in passages:
        for mot in set(passage["jetons"]):
            frequences[mot] = frequences.get(mot, 0) + 1
    longueur_moyenne = sum(len(p["jetons"]) for p in passages) / max(len(passages), 1)
    return passages, frequences, longueur_moyenne


def rechercher(requete: str, k: int = 3, racine: Path = RACINE,
               corpus: tuple[str, ...] = tuple(CORPUS)) -> list[dict[str, Any]]:
    passages, frequences, longueur_moyenne = charger_index(racine, corpus)
    termes = set(jetons(requete))
    total = len(passages)
    resultats = []
    for passage in passages:
        score = 0.0
        longueur = len(passage["jetons"])
        for terme in termes:
            tf = passage["jetons"].count(terme)
            if tf:
                idf = math.log(1 + (total - frequences[terme] + 0.5) / (frequences[terme] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * longueur / longueur_moyenne))
        if score > 0:
            resultats.append({"source": passage["source"], "score": round(score, 3), "extrait": passage["texte"][:1200]})
    resultats.sort(key=lambda r: r["score"], reverse=True)
    return resultats[:k]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requete")
    parser.add_argument("-k", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(rechercher(args.requete, args.k), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
