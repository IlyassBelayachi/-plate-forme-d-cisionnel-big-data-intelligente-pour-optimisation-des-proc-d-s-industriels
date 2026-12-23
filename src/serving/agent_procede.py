"""Agent Projet 37 avec LLM, appels d’outils et mémoire SQLite par session."""

import argparse
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from assistant_procede import RACINE, RAPPORT, expliquer
from connaissances import rechercher
from detecter_derive import DonneesIndisponibles, lire_gold
from garde_fous import (Journal, enregistrer_recommandation, lister_recommandations, valider_recommandation,
                        verifier_question)
from typage import LLM, Appel, Arguments, Executeur, Message, Resultat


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
    "Indique la source de chaque résultat et n’invente aucun gain. "
    "Pour une question sur la méthode, le modèle, la qualité des données, le seuil ou les limites, "
    "appelle rechercher_documentation et cite la source. "
    "Tu es en lecture seule : tu ne modifies jamais le procédé ; une recommandation est une "
    "proposition que l’opérateur doit valider."
)
CONTEXTE = RACINE / "docker" / "ollama" / "contexte_procede.md"
if CONTEXTE.exists():
    INSTRUCTIONS += "\n\n" + CONTEXTE.read_text(encoding="utf-8")
# qwen3 raisonne longuement avant de répondre (balises <think>) : « /no_think » le désactive.
if os.environ.get("AGENT_SANS_REFLEXION", "1") == "1":
    INSTRUCTIONS += "\n/no_think"
DELAI_LLM = int(os.environ.get("AGENT_LLM_TIMEOUT", "300"))
JOURNAL_DEFAUT = RACINE / "data" / "agent" / "journal.jsonl"
DATE_RUN = "2019-03-06"
FENETRE_MEMOIRE = 6
MAX_APPELS = 8


def definition_outil(nom: str, description: str, exige_minute: bool,
                     proprietes: dict[str, Any] | None = None) -> dict[str, Any]:
    if proprietes is None:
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
    definition_outil(
        "rechercher_documentation",
        "Cherche dans les rapports du projet (modèle, qualité Silver, calibration du détecteur, réévaluation, limites).",
        False,
        {"requete": {"type": "string", "description": "Mots-clés de la recherche"}},
    ),
]


def executer_outil(nom: str, arguments: Arguments) -> Resultat:
    if not isinstance(arguments, dict):
        raise ValueError("Les arguments doivent être un objet JSON.")
    if nom == "consulter_reevaluation" and not arguments:
        _, derniere = lire_gold(avec_reevaluation=True)
        return {"source": "model_reevaluation", "reevaluation": derniere}
    if nom == "rechercher_documentation" and set(arguments) == {"requete"} and isinstance(arguments["requete"], str):
        passages = rechercher(arguments["requete"])
        if not passages:
            return {"source": "documentation", "decision": "abstention", "motif": "Aucun passage pertinent trouvé.", "passages": []}
        return {"source": "documentation", "passages": passages}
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
    resultat["portee"] = "L’écart observé provient des mesures historiques. Seuls les scénarios de réglage sont simulés."
    if nom == "consulter_etat":
        resultat.pop("simulation", None)
    return resultat


def appeler_llm(messages: list[Message], url: str, modele: str, cle: str | None) -> Message:
    corps = json.dumps({"model": modele, "messages": messages, "tools": OUTILS}).encode("utf-8")
    entetes = {"Content-Type": "application/json"}
    if cle:
        entetes["Authorization"] = f"Bearer {cle}"
    requete = Request(url.rstrip("/") + "/chat/completions", data=corps, headers=entetes)
    with urlopen(requete, timeout=DELAI_LLM) as reponse:
        message = json.load(reponse)["choices"][0]["message"]
    return {cle: message[cle] for cle in ("role", "content", "tool_calls") if cle in message}


def presenter_resultat(nom: str, resultat: Resultat) -> str:
    """Formate les faits avec leur provenance, indépendamment du texte du LLM."""
    if "erreur" in resultat:
        return f"Outil {nom} — {resultat['erreur']}"
    if nom == "rechercher_documentation":
        if not resultat["passages"]:
            return "### Documentation\nAbstention : aucun passage pertinent trouvé dans les rapports."
        extraits = [f"- `{p['source']}` : {p['extrait'][:400]}" for p in resultat["passages"]]
        return "### Documentation du projet\n" + "\n".join(extraits)
    if nom == "consulter_reevaluation":
        reevaluation = resultat["reevaluation"]
        if reevaluation is None:
            return "### Réévaluation MLflow\nAucun verdict disponible."
        raison = " ".join(reevaluation["raisons"])
        return (
            "### Réévaluation MLflow sur rejeu historique\n"
            f"Verdict : **{reevaluation['decision']}**. Modèle retenu : "
            f"`{reevaluation['modele_retenu']}`. {raison}\n"
            f"Identifiant MLflow : `{reevaluation['mlflow_run_id']}`."
        )

    observation = resultat.get("observation")
    historique = f"### Mesures historiques · {resultat['minute']}\nSource : `{resultat['source_observation']}`."
    if observation is not None:
        historique += (
            f" Écart moyen observé : **{observation['ecart_consigne_moy']:+.4f}**. "
            f"Seuil : {resultat['seuil']:.4f}. Statut : **{observation['statut']}**."
        )
    historique += f" {resultat['motif']}"
    simulation = resultat.get("simulation")
    if simulation is None:
        return historique

    choisi = simulation["scenario_retenu"]
    lignes = [
        "### Résultats simulés · simulateur pédagogique",
        "Commande : consigne d’alimentation normalisée. La variation est exprimée en pas simulés.",
        *[
            f"- Variation {s['variation_consigne_alimentation']:+d} : écart simulé {s['ecart_simule']:+.4f}."
            for s in simulation["scenarios"]
        ],
        f"Scénario retenu : **{choisi['variation_consigne_alimentation']:+d} pas simulés**. "
        f"Réduction simulée de l’écart absolu : **{simulation['amelioration_simulee']:.4f}**.",
    ]
    if "recommandation_id" in resultat:
        lignes.append(
            f"Proposition n° {resultat['recommandation_id']} **en attente de validation** par un opérateur. "
            "Rien n’est appliqué au procédé."
        )
    return historique + "\n\n" + "\n".join(lignes)


def traiter(question: str, historique: list[Message], llm: LLM, executer: Executeur = executer_outil,
            journal: Journal | None = None) -> list[Message]:
    journal = journal or Journal(None)
    tour = [{"role": "user", "content": question}]
    refus = verifier_question(question)
    if refus:
        journal.ecrire("refus", question=question, motif=refus)
        tour.append({"role": "assistant", "content": f"Demande refusée : {refus}. L’agent est en lecture seule et répond sur l’état du procédé."})
        return tour
    messages = [{"role": "system", "content": INSTRUCTIONS}, *historique]
    # Minutes que l’utilisateur a réellement données (question et tours précédents de la session).
    minutes_donnees = {
        extraire_minute(m["content"]) for m in [*historique, tour[0]]
        if m.get("role") == "user" and isinstance(m.get("content"), str)
    } - {None}
    minute_courante = extraire_minute(question)
    if minute_courante:
        minutes_donnees = {minute_courante}
    appels_effectues = 0
    faits: dict[tuple[str, str], str] = {}
    while appels_effectues <= MAX_APPELS:
        try:
            message = llm(messages + tour)
        except (URLError, TimeoutError, OSError, KeyError, ValueError) as erreur:
            journal.ecrire("llm_indisponible", erreur=str(erreur))
            return [tour[0], {"role": "assistant", "content": mode_degrade(question, executer, journal, historique)}]
        tour.append(message)
        appels = message.get("tool_calls") or []
        if not appels and appels_effectues == 0:
            # Le LLM a répondu sans outil : les règles du mode dégradé prennent le relais.
            for nom, arguments_regles in choisir_outils(question, historique):
                resultat = executer_protege(executer, nom, arguments_regles)
                journal.ecrire("appel_outil", outil=nom, arguments=arguments_regles, mode="secours_regles",
                               statut="erreur" if "erreur" in resultat else "ok")
                faits[(nom, json.dumps(arguments_regles))] = presenter_resultat(nom, resultat)
        if not appels:
            tour[-1] = {
                "role": "assistant",
                "content": "\n\n".join(faits.values()) or (
                    "Précisez la minute historique à consulter, ou demandez la dernière réévaluation du modèle."
                ),
            }
            return tour
        if appels_effectues + len(appels) > MAX_APPELS:
            break
        for appel in appels:
            fonction = appel["function"]
            arguments = fonction.get("arguments") or "{}"
            debut = time.perf_counter()
            try:
                valeurs = json.loads(arguments)
            except (ValueError, TypeError) as erreur:
                resultat = {"erreur": f"Arguments JSON invalides : {erreur}"}
            else:
                if not isinstance(valeurs, dict):
                    resultat = {"erreur": "Les arguments doivent être un objet JSON."}
                else:
                    minute = valeurs.get("minute")
                    if isinstance(minute, str) and minute[:16] not in minutes_donnees:
                        resultat = {"erreur": "Minute non donnée par l’utilisateur : lui demander la minute à consulter."}
                        journal.ecrire("argument_refuse", outil=fonction["name"], arguments=arguments)
                    else:
                        resultat = executer_protege(executer, fonction["name"], valeurs)
            journal.ecrire(
                "appel_outil", outil=fonction["name"], arguments=arguments,
                statut="erreur" if "erreur" in resultat else resultat.get("action_operateur", resultat.get("decision", "ok")),
                duree_s=round(time.perf_counter() - debut, 3),
            )
            faits[(fonction["name"], arguments)] = presenter_resultat(fonction["name"], resultat)
            tour.append({
                "role": "tool", "tool_call_id": appel["id"],
                "content": json.dumps(resultat, ensure_ascii=False, allow_nan=False),
            })
            appels_effectues += 1
    raise RuntimeError("Le LLM n’a pas conclu dans la limite d’appels d’outils.")


def executer_protege(executer: Executeur, nom: str, arguments: Arguments) -> Resultat:
    """Une panne de la base ou un argument invalide devient une erreur lisible, pas un arrêt de l’agent."""
    try:
        return executer(nom, arguments)
    except (ValueError, TypeError, OSError, DonneesIndisponibles) as erreur:
        return {"erreur": str(erreur)}


MINUTE_ISO = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{1,2}):(\d{2})")
MINUTE_TEXTE = re.compile(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})\b")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin",
        "juillet", "août", "septembre", "octobre", "novembre", "décembre")
DATE_TEXTE = re.compile(r"\b(\d{1,2})(?:er)?\s+(" + "|".join(MOIS) + r")\s+(\d{4})\b", re.IGNORECASE)
DATE_NUMERIQUE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
DATE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
REFERENCE_MINUTE = re.compile(r"\b(?:cette|la\s+m[eê]me)\s+(?:m[eê]me\s+)?(?:minute|heure)\b", re.IGNORECASE)


def extraire_minute(question: str) -> str | None:
    """Minute ISO ou heure seule ; une heure seule désigne le run unique du 6 mars 2019."""
    trouve = MINUTE_ISO.search(question)
    if trouve:
        jour, heure, minute = trouve.groups()
        return f"{jour}T{int(heure):02d}:{minute}"
    trouve = MINUTE_TEXTE.search(question)
    if trouve:
        heure, minute = trouve.groups()
        jour = DATE_RUN
        date_texte = DATE_TEXTE.search(question)
        date_num = DATE_NUMERIQUE.search(question)
        date_iso = DATE_ISO.search(question)
        if date_texte:
            quantieme, mois, annee = date_texte.groups()
            jour = f"{annee}-{MOIS.index(mois.lower()) + 1:02d}-{int(quantieme):02d}"
        elif date_num:
            quantieme, mois, annee = date_num.groups()
            jour = f"{annee}-{int(mois):02d}-{int(quantieme):02d}"
        elif date_iso:
            jour = date_iso.group()
        return f"{jour}T{int(heure):02d}:{minute}"
    return None


def choisir_outils(question: str, historique: Sequence[Message] = ()) -> list[Appel]:
    """Règles du mode dégradé, sans LLM. Servent aussi de référence dans l’évaluation."""
    texte = question.lower()
    minute = extraire_minute(question)
    if minute is None and REFERENCE_MINUTE.search(question):
        for message in reversed(historique):
            if message.get("role") == "user":
                minute = extraire_minute(message["content"])
                if minute is not None:
                    break
    appels = []
    if minute:
        nom = "comparer_reglages" if re.search(r"r[ée]glage|sc[ée]nario|compar|recommand", texte) else "consulter_etat"
        appels.append((nom, {"minute": minute}))
    if re.search(r"mlflow|r[ée][ée]valuation|candidat", texte):
        appels.append(("consulter_reevaluation", {}))
    if not appels and re.search(r"seuil|mod[eè]le|qualit|limite|m[ée]thode|r2|r²|mae|rmse|great expectations|variable", texte):
        appels.append(("rechercher_documentation", {"requete": question}))
    return appels


def mode_degrade(question: str, executer: Executeur = executer_outil, journal: Journal | None = None,
                 historique: Sequence[Message] = ()) -> str:
    journal = journal or Journal(None)
    faits = []
    for nom, arguments in choisir_outils(question, historique):
        try:
            resultat = executer(nom, arguments)
        except (ValueError, TypeError, OSError, DonneesIndisponibles) as erreur:
            resultat = {"erreur": str(erreur)}
        journal.ecrire("appel_outil", outil=nom, arguments=arguments, mode="degrade",
                       statut="erreur" if "erreur" in resultat else "ok")
        faits.append(presenter_resultat(nom, resultat))
    entete = "Mode dégradé : le LLM est indisponible. Réponse construite par règles à partir des outils."
    if not faits:
        return entete + " Précisez une minute (ex. 2019-03-06T14:03) ou demandez la dernière réévaluation MLflow."
    return entete + "\n\n" + "\n\n".join(faits)


def echanger(base: Path, session: str, question: str, llm: LLM, executer: Executeur = executer_outil,
             journal: Journal | None = None) -> str:
    journal = journal or Journal(None)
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

        def executer_avec_validation(nom: str, arguments: Arguments) -> Resultat:
            resultat = executer(nom, arguments)
            if nom == "comparer_reglages" and isinstance(resultat, dict) and "simulation" in resultat:
                proposition = resultat["simulation"]["scenario_retenu"]
                resultat["recommandation_id"] = enregistrer_recommandation(
                    connexion, session, resultat["minute"], proposition)
                journal.ecrire("recommandation_en_attente", id=resultat["recommandation_id"],
                               session=session, minute=resultat["minute"], proposition=proposition)
            return resultat

        journal.ecrire("question", session=session, question=question)
        tour = traiter(question, historique, llm, executer_avec_validation, journal)
        connexion.execute("INSERT INTO tours(session, messages) VALUES (?, ?)", (session, json.dumps(tour)))
        journal.ecrire("reponse", session=session, reponse=tour[-1]["content"])
        return str(tour[-1]["content"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    parser.add_argument("--question")
    parser.add_argument("--memoire", type=Path, default=RACINE / "data" / "agent" / "memoire.sqlite3")
    parser.add_argument("--journal", type=Path, default=JOURNAL_DEFAUT)
    parser.add_argument("--valider", type=int, metavar="ID", help="valider ou refuser une recommandation")
    parser.add_argument("--decision", choices=["accepter", "refuser"])
    parser.add_argument("--operateur")
    parser.add_argument("--commentaire", default="")
    parser.add_argument("--lister", action="store_true", help="lister les recommandations et leur statut")
    args = parser.parse_args()
    journal = Journal(args.journal)

    if args.lister or args.valider is not None:
        args.memoire.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(args.memoire)) as connexion, connexion:
            if args.valider is not None:
                if not args.decision or not args.operateur:
                    parser.error("--valider exige --decision et --operateur.")
                statut = valider_recommandation(connexion, args.valider, args.decision, args.operateur, args.commentaire)
                journal.ecrire("validation", id=args.valider, statut=statut, operateur=args.operateur,
                               commentaire=args.commentaire)
                print(f"Recommandation {args.valider} : {statut} par {args.operateur}.")
            for ligne in lister_recommandations(connexion):
                print(" | ".join("" if v is None else str(v) for v in ligne))
        return

    if not args.session or not args.question:
        parser.error("--session et --question sont obligatoires.")
    url = os.environ.get("AGENT_LLM_URL", "http://ollama:11434/v1")
    modele = os.environ.get("AGENT_LLM_MODEL", "agent-procede")
    cle = os.environ.get("AGENT_LLM_KEY")

    def llm(messages: list[Message]) -> Message:
        return appeler_llm(messages, url, modele, cle)

    print(echanger(args.memoire, args.session, args.question, llm, journal=journal))


if __name__ == "__main__":
    main()
