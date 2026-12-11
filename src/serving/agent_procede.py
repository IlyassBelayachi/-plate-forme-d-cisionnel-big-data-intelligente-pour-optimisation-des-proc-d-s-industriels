"""Agent Projet 37 avec LLM, appels d’outils et mémoire SQLite par session."""

import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from urllib.request import Request, urlopen

from assistant_procede import RACINE, RAPPORT, expliquer
from detecter_derive import lire_gold


INSTRUCTIONS = (
    "Tu es un agent d’aide à la décision pour la cible S1-M4. Réponds en français. "
    "Appelle les outils pour tout chiffre, état, scénario ou décision MLflow. "
    "Si l’utilisateur dit « cette minute », reprends la minute exacte donnée plus tôt. "
    "Les dates sont les horodatages historiques du procédé. Si aucune minute n’est connue, "
    "demande-la. Présente les scénarios comme des simulations pédagogiques sans effet "
    "sur un équipement réel. Le détecteur constate un écart, sans établir sa cause. "
    "Le simulateur compare des pas normalisés et ne permet ni de valider une cause "
    "racine ni de recommander une modification réelle. "
    "Si l’outil indique une abstention, explique sa raison. "
    "L’action opérateur concerne le procédé. Un verdict MLflow concerne le modèle "
    "et provient uniquement de consulter_reevaluation. Omet le verdict MLflow "
    "si cet outil n’a pas donné de résultat dans le tour en cours. "
    "Indique la source de chaque résultat et n’invente aucun gain."
)
FENETRE_MEMOIRE = 6
MAX_APPELS = 8


def definition_outil(nom, description, exige_minute):
    proprietes = {"minute": {"type": "string", "description": "Date locale ISO, ex. 2019-03-06T14:03"}} if exige_minute else {}
    return {"type": "function", "function": {
        "name": nom, "description": description, "parameters": {
            "type": "object", "properties": proprietes, "required": list(proprietes),
            "additionalProperties": False,
        },
    }}


OUTILS = [
    definition_outil("consulter_etat", "Lit l’état historique et explique la dérive à une minute.", True),
    definition_outil("comparer_reglages", "Compare les réglages simulés à une minute en dérive.", True),
    definition_outil("consulter_reevaluation", "Lit la dernière décision de réévaluation MLflow exportée.", False),
]


def executer_outil(nom, arguments):
    if not isinstance(arguments, dict):
        raise ValueError("Les arguments doivent être un objet JSON.")
    if nom == "consulter_reevaluation" and not arguments:
        _, derniere = lire_gold(avec_reevaluation=True)
        return {"source": "model_reevaluation", "reevaluation": derniere}
    if nom not in {"consulter_etat", "comparer_reglages"} or set(arguments) != {"minute"}:
        raise ValueError("Outil inconnu ou arguments invalides.")
    minute = datetime.fromisoformat(arguments["minute"])
    if minute.tzinfo is not None or minute.second or minute.microsecond:
        raise ValueError("Indiquer une minute historique sans secondes ni fuseau.")

    with RAPPORT.open(encoding="utf-8") as fichier:
        calibration = json.load(fichier)
    debut = datetime.fromisoformat(calibration["test"]["debut"])
    fin = datetime.fromisoformat(calibration["test"]["fin"])
    lignes = [(instant, ecart) for instant, ecart in lire_gold() if debut <= instant <= fin]
    resultat = expliquer(lignes, minute, calibration, "gold_kpi_minute")
    resultat["action_operateur"] = resultat.pop("decision")
    resultat["portee"] = "Observation de l’écart et comparaison pédagogique. Cause et effet réel inconnus."
    if nom == "consulter_etat":
        resultat.pop("simulation", None)
    return resultat


def appeler_llm(messages, url, modele, cle):
    corps = json.dumps({"model": modele, "messages": messages, "tools": OUTILS}).encode("utf-8")
    entetes = {"Content-Type": "application/json"}
    if cle:
        entetes["Authorization"] = f"Bearer {cle}"
    requete = Request(url.rstrip("/") + "/chat/completions", data=corps, headers=entetes)
    with urlopen(requete, timeout=180) as reponse:
        message = json.load(reponse)["choices"][0]["message"]
    return {cle: message[cle] for cle in ("role", "content", "tool_calls") if cle in message}


def traiter(question, historique, llm, executer=executer_outil):
    messages = [{"role": "system", "content": INSTRUCTIONS}, *historique]
    tour = [{"role": "user", "content": question}]
    appels_effectues = 0
    while appels_effectues <= MAX_APPELS:
        message = llm(messages + tour)
        tour.append(message)
        appels = message.get("tool_calls") or []
        if not appels:
            if not message.get("content"):
                raise RuntimeError("Le LLM a renvoyé une réponse vide.")
            return tour
        if appels_effectues + len(appels) > MAX_APPELS:
            break
        for appel in appels:
            fonction = appel["function"]
            arguments = fonction.get("arguments") or "{}"
            try:
                resultat = executer(fonction["name"], json.loads(arguments))
            except (ValueError, TypeError) as erreur:
                resultat = {"erreur": str(erreur)}
            tour.append({
                "role": "tool", "tool_call_id": appel["id"],
                "content": json.dumps(resultat, ensure_ascii=False, allow_nan=False),
            })
            appels_effectues += 1
    raise RuntimeError("Le LLM n’a pas conclu dans la limite d’appels d’outils.")


def echanger(base, session, question, llm, executer=executer_outil):
    base.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(base)) as connexion, connexion:
        connexion.execute("PRAGMA journal_mode=WAL")
        connexion.execute("""
            CREATE TABLE IF NOT EXISTS tours (
                id INTEGER PRIMARY KEY, session TEXT NOT NULL, messages TEXT NOT NULL
            )
        """)
        recents = connexion.execute(
            "SELECT messages FROM tours WHERE session = ? ORDER BY id DESC LIMIT ?",
            (session, FENETRE_MEMOIRE),
        ).fetchall()
        historique = [message for (tour,) in reversed(recents) for message in json.loads(tour)]
        tour = traiter(question, historique, llm, executer)
        connexion.execute("INSERT INTO tours(session, messages) VALUES (?, ?)", (session, json.dumps(tour)))
        return tour[-1]["content"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--memoire", type=Path, default=RACINE / "data" / "agent" / "memoire.sqlite3")
    args = parser.parse_args()
    url = os.environ.get("AGENT_LLM_URL", "http://host.docker.internal:11434/v1")
    modele = os.environ.get("AGENT_LLM_MODEL", "qwen3:4b")
    cle = os.environ.get("AGENT_LLM_KEY")

    def llm(messages):
        return appeler_llm(messages, url, modele, cle)

    print(echanger(args.memoire, args.session, args.question, llm))


if __name__ == "__main__":
    main()
