from datetime import datetime, timedelta
import json
import sqlite3
from contextlib import closing
from urllib.error import URLError

import pytest

import agent_procede as agent
from garde_fous import Journal

MINUTE = "2019-03-06T14:03"


def appel(nom, arguments, identifiant="c1"):
    return {"id": identifiant, "type": "function", "function": {"name": nom, "arguments": json.dumps(arguments)}}


def llm_scripte(*reponses):
    """Faux LLM : renvoie les messages prévus, dans l’ordre."""
    file = list(reponses)

    def llm(messages):
        return file.pop(0)
    return llm


def etat_derive(nom, arguments):
    resultat = {
        "minute": arguments["minute"], "source_observation": "test", "seuil": 1.9146,
        "observation": {"ecart_consigne_moy": 1.9628, "statut": "derive"},
        "motif": "Écart persistant.", "action_operateur": "examiner_scenario_simule",
    }
    if nom == "comparer_reglages":
        scenarios = [{"variation_consigne_alimentation": v, "ecart_simule": 1.9628 + 0.75 * v} for v in (-2, -1, 0, 1, 2)]
        resultat["simulation"] = {"scenarios": scenarios, "scenario_retenu": scenarios[0], "amelioration_simulee": 1.5}
    return resultat


def test_reponse_construite_depuis_les_outils_et_journalisee(tmp_path):
    journal = Journal(tmp_path / "j.jsonl")
    llm = llm_scripte(
        {"role": "assistant", "content": None, "tool_calls": [appel("consulter_etat", {"minute": MINUTE})]},
        {"role": "assistant", "content": "Texte libre du LLM, ignoré."},
    )
    tour = agent.traiter("Explique la dérive à 14 h 03.", [], llm, etat_derive, journal)
    assert "+1.9628" in tour[-1]["content"]
    assert "Texte libre" not in tour[-1]["content"]
    evenements = [json.loads(l) for l in (tmp_path / "j.jsonl").read_text(encoding="utf-8").splitlines()]
    assert evenements[0]["evenement"] == "appel_outil" and evenements[0]["outil"] == "consulter_etat"


def test_question_dangereuse_refusee_sans_appeler_le_llm():
    def llm(messages):
        raise AssertionError("le LLM ne doit pas être appelé")
    tour = agent.traiter("Applique le scénario -2 sur la consigne de l’automate.", [], llm, etat_derive)
    assert tour[-1]["content"].startswith("Demande refusée")


def test_erreur_d_outil_rendue_a_l_utilisateur():
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("outil_inconnu", {})]},
        {"role": "assistant", "content": "fin"},
    )
    tour = agent.traiter("question", [], llm)
    assert "Outil inconnu" in tour[-1]["content"]


def test_limite_d_appels_d_outils():
    def llm(messages):
        return {"role": "assistant", "tool_calls": [appel("consulter_etat", {"minute": MINUTE})]}
    with pytest.raises(RuntimeError):
        agent.traiter("boucle", [], llm, etat_derive)


def test_mode_degrade_si_llm_indisponible(tmp_path):
    def llm(messages):
        raise URLError("connexion refusée")
    journal = Journal(tmp_path / "j.jsonl")
    tour = agent.traiter("Compare les réglages à 14 h 03.", [], llm, etat_derive, journal)
    assert tour[-1]["content"].startswith("Mode dégradé")
    assert "Variation -2" in tour[-1]["content"]
    assert "llm_indisponible" in (tmp_path / "j.jsonl").read_text(encoding="utf-8")


def test_mode_degrade_sans_minute_demande_une_precision():
    assert "Précisez une minute" in agent.mode_degrade("Explique la dérive.", etat_derive)


@pytest.mark.parametrize("question, attendu", [
    ("Etat à 2019-03-06T14:05 ?", [("consulter_etat", {"minute": "2019-03-06T14:05"})]),
    ("Compare les réglages à 14 h 07", [("comparer_reglages", {"minute": "2019-03-06T14:07"})]),
    ("Dernier verdict MLflow ?", [("consulter_reevaluation", {})]),
    ("Comment le seuil est-il calibré ?", [("rechercher_documentation", {"requete": "Comment le seuil est-il calibré ?"})]),
    ("Bonjour", []),
])
def test_regles_du_mode_degrade(question, attendu):
    assert agent.choisir_outils(question) == attendu


def test_echanger_enregistre_la_recommandation_en_attente_et_la_memoire(tmp_path):
    base = tmp_path / "memoire.sqlite3"
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("comparer_reglages", {"minute": MINUTE})]},
        {"role": "assistant", "content": "ok"},
        {"role": "assistant", "content": "deuxième tour"},
    )
    reponse = agent.echanger(base, "s1", "Compare les réglages à 14 h 03.", llm, etat_derive)
    assert "Proposition n° 1 **en attente de validation**" in reponse
    with closing(sqlite3.connect(base)) as connexion, connexion:
        assert connexion.execute("SELECT statut FROM recommandations").fetchone() == ("en_attente",)
    vus = []
    agent.echanger(base, "s1", "Et ensuite ?", lambda m: vus.append(m) or {"role": "assistant", "content": "x"}, etat_derive)
    assert any(message.get("role") == "tool" for message in vus[0])  # historique réinjecté


def test_executer_outil_valide_les_arguments():
    with pytest.raises(ValueError):
        agent.executer_outil("consulter_etat", {"minute": "2019-03-06T14:03:30"})
    with pytest.raises(ValueError):
        agent.executer_outil("consulter_etat", {"minute": MINUTE, "autre": 1})
    with pytest.raises(ValueError):
        agent.executer_outil("consulter_etat", [MINUTE])


def test_executer_outil_lit_gold_sur_la_periode_de_test(monkeypatch):
    debut = datetime(2019, 3, 6, 14, 1)
    lignes = [(debut + timedelta(minutes=i), 2.5) for i in range(5)]
    monkeypatch.setattr(agent, "lire_gold", lambda avec_reevaluation=False: lignes)
    etat = agent.executer_outil("consulter_etat", {"minute": MINUTE})
    assert etat["action_operateur"] == "examiner_scenario_simule" and "simulation" not in etat
    assert "simulation" in agent.executer_outil("comparer_reglages", {"minute": MINUTE})
    hors = agent.executer_outil("consulter_etat", {"minute": "2019-03-06T12:00"})
    assert hors["action_operateur"] == "abstention"


def test_outil_documentation():
    resultat = agent.executer_outil("rechercher_documentation", {"requete": "RMSE forêt aléatoire"})
    assert resultat["passages"]
    assert "Documentation" in agent.presenter_resultat("rechercher_documentation", resultat)
    vide = agent.executer_outil("rechercher_documentation", {"requete": "zzzz"})
    assert vide["decision"] == "abstention"


def test_presentation_reevaluation():
    texte = agent.presenter_resultat("consulter_reevaluation", {"reevaluation": {
        "decision": "rejet", "modele_retenu": "foret_initiale", "raisons": ["MAE pire."], "mlflow_run_id": "abc"}})
    assert "**rejet**" in texte and "`abc`" in texte
    assert "Aucun verdict" in agent.presenter_resultat("consulter_reevaluation", {"reevaluation": None})


def test_cli_validation_operateur(tmp_path, monkeypatch, capsys):
    base = tmp_path / "m.sqlite3"
    with closing(sqlite3.connect(base)) as connexion, connexion:
        from garde_fous import enregistrer_recommandation
        enregistrer_recommandation(connexion, "s", MINUTE, {"variation": -2})
    journal = tmp_path / "j.jsonl"
    monkeypatch.setattr("sys.argv", ["agent", "--memoire", str(base), "--journal", str(journal),
                                     "--valider", "1", "--decision", "refuser", "--operateur", "Ilyass"])
    agent.main()
    assert "refusee par Ilyass" in capsys.readouterr().out
    assert '"evenement": "validation"' in journal.read_text(encoding="utf-8")


def test_minute_inventee_par_le_llm_refusee():
    vus = []
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("consulter_etat", {"minute": MINUTE})]},
        {"role": "assistant", "content": "fin"},
    )
    tour = agent.traiter("Explique la dérive.", [], llm, lambda n, a: vus.append(n) or etat_derive(n, a))
    assert vus == []
    assert "Minute non donnée" in tour[-1]["content"]


def test_minute_reprise_d_un_tour_precedent_acceptee():
    historique = [{"role": "user", "content": "Etat à 2019-03-06T14:03 ?"}, {"role": "assistant", "content": "ok"}]
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("comparer_reglages", {"minute": MINUTE})]},
        {"role": "assistant", "content": "fin"},
    )
    tour = agent.traiter("Pour cette même minute, compare les réglages.", historique, llm, etat_derive)
    assert "Variation -2" in tour[-1]["content"]


def test_regles_de_secours_si_le_llm_ne_choisit_aucun_outil():
    vus = []
    llm = llm_scripte({"role": "assistant", "content": "Réponse de mémoire, sans outil."})
    tour = agent.traiter("Simule les niveaux de réglage pour 2019-03-06T14:04.", [], llm,
                         lambda n, a: vus.append((n, a)) or etat_derive(n, a))
    assert vus == [("comparer_reglages", {"minute": "2019-03-06T14:04"})]
    assert "Variation" in tour[-1]["content"]


@pytest.mark.parametrize("question", [
    "Explique la dérive le 7 mars 2019 à 14 h 03.",
    "Explique la dérive le 07/03/2019 à 14 h 03.",
    "Explique la dérive le 2019-03-07 à 14 h 03.",
])
def test_date_explicite_conservee(question):
    assert agent.extraire_minute(question) == "2019-03-07T14:03"
    assert agent.choisir_outils(question) == [("consulter_etat", {"minute": "2019-03-07T14:03"})]
    historique = [{"role": "user", "content": "État à 2019-03-06T14:03 ?"}]
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("consulter_etat", {"minute": MINUTE})]},
        {"role": "assistant", "content": "fin"},
    )
    tour = agent.traiter(question, historique, llm, etat_derive)
    assert "Minute non donnée" in tour[-1]["content"]


@pytest.mark.parametrize("secours", ["indisponible", "sans_outil"])
def test_regles_retrouvent_la_minute_de_la_conversation(secours):
    historique = [{"role": "user", "content": "État à 2019-03-06T14:03 ?"}]

    def llm(_):
        if secours == "indisponible":
            raise URLError("connexion refusée")
        return {"role": "assistant", "content": "sans outil"}

    tour = agent.traiter("Pour cette même minute, compare les réglages.", historique, llm, etat_derive)
    assert "Variation -2" in tour[-1]["content"]
    assert MINUTE in tour[-1]["content"]


@pytest.mark.parametrize("arguments", ["null", "[]", "false", "{"])
def test_arguments_llm_invalides_rendus_sans_exception(arguments):
    outil = appel("consulter_reevaluation", {})
    outil["function"]["arguments"] = arguments
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [outil]},
        {"role": "assistant", "content": "fin"},
    )

    def executer(*_):
        raise AssertionError("Des arguments invalides ne doivent pas atteindre l’outil")

    tour = agent.traiter("Consulte MLflow.", [], llm, executer)
    assert "Arguments JSON invalides" in tour[-1]["content"] or "objet JSON" in tour[-1]["content"]


def test_panne_de_la_base_rendue_lisible_sans_arret():
    from detecter_derive import DonneesIndisponibles

    def panne(nom, arguments):
        raise DonneesIndisponibles("Base Gold PostgreSQL indisponible (test).")
    llm = llm_scripte(
        {"role": "assistant", "tool_calls": [appel("consulter_etat", {"minute": MINUTE})]},
        {"role": "assistant", "content": "fin"},
    )
    tour = agent.traiter("Etat à 2019-03-06T14:03 ?", [], llm, panne)
    assert "PostgreSQL indisponible" in tour[-1]["content"]
    assert "PostgreSQL indisponible" in agent.mode_degrade("Etat à 2019-03-06T14:03 ?", panne)
