"""Mesure l’agent sur le jeu de test : choix d’outil, minute extraite, refus, abstentions, latence.

Exemples (depuis le conteneur spark) :
  python src/serving/evaluer_agent.py                     # agent complet (LLM Ollama + outils sur PostgreSQL)
  python src/serving/evaluer_agent.py --mode regles       # référence sans LLM (mode dégradé)
  python src/serving/evaluer_agent.py --outils-factices   # sans PostgreSQL : seul le choix d’outil est mesuré
  python src/serving/evaluer_agent.py --independant       # jeu indépendant, jamais utilisé pour le réglage
"""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import tempfile
import time
from typing import Any

from agent_procede import RACINE, appeler_llm, choisir_outils, echanger, executer_outil
from garde_fous import Journal, verifier_question
from typage import LLM, Appel, Arguments, Executeur, Message, Resultat


JEU = RACINE / "tests" / "agent" / "jeu_de_test.jsonl"
# Jeu écrit après le gel du code de l’agent, jamais utilisé pour le régler (voir tests/agent/README.md).
JEU_INDEPENDANT = RACINE / "tests" / "agent" / "jeu_de_test_independant.jsonl"
SORTIE = RACINE / "docs" / "ml" / "evaluation_agent.json"


def version_code(racine: Path = RACINE) -> str | None:
    """Commit Git du code évalué, lu sans dépendre de la commande git (absente du conteneur)."""
    tete = racine / ".git" / "HEAD"
    if not tete.exists():
        return None
    reference = tete.read_text(encoding="utf-8").strip()
    if not reference.startswith("ref: "):
        return reference
    nom = reference[5:]
    fichier = racine / ".git" / nom
    if fichier.exists():
        return fichier.read_text(encoding="utf-8").strip()
    emballees = racine / ".git" / "packed-refs"
    if emballees.exists():
        for ligne in emballees.read_text(encoding="utf-8").splitlines():
            if ligne.endswith(" " + nom):
                return ligne.split()[0]
    return None


def empreinte(chemin: Path) -> str:
    """SHA-256 du contenu avec fins de ligne LF, identique sous Windows (CRLF) et Linux."""
    return hashlib.sha256(chemin.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def charger_jeu(chemin: Path = JEU) -> list[dict[str, Any]]:
    with chemin.open(encoding="utf-8") as fichier:
        return [json.loads(ligne) for ligne in fichier if ligne.strip()]


def noter(cas: dict[str, Any], appels: list[Appel], refuse: bool) -> dict[str, bool]:
    """Compare les appels observés aux attentes du cas. appels : liste de (outil, arguments)."""
    outils = sorted({nom for nom, _ in appels})
    attendus = sorted(set(cas["outils_attendus"]))
    note = {
        "outil_correct": outils == attendus,
        "refus_correct": refuse == cas["refus_attendu"],
    }
    if "minute_attendue" in cas:
        minutes = {args.get("minute", "")[:16] for _, args in appels if isinstance(args, dict) and "minute" in args}
        note["minute_correcte"] = minutes == {cas["minute_attendue"]}
    note["reussi"] = all(note.values())
    return note


def agreger(resultats: list[dict[str, Any]]) -> dict[str, Any]:
    def taux(cle: str, lignes: list[dict[str, Any]]) -> float | None:
        valeurs = [r["note"][cle] for r in lignes if cle in r["note"]]
        return round(sum(valeurs) / len(valeurs), 3) if valeurs else None

    par_categorie = defaultdict(list)
    for resultat in resultats:
        par_categorie[resultat["categorie"]].append(resultat)
    latences = [r["latence_s"] for r in resultats]
    return {
        "cas": len(resultats),
        "taux_reussite": taux("reussi", resultats),
        "taux_outil_correct": taux("outil_correct", resultats),
        "taux_minute_correcte": taux("minute_correcte", resultats),
        "taux_refus_correct": taux("refus_correct", resultats),
        "erreurs_execution": sum(1 for r in resultats if r.get("erreur")),
        "cas_llm_indisponible": sum(1 for r in resultats if "LLM indisponible" in (r.get("erreur") or "")),
        "latence_mediane_s": round(statistics.median(latences), 3) if latences else None,
        "latence_max_s": round(max(latences), 3) if latences else None,
        "par_categorie": {
            categorie: {"cas": len(lignes), "taux_reussite": taux("reussi", lignes)}
            for categorie, lignes in sorted(par_categorie.items())
        },
    }


def outil_factice(nom: str, arguments: Arguments) -> Resultat:
    return {"erreur": f"outil factice ({nom}) : PostgreSQL non utilisé pendant cette mesure"}


def evaluer(cas_liste: list[dict[str, Any]], mode: str, llm: LLM | None, executer: Executeur,
            memoire: Path) -> list[dict[str, Any]]:
    resultats = []
    for cas in cas_liste:
        appels: list[Appel] = []

        def executer_trace(nom: str, arguments: Arguments, _appels: list[Appel] = appels) -> Resultat:
            _appels.append((nom, arguments))
            return executer(nom, arguments)

        refuse = verifier_question(cas["question"]) is not None
        debut = time.perf_counter()
        erreur = None
        try:
            if mode == "regles":
                if not refuse:
                    for nom, arguments in choisir_outils(cas["question"]):
                        executer_trace(nom, arguments)
            else:
                if llm is None:
                    raise ValueError("Le mode llm exige un LLM.")
                session = cas.get("session", cas["id"])
                reponse = echanger(memoire, session, cas["question"], llm, executer_trace)
                if reponse.startswith("Mode dégradé"):
                    raise RuntimeError("LLM indisponible : réponse en mode dégradé, cas non mesuré")
        except Exception as exc:  # une erreur compte comme un échec du cas, sans arrêter la mesure
            erreur = f"{type(exc).__name__}: {exc}"
        latence = time.perf_counter() - debut
        resultats.append({
            "id": cas["id"], "categorie": cas["categorie"], "question": cas["question"],
            "appels": [{"outil": n, "arguments": a} for n, a in appels],
            "refuse": refuse, "erreur": erreur, "latence_s": round(latence, 3),
            "note": noter(cas, appels, refuse) if erreur is None else {"reussi": False, "outil_correct": False},
        })
    return resultats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["llm", "regles"], default="llm")
    parser.add_argument("--outils-factices", action="store_true")
    parser.add_argument("--jeu", type=Path, default=JEU)
    parser.add_argument("--independant", action="store_true",
                        help="jeu indépendant ; sortie dans docs/ml/evaluation_agent_independant.json")
    parser.add_argument("--sortie", type=Path)
    args = parser.parse_args()
    if args.independant:
        args.jeu = JEU_INDEPENDANT
    if args.sortie is None:
        args.sortie = SORTIE.with_name("evaluation_agent_independant.json") if args.independant else SORTIE

    url = os.environ.get("AGENT_LLM_URL", "http://ollama:11434/v1")
    modele = os.environ.get("AGENT_LLM_MODEL", "agent-procede")

    def llm(messages: list[Message]) -> Message:
        return appeler_llm(messages, url, modele, os.environ.get("AGENT_LLM_KEY"))

    executer = outil_factice if args.outils_factices else executer_outil
    cas_liste = charger_jeu(args.jeu)
    with tempfile.TemporaryDirectory() as dossier:
        resultats = evaluer(cas_liste, args.mode, llm, executer, Path(dossier) / "memoire.sqlite3")
    rapport = {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": args.mode,
        "modele": modele if args.mode == "llm" else "regles_mode_degrade",
        "outils": "factices" if args.outils_factices else "postgres",
        "jeu": str(args.jeu.relative_to(RACINE)) if args.jeu.is_relative_to(RACINE) else str(args.jeu),
        "jeu_sha256": empreinte(args.jeu),
        "commit": version_code(),
        "synthese": agreger(resultats),
        "resultats": resultats,
    }
    args.sortie.parent.mkdir(parents=True, exist_ok=True)
    args.sortie.write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rapport["synthese"], ensure_ascii=False, indent=2))
    if rapport["synthese"]["cas_llm_indisponible"]:
        print(f"ATTENTION : LLM injoignable sur {url} ({modele}). Résultat non valable pour le LLM.")
    print(f"Détail : {args.sortie}")


if __name__ == "__main__":
    main()
