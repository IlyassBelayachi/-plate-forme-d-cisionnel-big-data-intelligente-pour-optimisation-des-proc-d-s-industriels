"""Console opérateur Streamlit de l’agent Projet 37.

Lancement : streamlit run src/serving/interface_agent.py  (service « interface » sur http://localhost:8501)
Style inspiré des écrans de conduite ISA-101 : fond gris neutre, la couleur est réservée aux écarts.
"""

from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.request import urlopen
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from agent_procede import RACINE, RAPPORT, appeler_llm, echanger  # noqa: E402
from detecter_derive import detecter, lire_gold, parametres_detecteur  # noqa: E402
from garde_fous import Journal, lire_journal, recommandations_detaillees, valider_recommandation  # noqa: E402

URL = os.environ.get("AGENT_LLM_URL", "http://ollama:11434/v1")
MODELE = os.environ.get("AGENT_LLM_MODEL", "agent-procede")
MEMOIRE = Path(os.environ.get("AGENT_MEMOIRE", RACINE / "data" / "agent" / "memoire.sqlite3"))
JOURNAL = Path(os.environ.get("AGENT_JOURNAL", RACINE / "data" / "agent" / "journal.jsonl"))

GRIS_FOND, PANNEAU, ENCRE, GRIS = "#D8DBD8", "#EEF0EE", "#1F2629", "#5B656A"
TRAIT, ACTION, DERIVE, A_CONFIRMER, REFUS = "#B4BAB7", "#2E5E7E", "#C7870A", "#E3BE6A", "#A8322A"
PERSISTANT = "#8C6D2F"  # écart durable sous le seuil : ambre éteint, distinct de la dérive

STYLE = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600&family=Barlow+Condensed:wght@500;600&display=swap');
.stApp, .stApp p, .stApp li, .stApp label, .stApp button, .stApp input, .stApp textarea, .stApp div[data-testid="stMarkdownContainer"] {{ font-family: 'Barlow', system-ui, sans-serif; }}
.stApp {{ background: {GRIS_FOND}; color: {ENCRE}; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 1.6rem; max-width: 1280px; }}
h1, h2, h3, .stApp h1, .stApp h2, .stApp h3 {{ font-family: 'Barlow Condensed', 'Barlow', sans-serif !important; font-weight: 600; color: {ENCRE}; letter-spacing: 0.01em; }}
h1 {{ font-size: 2.1rem; margin-bottom: 0; }}
h3 {{ font-size: 1.25rem; margin: 0 0 .4rem 0; }}
.sous-titre {{ color: {GRIS}; font-size: .98rem; margin-top: .1rem; }}
.etat-llm {{ display: inline-block; padding: .3rem .7rem; border: 1px solid {TRAIT}; background: {PANNEAU};
            border-radius: 2px; font-size: .92rem; }}
.etat-llm.ko {{ border-color: {REFUS}; color: {REFUS}; }}
.pastille {{ display: inline-block; width: .6rem; height: .6rem; border-radius: 50%; margin-right: .45rem; background: {ACTION}; }}
.etat-llm.ko .pastille {{ background: {REFUS}; }}
div[class*="st-key-panneau"] {{ background: {PANNEAU}; border: 1px solid {TRAIT}; border-radius: 2px; padding: 1rem 1.1rem; }}
div[data-testid="stChatMessage"] h3 {{ font-size: 1.05rem; margin-top: .6rem; }}
div[data-testid="stChatMessage"] {{ background: transparent; }}
.chiffre {{ font-family: 'Barlow Condensed', sans-serif; font-size: 2.6rem; font-weight: 600; line-height: 1;
           font-variant-numeric: tabular-nums; }}
.chiffre.derive {{ color: {DERIVE}; }}
.legende {{ color: {GRIS}; font-size: .9rem; }}
.reco {{ border-left: 4px solid {DERIVE}; padding: .35rem .7rem; margin: .5rem 0; background: #F7F2E6; }}
.reco.acceptee {{ border-left-color: {ACTION}; background: transparent; }}
.reco.refusee {{ border-left-color: {GRIS}; background: transparent; color: {GRIS}; }}
.journal {{ font-size: .88rem; color: {GRIS}; font-variant-numeric: tabular-nums; margin: .15rem 0; }}
.journal b {{ color: {ENCRE}; font-weight: 500; }}
.journal.refus b {{ color: {REFUS}; }}
.stButton > button {{ border-radius: 2px; border: 1px solid {ACTION}; color: {ACTION}; background: {PANNEAU}; font-weight: 500; }}
.stButton > button:hover {{ background: {ACTION}; color: white; border-color: {ACTION}; }}
.stButton > button:focus-visible {{ outline: 3px solid {DERIVE}; outline-offset: 2px; }}
</style>
"""

LIBELLES = {
    "question": "Question", "reponse": "Réponse", "appel_outil": "Outil", "refus": "Refus",
    "argument_refuse": "Argument refusé", "llm_indisponible": "LLM indisponible",
    "recommandation_en_attente": "Proposition", "validation": "Décision opérateur",
}
EXEMPLES = [
    "Explique la dérive du 6 mars 2019 à 14 h 03.",
    "Compare les réglages simulés pour 2019-03-06T14:05.",
    "Quelle est la dernière décision de réévaluation MLflow ?",
    "Comment le seuil de dérive a-t-il été calibré ?",
]


def statut_llm(url=URL, modele=MODELE):
    """True si le serveur répond et connaît le modèle."""
    try:
        with urlopen(url.rstrip("/") + "/models", timeout=2) as reponse:
            modeles = {m.get("id", "").split(":")[0] for m in json.load(reponse).get("data", [])}
        return modele.split(":")[0] in modeles
    except (OSError, ValueError):
        return False


def preparer_tendance():
    """Écart par minute sur la période analysée par l’agent, avec le statut du détecteur."""
    with RAPPORT.open(encoding="utf-8") as fichier:
        calibration = json.load(fichier)
    debut = datetime.fromisoformat(calibration["test"]["debut"])
    fin = datetime.fromisoformat(calibration["test"]["fin"])
    lignes = [(m, e) for m, e in lire_gold() if debut <= m <= fin]
    resultats = list(detecter(lignes, **parametres_detecteur(calibration)))
    tableau = pd.DataFrame(resultats)
    tableau["minute"] = pd.to_datetime(tableau["minute"])
    return tableau, calibration


def graphique(tableau, seuil):
    base = alt.Chart(tableau).encode(
        x=alt.X("minute:T", title=None, axis=alt.Axis(format="%H:%M", labelColor=GRIS, tickColor=TRAIT, domainColor=TRAIT, grid=False)),
    )
    bande = alt.Chart(pd.DataFrame({"seuil": [-seuil, seuil]})).mark_rule(
        color=DERIVE, strokeDash=[5, 4], strokeWidth=1.2).encode(y="seuil:Q")
    ligne = base.mark_line(color=GRIS, strokeWidth=1.4).encode(
        y=alt.Y("ecart_consigne_moy:Q", title="Écart à la consigne",
                axis=alt.Axis(labelColor=GRIS, titleColor=GRIS, gridColor="#E2E5E2", domainColor=TRAIT)))
    choix = alt.selection_point(name="minute_choisie", fields=["minute"], on="click", nearest=True)
    points = base.mark_circle(size=70, opacity=1).encode(
        y="ecart_consigne_moy:Q",
        color=alt.Color("statut:N", scale=alt.Scale(
            domain=["stable", "ecart_persistant", "ecart_a_confirmer", "derive", "indisponible"],
            range=[GRIS, PERSISTANT, A_CONFIRMER, DERIVE, TRAIT]), legend=None),
        size=alt.condition(choix, alt.value(160), alt.value(55)),
        tooltip=[alt.Tooltip("minute:T", format="%H:%M", title="Minute"),
                 alt.Tooltip("ecart_consigne_moy:Q", format="+.3f", title="Écart"),
                 alt.Tooltip("statut:N", title="Statut")],
    ).add_params(choix)
    return (bande + ligne + points).properties(height=230, background=PANNEAU).configure_view(stroke=None)


def poser(question):
    st.session_state.messages.append({"role": "user", "content": question})
    with st.spinner("L’agent consulte les données…"):
        try:
            reponse = echanger(MEMOIRE, st.session_state.session, question,
                               lambda m: appeler_llm(m, URL, MODELE, os.environ.get("AGENT_LLM_KEY")),
                               journal=Journal(JOURNAL))
        except Exception as erreur:  # l’interface reste utilisable et montre la cause
            reponse = f"L’agent n’a pas pu répondre : {erreur}"
    st.session_state.messages.append({"role": "assistant", "content": reponse})


def entete():
    gauche, droite = st.columns([3, 1.3])
    with gauche:
        st.markdown("# Agent d’optimisation du procédé")
        st.markdown('<div class="sous-titre">Cible S1-M4, run du 6 mars 2019. Les réglages proposés sont simulés '
                    "et ne s’appliquent qu’après décision d’un opérateur.</div>", unsafe_allow_html=True)
    with droite:
        if statut_llm():
            st.markdown(f'<div class="etat-llm"><span class="pastille"></span>LLM {MODELE} connecté</div>',
                        unsafe_allow_html=True)
        else:
            st.markdown('<div class="etat-llm ko"><span class="pastille"></span>LLM injoignable : '
                        "réponses en mode dégradé</div>", unsafe_allow_html=True)


def bloc_tendance():
    with st.container(key="panneau_tendance"):
        try:
            tableau, calibration = preparer_tendance()
        except Exception as erreur:
            st.markdown("### Écart de S1-M4 à sa consigne")
            st.warning(f"Données Gold indisponibles ({type(erreur).__name__}). Lancer le DAG Airflow puis recharger la page.")
            return
        seuil = calibration["seuil"]
        derive = tableau[tableau["statut"] == "derive"]
        chiffres, courbe = st.columns([1.15, 4])
        with chiffres:
            st.markdown("### Écart à la consigne")
            st.markdown(f'<div class="chiffre derive">{len(derive)} min</div>'
                        '<div class="legende">en dérive sur la période analysée</div>', unsafe_allow_html=True)
            st.markdown(f'<p class="legende">Seuil ±{seuil:.3f}, alerte après {calibration["duree_minimale_minutes"]} '
                        "minutes du même signe. Cliquez sur une minute pour l’examiner.</p>", unsafe_allow_html=True)
            if calibration.get("seuil_persistant") is not None:
                persistantes = int((tableau["statut"] == "ecart_persistant").sum())
                st.markdown(f'<p class="legende">{persistantes} min d’écart persistant : sous le seuil, mais moyenne '
                            f'sur {calibration.get("fenetre_persistance_minutes", 10)} min au-delà de '
                            f'±{calibration["seuil_persistant"]:.3f}.</p>', unsafe_allow_html=True)
        with courbe:
            evenement = st.altair_chart(graphique(tableau, seuil), use_container_width=True,
                                        on_select="rerun", key="tendance")
        choisie = (evenement or {}).get("selection", {}).get("minute_choisie") if evenement else None
        if choisie:
            minute = pd.to_datetime(choisie[0]["minute"], unit="ms").strftime("%Y-%m-%dT%H:%M")
            a, b, _ = st.columns([1.2, 1.4, 3])
            if a.button(f"Expliquer {minute[11:]}"):
                poser(f"Explique l’état du procédé à {minute}.")
                st.rerun()
            if b.button(f"Comparer les réglages à {minute[11:]}"):
                poser(f"Compare les réglages simulés pour {minute}.")
                st.rerun()


def bloc_conversation():
    with st.container(key="panneau_conversation"):
        st.markdown("### Conversation")
        if not st.session_state.messages:
            st.markdown('<p class="legende">Posez une question sur une minute du run, les réglages simulés, '
                        "le modèle ou la qualité des données.</p>", unsafe_allow_html=True)
            colonnes = st.columns(2)
            for indice, exemple in enumerate(EXEMPLES):
                if colonnes[indice % 2].button(exemple, key=f"exemple{indice}"):
                    poser(exemple)
                    st.rerun()
        for message in st.session_state.messages:
            auteur = "user" if message["role"] == "user" else "assistant"
            icone = ":material/person:" if auteur == "user" else ":material/precision_manufacturing:"
            with st.chat_message(auteur, avatar=icone):
                st.markdown(message["content"])


def bloc_validation():
    with st.container(key="panneau_validation"):
        st.markdown("### Propositions à valider")
        operateur = st.text_input("Votre nom (obligatoire pour décider)", key="operateur")
        with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
            recommandations = recommandations_detaillees(connexion)
        if not recommandations:
            st.markdown('<p class="legende">Aucune proposition. Demandez une comparaison de réglages '
                        "sur une minute en dérive.</p>", unsafe_allow_html=True)
        for reco in recommandations[:6]:
            variation = reco["proposition"].get("variation_consigne_alimentation", "?")
            texte = f"Proposition {reco['id']} : variation {variation:+d} pas simulés à {reco['minute'][11:16]}" \
                if isinstance(variation, int) else f"Proposition {reco['id']} à {reco['minute'][11:16]}"
            if reco["statut"] != "en_attente":
                decision = "acceptée" if reco["statut"] == "acceptee" else "refusée"
                st.markdown(f'<div class="reco {reco["statut"]}">{texte}<br>'
                            f'<span class="legende">{decision} par {reco["operateur"]}</span></div>', unsafe_allow_html=True)
                continue
            st.markdown(f'<div class="reco">{texte}<br><span class="legende">en attente de décision</span></div>',
                        unsafe_allow_html=True)
            accepter, refuser = st.columns(2)
            for colonne, decision, libelle in ((accepter, "accepter", "Accepter"), (refuser, "refuser", "Refuser")):
                if colonne.button(libelle, key=f"{decision}{reco['id']}", disabled=not operateur.strip()):
                    with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
                        statut = valider_recommandation(connexion, reco["id"], decision, operateur)
                    Journal(JOURNAL).ecrire("validation", id=reco["id"], statut=statut, operateur=operateur)
                    st.rerun()


def bloc_journal():
    with st.container(key="panneau_journal"):
        st.markdown("### Journal des actions")
        evenements = lire_journal(JOURNAL)
        if not evenements:
            st.markdown('<p class="legende">Chaque question, appel d’outil, refus et décision apparaîtra ici.</p>',
                        unsafe_allow_html=True)
        for evenement in evenements:
            heure = evenement.get("horodatage", "")[11:19]
            nom = evenement.get("evenement", "")
            detail = evenement.get("outil") or evenement.get("motif") or evenement.get("statut") or ""
            classe = "journal refus" if nom in {"refus", "argument_refuse", "llm_indisponible"} else "journal"
            st.markdown(f'<div class="{classe}">{heure} <b>{LIBELLES.get(nom, nom)}</b> {detail}</div>',
                        unsafe_allow_html=True)


def main():
    st.set_page_config(page_title="Agent procédé S1-M4", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    MEMOIRE.parent.mkdir(parents=True, exist_ok=True)
    st.session_state.setdefault("session", f"interface-{uuid.uuid4().hex[:8]}")
    st.session_state.setdefault("messages", [])

    entete()
    bloc_tendance()
    gauche, droite = st.columns([1.9, 1])
    with gauche:
        bloc_conversation()
        question = st.chat_input("Votre question à l’agent")
        if question:
            poser(question)
            st.rerun()
    with droite:
        bloc_validation()
        bloc_journal()


main()
