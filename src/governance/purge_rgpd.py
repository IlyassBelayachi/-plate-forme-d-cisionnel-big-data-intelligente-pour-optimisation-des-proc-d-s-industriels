"""Purge RGPD des seules données qui peuvent être personnelles : les échanges avec l'agent.

Les mesures du procédé ne concernent aucune personne. En revanche, une question saisie
dans l'agent peut contenir du texte personnel, et le nom de l'opérateur qui valide une
recommandation est une donnée personnelle. Ce script applique :

- l'effacement d'une session à la demande (`--session`) : mémoire, recommandations, journal ;
- la durée de conservation (`--jours`, 30 par défaut) : lignes du journal plus anciennes
  supprimées, noms d'opérateurs des décisions plus anciennes remplacés par un pseudonyme.

`--simulation` affiche ce qui serait fait sans rien modifier.
"""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
MEMOIRE = Path(os.environ.get("AGENT_MEMOIRE", RACINE / "data" / "agent" / "memoire.sqlite3"))
JOURNAL = Path(os.environ.get("AGENT_JOURNAL", RACINE / "data" / "agent" / "journal.jsonl"))


def pseudonyme(nom: str) -> str:
    return "operateur-" + hashlib.sha256(nom.encode("utf-8")).hexdigest()[:10]


def tables(connexion) -> set:
    return {nom for (nom,) in connexion.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def purger_memoire(base: Path, session, limite: str, simulation: bool) -> dict:
    bilan = {"tours_effaces": 0, "recommandations_effacees": 0, "operateurs_pseudonymises": 0}
    if not base.exists():
        return bilan
    with closing(sqlite3.connect(base)) as connexion, connexion:
        presentes = tables(connexion)
        if session and "tours" in presentes:
            bilan["tours_effaces"] = connexion.execute(
                "SELECT count(*) FROM tours WHERE session = ?", (session,)).fetchone()[0]
            if not simulation:
                connexion.execute("DELETE FROM tours WHERE session = ?", (session,))
        if "recommandations" not in presentes:
            return bilan
        if session:
            bilan["recommandations_effacees"] = connexion.execute(
                "SELECT count(*) FROM recommandations WHERE session = ?", (session,)).fetchone()[0]
            if not simulation:
                connexion.execute("DELETE FROM recommandations WHERE session = ?", (session,))
        anciennes = connexion.execute(
            "SELECT id, operateur FROM recommandations WHERE decide_le < ? "
            "AND operateur IS NOT NULL AND operateur NOT LIKE 'operateur-%'", (limite,)).fetchall()
        bilan["operateurs_pseudonymises"] = len(anciennes)
        if not simulation:
            connexion.executemany("UPDATE recommandations SET operateur = ? WHERE id = ?",
                                  [(pseudonyme(nom), identifiant) for identifiant, nom in anciennes])
    return bilan


def purger_journal(journal: Path, session, limite: str, simulation: bool) -> dict:
    bilan = {"lignes_journal_effacees": 0}
    if not journal.exists():
        return bilan
    gardees = []
    for ligne in journal.read_text(encoding="utf-8").splitlines():
        if not ligne.strip():
            continue
        try:
            evenement = json.loads(ligne)
        except json.JSONDecodeError:
            gardees.append(ligne)
            continue
        trop_ancienne = evenement.get("horodatage", "") < limite
        de_la_session = session is not None and evenement.get("session") == session
        if trop_ancienne or de_la_session:
            bilan["lignes_journal_effacees"] += 1
        else:
            gardees.append(ligne)
    if not simulation and bilan["lignes_journal_effacees"]:
        temporaire = journal.with_suffix(".tmp")
        temporaire.write_text("".join(l + "\n" for l in gardees), encoding="utf-8")
        temporaire.replace(journal)
    return bilan


def purger(memoire: Path, journal: Path, session=None, jours: int = 30, simulation: bool = False,
           maintenant=None) -> dict:
    maintenant = maintenant or datetime.now(timezone.utc)
    limite = (maintenant - timedelta(days=jours)).isoformat(timespec="seconds")
    return {**purger_memoire(memoire, session, limite, simulation),
            **purger_journal(journal, session, limite, simulation),
            "limite_conservation": limite, "simulation": simulation}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--session", help="effacer toutes les données de cette session (droit à l'effacement)")
    p.add_argument("--jours", type=int, default=30, help="durée de conservation du journal, en jours")
    p.add_argument("--simulation", action="store_true", help="afficher sans modifier")
    p.add_argument("--memoire", type=Path, default=MEMOIRE)
    p.add_argument("--journal", type=Path, default=JOURNAL)
    a = p.parse_args()
    bilan = purger(a.memoire, a.journal, a.session, a.jours, a.simulation)
    for cle, valeur in bilan.items():
        print(f"{cle:<28} {valeur}")


if __name__ == "__main__":
    main()
