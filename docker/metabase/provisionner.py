"""Crée ou met à jour les cartes et le tableau métier dans Metabase (lecture seule via lecteur_restitution)."""

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


URL = os.environ.get("METABASE_URL", "http://localhost:3000").rstrip("/")
TABLEAU = "Pilotage du procédé industriel"
CARTES = [
    ("Mesure S1-M4 par minute", "line", "minute", ["cible_moy"]),
    ("Écart à la consigne par minute", "line", "minute", ["ecart_consigne_moy"]),
    ("Mesures nulles en étape 1", "line", "minute", ["zeros_etape1"]),
    ("Mesure S1-M4 par segment matière", "bar", "material_segment", ["cible_moy"]),
    ("Performance des modèles", "table", None, []),
    ("Contrôles qualité réussis", "scalar", None, []),
    ("Réconciliation Lambda batch + flux", "table", None, []),
    ("Catalogue des données", "table", None, []),
]


def api(methode, route, corps=None, session=None):
    entetes = {"Content-Type": "application/json"}
    if session:
        entetes["X-Metabase-Session"] = session
    data = json.dumps(corps).encode("utf-8") if corps is not None else None
    requete = Request(URL + "/api/" + route, data=data, headers=entetes, method=methode)
    with urlopen(requete, timeout=60) as reponse:
        contenu = reponse.read()
    return json.loads(contenu) if contenu else None


def main():
    identifiant = os.environ["METABASE_ADMIN_EMAIL"]
    secret = os.environ["METABASE_ADMIN_PASSWORD"]
    proprietes = api("GET", "session/properties")
    if proprietes.get("setup-token"):
        api("POST", "setup", {
            "token": proprietes["setup-token"],
            "user": {"email": identifiant, "password": secret, "first_name": "Admin", "last_name": "Projet 37"},
            "prefs": {"site_name": "Projet 37", "site_locale": "fr", "allow_tracking": False},
        })
    session = api("POST", "session", {"username": identifiant, "password": secret})["id"]

    bases = api("GET", "database", session=session)["data"]
    base = next((b for b in bases if b["name"] == "Procédé industriel" and b["engine"] == "postgres"), None)
    if base is None:
        base = api("POST", "database", {
            "name": "Procédé industriel", "engine": "postgres",
            "details": {"host": "postgres", "port": 5432, "dbname": "bigdata",
                        "user": os.environ.get("METABASE_PG_USER", "lecteur_restitution"),
                        "password": os.environ.get("POSTGRES_LECTEUR_PASSWORD") or os.environ["POSTGRES_PASSWORD"],
                        "ssl": False},
            "is_full_sync": True,
        }, session)

    doc = Path(__file__).resolve().parents[2] / "docs" / "tableaux-de-bord.md"
    sql = doc.read_text(encoding="utf-8").split("```sql", 1)[1].split("```", 1)[0]
    requetes = [ligne.strip() for ligne in sql.split(";") if ligne.strip()]
    existantes = {c["name"]: c for c in api("GET", "card", session=session) if c.get("database_id") == base["id"]}
    cartes = []
    for (nom, affichage, dimension, mesures), requete in zip(CARTES, requetes, strict=True):
        options = {"graph.dimensions": [dimension], "graph.metrics": mesures} if dimension else {}
        if affichage == "scalar":
            options["scalar.field"] = "reussies"
        corps = {
            "name": nom, "display": affichage, "visualization_settings": options,
            "dataset_query": {"database": base["id"], "type": "native", "native": {"query": requete}},
        }
        carte = (
            api("PUT", f"card/{existantes[nom]['id']}", corps, session)
            if nom in existantes else api("POST", "card", corps, session)
        )
        resultat = api("POST", f"card/{carte['id']}/query", {}, session)
        if resultat.get("status") != "completed" or not resultat["data"]["rows"]:
            raise RuntimeError(f"La carte {nom} ne renvoie pas de données.")
        cartes.append({"id": carte["id"], "nom": nom, "lignes": len(resultat["data"]["rows"])})

    tableaux = api("GET", "dashboard", session=session)
    tableau = next((t for t in tableaux if t["name"] == TABLEAU), None)
    if tableau is None:
        tableau = api("POST", "dashboard", {"name": TABLEAU}, session)
    route = f"dashboard/{tableau['id']}"
    tableau = api("GET", route, session=session)
    existantes = {c["card_id"] for c in tableau["dashcards"]}
    nouvelles = [
        {"id": -index - 1, "card_id": carte["id"], "row": (index // 2) * 6,
         "col": (index % 2) * 12, "size_x": 12, "size_y": 6,
         "parameter_mappings": [], "visualization_settings": {}, "series": []}
        for index, carte in enumerate(cartes) if carte["id"] not in existantes
    ]
    if nouvelles:
        api("PUT", route, {"dashcards": [*tableau["dashcards"], *nouvelles]}, session)
    tableau = api("GET", route, session=session)
    if not {c["id"] for c in cartes}.issubset({c["card_id"] for c in tableau["dashcards"]}):
        raise RuntimeError(f"Le tableau Metabase ne contient pas les {len(cartes)} cartes.")
    print(json.dumps({"tableau": URL + f"/dashboard/{tableau['id']}", "cartes": cartes}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
