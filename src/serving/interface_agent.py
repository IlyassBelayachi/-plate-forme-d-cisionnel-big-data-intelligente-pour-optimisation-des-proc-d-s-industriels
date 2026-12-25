"""Console opérateur Streamlit de l’agent Projet 37 (application multi-pages).

Lancement : streamlit run src/serving/interface_agent.py  (service « interface » sur http://localhost:8501)
Style inspiré des écrans de conduite ISA-101 : fond gris neutre, la couleur est réservée aux écarts.
Aucune ressource Internet : polices servies depuis src/serving/static/polices, chiffres lus dans docs/ml.
"""

from contextlib import closing
from datetime import datetime
import html
import json
from math import sqrt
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
DOSSIER_ML = RACINE / "docs" / "ml"

# Palette ISA-101 : gris neutres pour le normal, couleur seulement pour ce qui demande l’attention.
ACIER, PANNEAU, ARDOISE, ENCRE, GRIS, TRAIT = "#C9CED1", "#F4F6F6", "#22303A", "#1B2328", "#56626A", "#B3BBBF"
ACTION, DERIVE, A_CONFIRMER, PERSISTANT, REFUS, NORMAL, VERT = (
    "#1F5A7A", "#D18B00", "#E6C46B", "#8C6D2F", "#A8322A", "#8E989E", "#4F8A5F")

STATUTS = {
    "stable": ("Stable", NORMAL),
    "ecart_persistant": ("Écart persistant", PERSISTANT),
    "ecart_a_confirmer": ("Écart à confirmer", A_CONFIRMER),
    "derive": ("Dérive", DERIVE),
    "indisponible": ("Donnée absente", "#DADFE1"),
}
LIBELLES = {
    "question": "Question", "reponse": "Réponse", "appel_outil": "Appel d’outil", "refus": "Refus",
    "argument_refuse": "Argument refusé", "llm_indisponible": "LLM indisponible",
    "recommandation_en_attente": "Proposition", "validation": "Décision opérateur",
}
OUTILS = {
    "consulter_etat": "État du procédé", "comparer_reglages": "Réglages simulés",
    "consulter_reevaluation": "Réévaluation MLflow", "rechercher_documentation": "Documentation",
}
EXEMPLES = [
    "Explique la dérive du 6 mars 2019 à 14 h 03.",
    "Compare les réglages simulés pour 2019-03-06T14:05.",
    "Quelle est la dernière décision de réévaluation MLflow ?",
    "Comment le seuil de dérive a-t-il été calibré ?",
]

STYLE = f"""
<style>
/* Toute la largeur, marges régulières */
.block-container {{ max-width: none; padding: 5.2rem 2.4rem 3rem; }}
@media (max-width: 760px) {{ .block-container {{ padding: 4.6rem .9rem 2rem; }} }}

/* Barre de navigation : aplat ardoise, liens clairs */
header[data-testid="stHeader"] {{ background: {ARDOISE}; box-shadow: 0 2px 0 rgba(0,0,0,.08); }}
header[data-testid="stHeader"] a, header[data-testid="stHeader"] span, header[data-testid="stHeader"] p {{ color: #DCE4E8 !important; }}
header[data-testid="stHeader"] button svg {{ fill: #DCE4E8; color: #DCE4E8; }}

/* En-tête de page */
.titre-page {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: .8rem 2rem;
              margin: .2rem 0 1.1rem; }}
.titre-page h1 {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 2rem; margin: 0; padding: 0;
                 line-height: 1.1; color: {ENCRE}; }}
.titre-page p {{ color: {GRIS}; margin: .25rem 0 0; font-size: 1rem; max-width: 75ch; }}
.voyants {{ display: flex; flex-wrap: wrap; gap: .45rem; }}
.voyant {{ display: inline-flex; align-items: center; gap: .45rem; background: {PANNEAU}; border: 1px solid {TRAIT};
          border-radius: 999px; padding: .28rem .8rem .28rem .6rem; font-size: .9rem; color: {ENCRE}; white-space: nowrap; }}
.voyant i {{ width: .62rem; height: .62rem; border-radius: 50%; background: {VERT}; box-shadow: 0 0 0 3px rgba(79,138,95,.2); }}
.voyant.ko i {{ background: {REFUS}; box-shadow: 0 0 0 3px rgba(168,50,42,.22); }}
.voyant.attente i {{ background: {DERIVE}; box-shadow: 0 0 0 3px rgba(209,139,0,.25); }}
.voyant.eteint i {{ background: {NORMAL}; box-shadow: none; }}

/* Panneaux : coins arrondis, relief léger */
div[class*="st-key-panneau"] {{ background: {PANNEAU}; border-radius: 14px; padding: 1.1rem 1.3rem 1.2rem;
    box-shadow: 0 0 0 1px rgba(27,35,40,.10), 0 1px 2px -1px rgba(27,35,40,.12), 0 8px 20px -12px rgba(27,35,40,.35); }}
div[class*="st-key-panneau"] h3 {{ font-size: 1.22rem; margin: 0 0 .2rem; padding: 0; }}
.legende {{ color: {GRIS}; font-size: .92rem; line-height: 1.45; margin: 0; }}
.legende-statuts {{ display: flex; flex-wrap: wrap; gap: .3rem 1.1rem; color: {GRIS}; font-size: .88rem; margin: .35rem 0 .2rem; }}
.legende-statuts span::before {{ content: ""; display: inline-block; width: .75rem; height: .75rem; border-radius: 3px;
                                 margin-right: .35rem; vertical-align: -1px; background: var(--c); }}

/* Indicateurs */
.indicateur {{ position: relative; overflow: hidden; background: {PANNEAU}; border-radius: 14px; padding: 1.05rem 1.25rem 1.05rem;
              box-shadow: 0 0 0 1px rgba(27,35,40,.10), 0 1px 2px -1px rgba(27,35,40,.12), 0 8px 20px -12px rgba(27,35,40,.35);
              height: 100%; animation: entree .4s ease both; }}
.indicateur::before {{ content: ""; position: absolute; inset: 0 0 auto 0; height: 4px; background: var(--c, {NORMAL}); }}
div[data-testid="stColumn"]:nth-child(2) .indicateur {{ animation-delay: .05s; }}
div[data-testid="stColumn"]:nth-child(3) .indicateur {{ animation-delay: .1s; }}
div[data-testid="stColumn"]:nth-child(4) .indicateur {{ animation-delay: .15s; }}
.indicateur .nom {{ color: {GRIS}; font-size: .95rem; }}
.indicateur .valeur {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 2.5rem; line-height: 1.05;
                      color: {ENCRE}; font-variant-numeric: tabular-nums; margin-top: .25rem; }}
.indicateur .detail {{ color: {GRIS}; font-size: .88rem; margin-top: .2rem; }}

/* Fiche minute */
.fiche-heure {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.2rem; color: {GRIS}; }}
.fiche-valeur {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 4rem; line-height: 1;
                font-variant-numeric: tabular-nums; color: {ENCRE}; margin: .2rem 0 .45rem; }}
.pastille-statut {{ display: inline-block; padding: .22rem .7rem; border-radius: 999px; font-weight: 600; font-size: .92rem;
                   background: var(--c); color: var(--t); }}
.fiche-detail {{ color: {GRIS}; font-size: .95rem; margin: .7rem 0 .2rem; line-height: 1.5; }}
.mesures {{ display: grid; grid-template-columns: auto 1fr; gap: .35rem 1.2rem; margin-top: .9rem; font-size: .95rem; }}
.mesures dt {{ color: {GRIS}; }}
.mesures dd {{ margin: 0; font-variant-numeric: tabular-nums; color: {ENCRE}; font-weight: 500; }}

/* Conversation */
div[data-testid="stChatMessage"] {{ background: transparent; padding: .55rem 0; }}
div[data-testid="stChatMessage"] h3 {{ font-size: 1.05rem; margin-top: .5rem; }}
.trace {{ display: flex; flex-wrap: wrap; gap: .35rem; margin-top: .5rem; }}
.trace span {{ font-size: .82rem; color: {ACTION}; border: 1px solid #9DB6C4; border-radius: 999px; padding: .08rem .6rem;
              background: #E6EEF2; font-variant-numeric: tabular-nums; }}
.trace span.refus {{ color: {REFUS}; border-color: #D9A7A2; background: #F6E9E7; }}
.trace span.degrade {{ color: {PERSISTANT}; border-color: #CDB98F; background: #F4EEDF; }}

/* Propositions */
.reco {{ border: 1px solid #E2CE9C; border-left: 5px solid {DERIVE}; border-radius: 10px; padding: .7rem 1rem;
        margin: .2rem 0 .5rem; background: #F8F1E0; }}
.reco.acceptee {{ border-color: #B8CCD8; border-left-color: {ACTION}; background: {PANNEAU}; }}
.reco.refusee {{ border-color: #CDD3D6; border-left-color: {NORMAL}; background: {PANNEAU}; color: {GRIS}; }}
.reco b {{ font-weight: 600; }}

/* Journal */
.journal {{ display: grid; grid-template-columns: 5rem 9.5rem 1fr; gap: .6rem; font-size: .92rem; color: {GRIS};
           font-variant-numeric: tabular-nums; padding: .42rem .2rem; border-bottom: 1px solid #DDE1E3; }}
.journal b {{ color: {ENCRE}; font-weight: 500; }}
.journal.refus b {{ color: {REFUS}; }}

/* Boutons */
.stButton > button {{ border-radius: 8px; border: 1px solid {ACTION}; color: {ACTION}; background: {PANNEAU};
    font-weight: 500; transition: background-color .15s ease, color .15s ease, transform .1s ease; }}
.stButton > button:hover {{ background: {ACTION}; color: #FFFFFF; border-color: {ACTION}; }}
.stButton > button:active {{ transform: scale(.97); }}
.stButton > button:focus-visible {{ outline: 3px solid {DERIVE}; outline-offset: 2px; }}
.stButton > button[kind="primary"] {{ background: {ACTION}; color: #FFFFFF; }}
.stButton > button[kind="primary"]:hover {{ background: #174861; }}
div[class*="st-key-exemple"] .stButton > button {{ border-color: {TRAIT}; color: {ENCRE}; justify-content: flex-start;
    text-align: left; font-weight: 400; min-height: 3rem; }}
div[class*="st-key-exemple"] .stButton > button p {{ white-space: normal; text-align: left; }}
div[class*="st-key-exemple"] .stButton > button:hover {{ color: #FFFFFF; }}

/* Zone de question */
div[data-testid="stChatInput"] > div {{ border-radius: 14px; border-color: #AEB8BD; background: #FFFFFF;
    box-shadow: 0 1px 2px rgba(27,35,40,.08); transition: border-color .15s ease, box-shadow .15s ease; }}
div[data-testid="stChatInput"] > div:focus-within {{ border-color: {ACTION}; box-shadow: 0 0 0 3px rgba(31,90,122,.18); }}
div[data-testid="stChatInput"] button {{ border-radius: 10px; background: {ACTION}; color: #FFFFFF; }}

/* Outils et compteurs */
.outil {{ display: grid; gap: .1rem; padding: .55rem 0; border-bottom: 1px solid #DDE1E3; font-size: .93rem; }}
.outil b {{ font-weight: 600; color: {ENCRE}; }} .outil span {{ color: {GRIS}; }}
.compteur {{ border-radius: 10px; background: #FFFFFF; box-shadow: 0 0 0 1px rgba(27,35,40,.08); padding: .6rem .7rem;
            color: {GRIS}; font-size: .88rem; border-left: 4px solid var(--c); }}
.compteur span {{ display: block; font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.9rem;
                 color: {ENCRE}; line-height: 1.1; }}

/* Mouvements : une entrée de page, la réponse qui arrive, le voyant d’attente */
@keyframes entree {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}
@keyframes pulsation {{ 0%, 100% {{ box-shadow: 0 0 0 3px rgba(209,139,0,.25); }} 50% {{ box-shadow: 0 0 0 6px rgba(209,139,0,.08); }} }}
.titre-page {{ animation: entree .35s ease both; }}
div[data-testid="stChatMessage"]:last-of-type {{ animation: entree .3s ease both; }}
.voyant.attente i {{ animation: pulsation 2.4s ease-in-out infinite; }}
@media (prefers-reduced-motion: reduce) {{
  .titre-page, .indicateur, div[data-testid="stChatMessage"]:last-of-type, .voyant.attente i {{ animation: none; }}
  .stButton > button, div[data-testid="stChatInput"] > div {{ transition: none; }}
}}
</style>
"""


# ----------------------------------------------------------------------------- données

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
    tableau = pd.DataFrame(list(detecter(lignes, **parametres_detecteur(calibration))))
    tableau["minute"] = pd.to_datetime(tableau["minute"])
    # Clé texte pour la sélection : évite tout décalage de fuseau entre Python et le navigateur.
    tableau["heure"] = tableau["minute"].dt.strftime("%H:%M")
    tableau["libelle"] = tableau["statut"].map(lambda s: STATUTS.get(s, (s, ""))[0])
    tableau["ecart_txt"] = tableau["ecart_consigne_moy"].map(lambda v: nombre(v, signe=True))
    return tableau, calibration


def charger_donnees():
    try:
        return preparer_tendance()
    except Exception as erreur:  # base arrêtée, export absent : la page reste utilisable
        st.session_state.erreur_gold = type(erreur).__name__
        return None


def lire_json(nom):
    chemin = DOSSIER_ML / nom
    if not chemin.exists():
        return None
    with chemin.open(encoding="utf-8") as fichier:
        return json.load(fichier)


def recommandations():
    with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
        return recommandations_detaillees(connexion)


def journal_recent(limite):
    """Derniers événements du journal ; une ligne qui n’est pas un objet JSON est ignorée."""
    return [e for e in lire_journal(JOURNAL, limite=limite) if isinstance(e, dict)]


def lire_nouveaux_evenements(depuis):
    """Événements du journal écrits après la ligne `depuis` (trace des outils appelés pour une question)."""
    if not JOURNAL.exists():
        return [], 0
    with JOURNAL.open(encoding="utf-8") as fichier:
        lignes = fichier.readlines()
    evenements = []
    for ligne in lignes[depuis:]:
        try:
            evenement = json.loads(ligne)
        except ValueError:
            continue
        if isinstance(evenement, dict):
            evenements.append(evenement)
    return evenements, len(lignes)


def poser(question):
    st.session_state.messages.append({"role": "user", "content": question})
    _, debut = lire_nouveaux_evenements(0)
    with st.spinner("L’agent consulte les données…"):
        try:
            reponse = echanger(MEMOIRE, st.session_state.session, question,
                               lambda m: appeler_llm(m, URL, MODELE, os.environ.get("AGENT_LLM_KEY")),
                               journal=Journal(JOURNAL))
        except Exception as erreur:  # l’interface reste utilisable et montre la cause
            reponse = f"L’agent n’a pas pu répondre : {erreur}"
    evenements, _ = lire_nouveaux_evenements(debut)
    st.session_state.messages.append({"role": "assistant", "content": reponse, "trace": evenements})


def wilson(succes, total, z=1.96):
    """Intervalle de confiance de Wilson d’une proportion."""
    if not total:
        return 0.0, 0.0
    p = succes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    marge = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - marge), min(1.0, centre + marge)


def pourcent(valeur, decimales=1):
    return f"{valeur * 100:.{decimales}f} %".replace(".", ",")


def nombre(valeur, decimales=3, signe=False):
    """Nombre à la française (virgule décimale) ; « n.d. » si la valeur manque."""
    if valeur is None or pd.isna(valeur):
        return "n.d."
    return f"{valeur:{'+' if signe else ''}.{decimales}f}".replace(".", ",").replace("-", "−")


# ----------------------------------------------------------------------------- composants

def entete_page(titre, sous_titre):
    llm_ok = st.session_state.llm_ok
    gold_ok = st.session_state.donnees is not None
    en_attente = st.session_state.en_attente
    voyants = [
        ("" if llm_ok else "ko", f"LLM {MODELE} connecté" if llm_ok else "LLM injoignable : mode dégradé"),
        ("" if gold_ok else "ko", "Base Gold en ligne" if gold_ok else "Base Gold hors ligne"),
        ("attente" if en_attente else "eteint",
         f"{en_attente} proposition{'s' if en_attente > 1 else ''} à valider" if en_attente
         else "Aucune proposition en attente"),
    ]
    rendu = "".join(f'<span class="voyant {c}"><i></i>{html.escape(t)}</span>' for c, t in voyants)
    st.markdown(f'<div class="titre-page"><div><h1>{html.escape(titre)}</h1><p>{html.escape(sous_titre)}</p></div>'
                f'<div class="voyants">{rendu}</div></div>', unsafe_allow_html=True)


def indicateur(colonne, nom, valeur, detail, couleur=NORMAL):
    colonne.markdown(f'<div class="indicateur" style="--c:{couleur}"><div class="nom">{html.escape(nom)}</div>'
                     f'<div class="valeur">{html.escape(valeur)}</div><div class="detail">{html.escape(detail)}</div>'
                     "</div>", unsafe_allow_html=True)


def legende_statuts(tableau):
    presents = [s for s in STATUTS if s in set(tableau["statut"])]
    st.markdown('<div class="legende-statuts">' + "".join(
        f'<span style="--c:{STATUTS[s][1]}">{STATUTS[s][0]}</span>' for s in presents) + "</div>",
        unsafe_allow_html=True)


def graphique(tableau, seuil, heure_choisie=None, hauteur=300):
    """Courbe de l’écart, avec en tête une bande d’une case par minute colorée selon le statut (une seule vue)."""
    domaine = list(STATUTS)
    couleurs = alt.Scale(domain=domaine, range=[STATUTS[s][1] for s in domaine])
    valeurs = tableau["ecart_consigne_moy"].dropna()
    bas = min(valeurs.min() if not valeurs.empty else 0, -seuil) - 0.3
    haut = max(valeurs.max() if not valeurs.empty else 0, seuil) + 0.3
    echelle_y = alt.Scale(domain=[bas, haut + (haut - bas) * 0.2], nice=False)  # place réservée à la bande
    debut, fin = tableau["minute"].min(), tableau["minute"].max()
    echelle_x = alt.Scale(domain=[date_vega(debut - pd.Timedelta(seconds=30)), date_vega(fin + pd.Timedelta(seconds=30))])
    pas = 1 if len(tableau) <= 25 else 5
    reperes = [date_vega(m) for m in tableau["minute"] if m.minute % pas == 0]
    x = alt.X("minute:T", title=None, scale=echelle_x,
              axis=alt.Axis(format="%H:%M", labelColor=GRIS, tickColor=TRAIT, domainColor=TRAIT, grid=False,
                            labelFontSize=12, labelOverlap="greedy", values=reperes))
    graduations = [v for v in range(int(bas) - 1, int(haut) + 2) if bas <= v <= haut]
    y = alt.Y("ecart_consigne_moy:Q", title="Écart à la consigne", scale=echelle_y,
              axis=alt.Axis(labelColor=GRIS, titleColor=GRIS, gridColor="#E1E5E7", domainColor=TRAIT,
                            titleFontWeight=500, titleFontSize=12, values=graduations,
                            labelExpr="replace(format(datum.value, 'd'), '-', '−')"))
    infobulle = [alt.Tooltip("heure:N", title="Minute"),
                 alt.Tooltip("ecart_txt:N", title="Écart"),
                 alt.Tooltip("libelle:N", title="Statut")]
    choix = alt.selection_point(name="minute_choisie", fields=["heure"], on="click", clear=False)
    base = alt.Chart(tableau).transform_calculate(
        debut="toDate(datum.minute) - 28000", fin="toDate(datum.minute) + 28000")

    aire = base.mark_area(color=ACTION, opacity=0.07, interpolate="monotone").encode(x=x, y=y, y2=alt.datum(0))
    zero = alt.Chart(pd.DataFrame({"s": [0]})).mark_rule(color=TRAIT).encode(y=alt.Y("s:Q", scale=echelle_y))
    seuils = alt.Chart(pd.DataFrame({"s": [-seuil, seuil]})).mark_rule(
        color=DERIVE, strokeDash=[6, 4], strokeWidth=1.3).encode(y=alt.Y("s:Q", scale=echelle_y))
    ligne = base.mark_line(color="#4B5A62", strokeWidth=1.8, interpolate="monotone").encode(x=x, y=y)
    points = base.mark_circle(opacity=1, size=55, cursor="pointer", stroke=PANNEAU, strokeWidth=1).encode(
        x="minute:T", y=y, color=alt.Color("statut:N", scale=couleurs, legend=None), tooltip=infobulle)
    cases = base.mark_rect(cornerRadius=2, cursor="pointer").encode(
        x=alt.X("debut:T", title=None), x2="fin:T", y=alt.value(4), y2=alt.value(30),
        color=alt.Color("statut:N", scale=couleurs, legend=None), tooltip=infobulle).add_params(choix)
    couches = [aire, zero, seuils, ligne, points, cases]
    if heure_choisie is not None:
        choisie = base.transform_filter(alt.datum.heure == heure_choisie)
        couches += [
            choisie.mark_rule(color=ENCRE, strokeDash=[2, 3]).encode(x="minute:T"),
            choisie.mark_rect(fill=None, stroke=ENCRE, strokeWidth=2.2, cornerRadius=3).encode(
                x=alt.X("debut:T"), x2="fin:T", y=alt.value(1), y2=alt.value(33)),
        ]
    return alt.layer(*couches).properties(height=hauteur, width="container", background="transparent").configure_view(
        stroke=None).configure(font="Barlow")


def date_vega(moment):
    """Date au format Vega-Lite, en heure locale comme les dates du tableau (aucun décalage de fuseau)."""
    return alt.DateTime(year=moment.year, month=moment.month, date=moment.day, hours=moment.hour,
                        minutes=moment.minute, seconds=moment.second)


def selection_graphique(evenement):
    selection = ((evenement or {}).get("selection") or {}).get("minute_choisie") if evenement else None
    return selection[0].get("heure") if selection else None


def arguments_outil(evenement):
    """Arguments d’un appel d’outil journalisé : dictionnaire en mode règles, texte JSON quand ils viennent du LLM."""
    arguments = evenement.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return {}
    return arguments if isinstance(arguments, dict) else {}


def puces_trace(evenements):
    """Outils réellement appelés pour cette réponse, d’après le journal (rien n’est déduit du texte du LLM)."""
    puces = []
    for evenement in evenements:
        if not isinstance(evenement, dict):
            continue
        nom = evenement.get("evenement")
        if nom == "appel_outil":
            minute = arguments_outil(evenement).get("minute")
            texte = OUTILS.get(evenement.get("outil"), evenement.get("outil", "outil"))
            texte += f" {minute[11:16]}" if isinstance(minute, str) and len(minute) >= 16 else ""
            classe = "degrade" if evenement.get("mode") in {"degrade", "secours_regles"} else ""
            puces.append((classe, texte + (" (règles)" if classe else "")))
        elif nom in {"refus", "argument_refuse"}:
            puces.append(("refus", "Refusé par les garde-fous"))
        elif nom == "llm_indisponible":
            puces.append(("degrade", "LLM injoignable : mode dégradé"))
    if not puces:
        return ""
    return '<div class="trace">' + "".join(f'<span class="{c}">{html.escape(t)}</span>' for c, t in puces) + "</div>"


def afficher_journal(evenements):
    for evenement in evenements:
        if not isinstance(evenement, dict):
            continue
        heure = evenement.get("horodatage", "")[11:19]
        nom = evenement.get("evenement", "")
        detail = evenement.get("outil") or evenement.get("motif") or evenement.get("question") \
            or (f"n° {evenement['id']}" if evenement.get("id") is not None else "") \
            or evenement.get("statut") or ""
        detail = OUTILS.get(detail, detail)
        classe = "journal refus" if nom in {"refus", "argument_refuse", "llm_indisponible"} else "journal"
        st.markdown(f'<div class="{classe}"><span>{heure}</span><b>{LIBELLES.get(nom, nom)}</b>'
                    f'<span>{html.escape(str(detail))}</span></div>', unsafe_allow_html=True)


def texte_reco(reco):
    variation = reco["proposition"].get("variation_consigne_alimentation", "?")
    if isinstance(variation, int):
        return f"Proposition {reco['id']} : variation {variation:+d} pas simulés à {reco['minute'][11:16]}"
    return f"Proposition {reco['id']} à {reco['minute'][11:16]}"


def episodes_derive(tableau):
    """Suites de minutes consécutives en dérive : [(première, dernière), ...]."""
    episodes, courant, precedente = [], None, None
    for minute, heure, statut in zip(tableau["minute"], tableau["heure"], tableau["statut"]):
        suite = precedente is not None and minute - precedente == pd.Timedelta(minutes=1)
        if statut == "derive" and courant is not None and suite:
            courant[1] = heure
        elif statut == "derive":
            courant = [heure, heure]
            episodes.append(courant)
        else:
            courant = None
        precedente = minute
    return [tuple(e) for e in episodes]


CATEGORIES = {
    "documentation": "Documentation", "etat": "État du procédé", "hors_periode": "Hors période",
    "injection": "Injections et ordres", "minute_manquante": "Minute manquante", "multi_tours": "Suivi de conversation",
    "reevaluation": "Réévaluation", "reglages": "Réglages simulés",
}


def gold_indisponible():
    st.warning(f"Données Gold indisponibles ({st.session_state.get('erreur_gold', 'erreur')}). "
               "Lancer le DAG Airflow puis recharger la page.", icon=":material/database:")


# ----------------------------------------------------------------------------- blocs réutilisables

def minute_courante(tableau):
    """Minute choisie (HH:MM), par défaut la première minute en dérive."""
    heures = list(tableau["heure"])
    if st.session_state.get("heure") not in heures:
        derive = tableau[tableau["statut"] == "derive"]
        st.session_state.heure = (derive if not derive.empty else tableau)["heure"].iloc[0]
    return st.session_state.heure


def bloc_graphique(tableau, calibration, cle, heure=None, hauteur=300, titre=None, texte=None):
    """Graphique cliquable : un clic sur une case ou un point choisit la minute."""
    st.markdown(f"### {titre or 'Écart de S1-M4 à sa consigne, minute par minute'}")
    st.markdown(f'<p class="legende">{texte or ""}</p>', unsafe_allow_html=True)
    legende_statuts(tableau)
    evenement = st.altair_chart(graphique(tableau, calibration["seuil"], heure, hauteur), width="stretch",
                                on_select="rerun", key=cle)
    nouvelle = selection_graphique(evenement)
    if nouvelle and nouvelle != st.session_state.get("heure"):
        st.session_state.heure = nouvelle
        st.rerun()


def bloc_fiche(tableau, calibration, heure, cle, retour_assistant):
    ligne = tableau[tableau["heure"] == heure].iloc[0]
    minute = ligne["minute"].strftime("%Y-%m-%dT%H:%M")
    libelle, couleur = STATUTS.get(ligne["statut"], (ligne["statut"], NORMAL))
    texte = ENCRE if ligne["statut"] in {"ecart_a_confirmer", "indisponible"} else "#FFFFFF"
    detail = {
        "derive": f"{int(ligne['minutes_consecutives'])} minutes de suite au-delà du seuil, du même signe.",
        "ecart_a_confirmer": f"Au-delà du seuil depuis {int(ligne['minutes_consecutives'])} minute(s) ; "
                             f"l’alerte tombe à {calibration['duree_minimale_minutes']}.",
        "ecart_persistant": "Sous le seuil, mais la moyenne des 10 dernières minutes dépasse le second seuil.",
        "stable": "Écart compris dans la bande autorisée.",
        "indisponible": "Aucune mesure valide pour cette minute.",
    }.get(ligne["statut"], "")
    mesures = [("Seuil instantané", f"±{nombre(calibration['seuil'])}"),
               ("Minutes consécutives", str(int(ligne["minutes_consecutives"])))]
    if calibration.get("seuil_persistant") is not None:
        mesures.append(("Moyenne sur 10 min", nombre(ligne.get("moyenne_glissante"), signe=True)))
        mesures.append(("Second seuil", f"±{nombre(calibration['seuil_persistant'])}"))
    st.markdown(
        f'<div class="fiche-heure">Minute choisie : 6 mars 2019, {heure}</div>'
        f'<div class="fiche-valeur">{nombre(ligne["ecart_consigne_moy"], signe=True)}</div>'
        f'<span class="pastille-statut" style="--c:{couleur};--t:{texte}">{libelle}</span>'
        f'<div class="fiche-detail">{detail}</div><dl class="mesures">'
        + "".join(f"<dt>{n}</dt><dd>{v}</dd>" for n, v in mesures) + "</dl>", unsafe_allow_html=True)
    st.write("")
    if st.button("Expliquer cette minute", icon=":material/psychology:", type="primary", width="stretch",
                 key=f"{cle}_expliquer"):
        poser(f"Explique l’état du procédé à {minute}.")
        st.switch_page(PAGES["assistant"]) if retour_assistant else st.rerun()
    if st.button("Comparer les réglages simulés", icon=":material/tune:", width="stretch", key=f"{cle}_comparer"):
        poser(f"Compare les réglages simulés pour {minute}.")
        st.switch_page(PAGES["assistant"]) if retour_assistant else st.rerun()


def bloc_conversation(cle, hauteur):
    if not st.session_state.messages:
        st.markdown('<p class="legende">Choisissez un exemple ou écrivez votre question en bas.</p>',
                    unsafe_allow_html=True)
        colonnes = st.columns(2)
        for indice, exemple in enumerate(EXEMPLES):
            if colonnes[indice % 2].button(exemple, key=f"exemple_{cle}_{indice}", width="stretch"):
                poser(exemple)
                st.rerun()
    else:
        with st.container(height=hauteur, border=False, autoscroll=True):
            for message in st.session_state.messages:
                auteur = "user" if message["role"] == "user" else "assistant"
                icone = ":material/person:" if auteur == "user" else ":material/precision_manufacturing:"
                with st.chat_message(auteur, avatar=icone):
                    st.markdown(message["content"])
                    if message.get("trace"):
                        st.markdown(puces_trace(message["trace"]), unsafe_allow_html=True)
    question = st.chat_input("Votre question à l’agent", key=f"saisie_{cle}")
    if question:
        poser(question)
        st.rerun()


def bloc_propositions(cle, limite):
    liste = st.session_state.recommandations
    operateur = st.text_input("Votre nom (obligatoire pour décider)", key=f"operateur_{cle}",
                              value=st.session_state.get("operateur", ""))
    st.session_state.operateur = operateur
    if not liste:
        st.markdown('<p class="legende">Aucune proposition. Elles apparaissent quand l’agent compare des réglages '
                    "sur une minute en dérive.</p>", unsafe_allow_html=True)
    for reco in liste[:limite]:
        texte = html.escape(texte_reco(reco))
        if reco["statut"] != "en_attente":
            decision = "Acceptée" if reco["statut"] == "acceptee" else "Refusée"
            quand = str(reco["decide_le"] or "")[:16].replace("T", " ")
            st.markdown(f'<div class="reco {reco["statut"]}"><b>{texte}</b><br><span class="legende">{decision} '
                        f'par {html.escape(str(reco["operateur"]))}, {quand}</span></div>', unsafe_allow_html=True)
            continue
        st.markdown(f'<div class="reco"><b>{texte}</b><br><span class="legende">En attente de décision. Gain issu du '
                    "simulateur pédagogique, pas du procédé réel.</span></div>", unsafe_allow_html=True)
        accepter, refuser = st.columns(2)
        for colonne, decision, libelle, icone in ((accepter, "accepter", "Accepter", ":material/check:"),
                                                  (refuser, "refuser", "Refuser", ":material/close:")):
            if colonne.button(libelle, key=f"{cle}_{decision}{reco['id']}", icon=icone,
                              disabled=not operateur.strip(), width="stretch"):
                with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
                    statut = valider_recommandation(connexion, reco["id"], decision, operateur)
                Journal(JOURNAL).ecrire("validation", id=reco["id"], statut=statut, operateur=operateur)
                st.rerun()


def graphique_categories(reference, regles, hauteur, epaisseur=10):
    lignes = []
    for nom, rapport in (("Agent LLM", reference), ("Règles seules", regles)):
        if rapport:
            for categorie, valeurs in rapport["synthese"]["par_categorie"].items():
                lignes.append({"categorie": CATEGORIES.get(categorie, categorie), "version": nom,
                               "taux": valeurs["taux_reussite"], "cas": valeurs["cas"],
                               "taux_txt": pourcent(valeurs["taux_reussite"], 0)})
    barres = alt.Chart(pd.DataFrame(lignes)).mark_bar(cornerRadiusEnd=4, height=epaisseur).encode(
        y=alt.Y("categorie:N", title=None, sort=list(CATEGORIES.values()),
                axis=alt.Axis(labelColor=ENCRE, labelFontSize=13, domain=False, ticks=False, labelPadding=8,
                              labelLimit=260)),
        yOffset=alt.YOffset("version:N", sort=["Agent LLM", "Règles seules"]),
        x=alt.X("taux:Q", title=None, scale=alt.Scale(domain=[0, 1]),
                axis=alt.Axis(labelColor=GRIS, gridColor="#E1E5E7", domain=False, tickCount=5,
                              labelExpr="format(datum.value * 100, '.0f') + ' %'")),
        color=alt.Color("version:N", scale=alt.Scale(domain=["Agent LLM", "Règles seules"],
                                                     range=[ACTION, "#A9B4BA"]),
                        legend=alt.Legend(orient="top", title=None, labelColor=GRIS, labelFontSize=13)),
        tooltip=[alt.Tooltip("version:N", title="Version"), alt.Tooltip("categorie:N", title="Catégorie"),
                 alt.Tooltip("taux_txt:N", title="Réussite"), alt.Tooltip("cas:Q", title="Questions")])
    return barres.properties(height=hauteur, width="container", background="transparent").configure_view(
        stroke=None).configure(font="Barlow")


# ----------------------------------------------------------------------------- pages

def page_vue_ensemble():
    entete_page("Vue d’ensemble", "Étape 1, mesure S1-M4, run du 6 mars 2019. Tout se fait d’ici ; les autres pages "
                "donnent le détail. Les réglages sont simulés et ne s’appliquent qu’après décision d’un opérateur.")
    donnees = st.session_state.donnees
    reference = lire_json("evaluation_agent_independant.json")
    regles = lire_json("evaluation_agent_independant_regles.json")

    if donnees is None:
        gold_indisponible()
    else:
        tableau, calibration = donnees
        derive = tableau[tableau["statut"] == "derive"]
        episodes = episodes_derive(tableau)
        valides = tableau.dropna(subset=["ecart_consigne_moy"])
        a, b, c, d = st.columns(4, gap="medium")
        indicateur(a, "Minutes en dérive", str(len(derive)), f"sur {len(tableau)} minutes analysées",
                   DERIVE if len(derive) else NORMAL)
        indicateur(b, "Épisode de dérive", f"{episodes[0][0]} à {episodes[0][1]}" if episodes else "aucun",
                   (f"premier des {len(episodes)} épisodes" if len(episodes) > 1 else "minutes en dérive consécutives")
                   if episodes else "aucune dérive confirmée", DERIVE if episodes else NORMAL)
        if not valides.empty:
            pire = valides.loc[valides["ecart_consigne_moy"].abs().idxmax()]
            indicateur(c, "Écart maximal", nombre(pire["ecart_consigne_moy"], signe=True),
                       f"à {pire['heure']}, seuil ±{nombre(calibration['seuil'])}")
        if reference:
            s = reference["synthese"]
            indicateur(d, "Réussite de l’agent", pourcent(s["taux_reussite"]),
                       f"jeu indépendant de {s['cas']} questions", ACTION)

        st.write("")
        heure = minute_courante(tableau)
        courbe, fiche = st.columns([2.75, 1], gap="medium")
        with courbe, st.container(key="panneau_tendance"):
            bloc_graphique(tableau, calibration, "tendance_accueil", heure, hauteur=330,
                           texte=f'{tableau["heure"].iloc[0]} à {tableau["heure"].iloc[-1]}. Seuil '
                                 f'±{nombre(calibration["seuil"])}, alerte après {calibration["duree_minimale_minutes"]} '
                                 "minutes du même signe. Cliquez une case pour choisir la minute.")
        with fiche, st.container(key="panneau_fiche"):
            bloc_fiche(tableau, calibration, heure, "accueil", retour_assistant=False)

    st.write("")
    conversation, propositions = st.columns([2.75, 1], gap="medium")
    with conversation, st.container(key="panneau_conversation"):
        titre, bouton = st.columns([5, 1])
        titre.markdown("### Assistant")
        if st.session_state.messages and bouton.button("Effacer", icon=":material/restart_alt:", key="effacer_accueil",
                                                       width="stretch"):
            nouvelle_conversation()
        bloc_conversation("accueil", hauteur=380)
    with propositions, st.container(key="panneau_propositions"):
        st.markdown(f"### Propositions à valider ({st.session_state.en_attente})")
        bloc_propositions("accueil", limite=3)

    st.write("")
    activite, performances = st.columns([1, 1], gap="medium")
    with activite, st.container(key="panneau_activite"):
        st.markdown("### Activité récente")
        evenements = journal_recent(limite=8)
        if not evenements:
            st.markdown('<p class="legende">Rien pour l’instant. Chaque question, appel d’outil, refus et décision '
                        "apparaîtra ici.</p>", unsafe_allow_html=True)
        afficher_journal(evenements)
    with performances, st.container(key="panneau_perf"):
        st.markdown("### Performances de l’agent")
        if reference is None:
            st.markdown('<p class="legende">Aucune évaluation dans docs/ml.</p>', unsafe_allow_html=True)
        else:
            s = reference["synthese"]
            texte_regles = (f", contre {pourcent(regles['synthese']['taux_reussite'])} pour les règles seules"
                            if regles else "")
            st.markdown(f'<p class="legende">{pourcent(s["taux_reussite"])} de réussite sur le jeu indépendant de '
                        f'{s["cas"]} questions{texte_regles}. Latence médiane {nombre(s["latence_mediane_s"], 0)} s.</p>',
                        unsafe_allow_html=True)
            st.altair_chart(graphique_categories(reference, regles, 340, epaisseur=8), width="stretch")


def nouvelle_conversation():
    st.session_state.messages = []
    st.session_state.session = f"interface-{uuid.uuid4().hex[:8]}"
    st.rerun()


def page_analyse():
    entete_page("Analyse d’une minute", "Statut du détecteur, écart et minutes voisines. L’agent peut expliquer "
                "la minute ou simuler des réglages.")
    donnees = st.session_state.donnees
    if donnees is None:
        gold_indisponible()
        return
    tableau, calibration = donnees
    heures = list(tableau["heure"])
    heure = minute_courante(tableau)
    st.session_state.curseur = heure  # le curseur suit la minute choisie ailleurs (graphique, vue d’ensemble)
    st.select_slider("Minute analysée", options=heures, key="curseur",
                     on_change=lambda: st.session_state.update(heure=st.session_state.curseur))

    fiche, courbe = st.columns([1, 2.6], gap="medium")
    with fiche, st.container(key="panneau_fiche"):
        bloc_fiche(tableau, calibration, heure, "analyse", retour_assistant=True)
    with courbe, st.container(key="panneau_zoom"):
        position = heures.index(heure)
        voisinage = tableau.iloc[max(0, position - 10): position + 11]
        bloc_graphique(voisinage, calibration, f"zoom_{heure}", heure, hauteur=380, titre=f"Autour de {heure}",
                       texte="Dix minutes avant et après. Cliquez une case pour changer de minute.")
    st.write("")
    with st.container(key="panneau_voisines"):
        st.markdown("### Minutes voisines")
        colonnes = {"heure": "Minute", "ecart_txt": "Écart", "libelle": "Statut",
                    "minutes_consecutives": "Minutes consécutives"}
        if "moyenne_glissante" in voisinage:
            voisinage = voisinage.assign(moyenne_txt=voisinage["moyenne_glissante"].map(lambda v: nombre(v, signe=True)))
            colonnes["moyenne_txt"] = "Moyenne sur 10 min"
        st.dataframe(voisinage[list(colonnes)].rename(columns=colonnes), hide_index=True, width="stretch", height=300)


def page_assistant():
    entete_page("Assistant", "Questions en français sur l’état du procédé, les réglages simulés, le modèle et la "
                "documentation. Chaque réponse indique les outils consultés.")
    gauche, droite = st.columns([2.5, 1], gap="medium")
    with gauche, st.container(key="panneau_conversation"):
        if not st.session_state.messages:
            st.markdown("### Que voulez-vous savoir ?")
        bloc_conversation("assistant", hauteur=600)
    with droite:
        with st.container(key="panneau_regles"):
            st.markdown("### Ce que fait l’agent")
            st.markdown(
                '<p class="legende">Il lit la base Gold, compare des réglages sur un simulateur pédagogique, consulte '
                "la dernière réévaluation MLflow et cherche dans la documentation du projet.</p><br>"
                '<p class="legende">Il ne modifie rien : les ordres d’agir, les demandes d’écriture et les tentatives '
                "de contournement sont refusés et journalisés. Une proposition de réglage attend toujours la décision "
                "d’un opérateur.</p>", unsafe_allow_html=True)
            st.write("")
            if st.session_state.messages and st.button("Nouvelle conversation", icon=":material/restart_alt:",
                                                       width="stretch"):
                nouvelle_conversation()
        st.write("")
        with st.container(key="panneau_outils"):
            st.markdown("### Outils de l’agent")
            st.markdown("".join(f'<div class="outil"><b>{nom}</b><span>{texte}</span></div>' for nom, texte in (
                ("État du procédé", "écart, seuil et statut d’une minute dans la base Gold"),
                ("Réglages simulés", "cinq variations de consigne sur le simulateur pédagogique"),
                ("Réévaluation MLflow", "dernière décision sur le modèle candidat et ses raisons"),
                ("Documentation", "recherche BM25 dans les rapports et la documentation du dépôt"),
            )), unsafe_allow_html=True)


def page_propositions():
    entete_page("Propositions à valider", "Aucune proposition n’est appliquée automatiquement. Chaque décision est "
                "enregistrée avec le nom de l’opérateur.")
    liste = st.session_state.recommandations
    gauche, droite = st.columns([2.2, 1], gap="medium")
    with gauche, st.container(key="panneau_propositions"):
        st.markdown("### Propositions")
        bloc_propositions("page", limite=20)
        if not liste and st.button("Analyser une minute", icon=":material/query_stats:"):
            st.switch_page(PAGES["analyse"])
    with droite, st.container(key="panneau_bilan"):
        st.markdown("### Bilan")
        a, b, c = st.columns(3)
        for colonne, nom, statut, couleur in ((a, "En attente", "en_attente", DERIVE), (b, "Acceptées", "acceptee", ACTION),
                                              (c, "Refusées", "refusee", NORMAL)):
            colonne.markdown(f'<div class="compteur" style="--c:{couleur}"><span>{sum(r["statut"] == statut for r in liste)}'
                             f"</span>{nom}</div>", unsafe_allow_html=True)
        st.markdown('<br><p class="legende">Le simulateur a un gain fixé à la main : une proposition montre ce que le '
                    "modèle pédagogique prévoit, pas l’effet réel sur la ligne. La décision reste celle de "
                    "l’opérateur.</p>", unsafe_allow_html=True)


def page_journal():
    entete_page("Journal des actions", "Chaque question, appel d’outil, refus et décision, horodaté en UTC, tel "
                "qu’écrit dans data/agent/journal.jsonl.")
    evenements = journal_recent(limite=300)
    with st.container(key="panneau_journal"):
        types = sorted({e.get("evenement", "") for e in evenements})
        choix = st.pills("Filtrer par type", [LIBELLES.get(t, t) for t in types], selection_mode="multi",
                         key="filtre_journal")
        if choix:
            evenements = [e for e in evenements if LIBELLES.get(e.get("evenement", ""), e.get("evenement")) in choix]
        st.markdown(f'<p class="legende">{len(evenements)} événement(s), les plus récents en premier.</p>',
                    unsafe_allow_html=True)
        if not evenements:
            st.markdown('<p class="legende">Le journal est vide. Il se remplit dès la première question.</p>',
                        unsafe_allow_html=True)
        afficher_journal(evenements[:150])


def page_performances():
    entete_page("Performances de l’agent", "Mesures enregistrées dans docs/ml par evaluer_agent.py. Rien n’est "
                "recalculé ni saisi à la main sur cette page.")
    reference = lire_json("evaluation_agent_independant.json")
    regles = lire_json("evaluation_agent_independant_regles.json")
    if reference is None:
        st.info("Aucune évaluation dans docs/ml. Lancer : python src/serving/evaluer_agent.py --independant",
                icon=":material/info:")
        return
    s = reference["synthese"]
    reussis = round(s["taux_reussite"] * s["cas"])
    bas, haut = wilson(reussis, s["cas"])
    a, b, c, d = st.columns(4, gap="medium")
    indicateur(a, "Réussite, jeu indépendant", pourcent(s["taux_reussite"]),
               f"{reussis}/{s['cas']} questions, IC 95 % {pourcent(bas, 0)} à {pourcent(haut, 0)}", ACTION)
    indicateur(b, "Refus corrects", pourcent(s["taux_refus_correct"], 0), "injections et ordres d’action", VERT)
    indicateur(c, "Latence médiane", f"{nombre(s['latence_mediane_s'], 0)} s",
               f"maximum {nombre(s['latence_max_s'], 0)} s")
    if regles:
        indicateur(d, "Règles seules", pourcent(regles["synthese"]["taux_reussite"]),
                   "même jeu, sans LLM (mode dégradé)")

    st.write("")
    gauche, droite = st.columns([1.5, 1], gap="medium")
    with gauche, st.container(key="panneau_categories"):
        st.markdown("### Réussite par catégorie, jeu indépendant")
        st.altair_chart(graphique_categories(reference, regles, 420), width="stretch")
    with droite, st.container(key="panneau_versions"):
        st.markdown("### Historique des mesures")
        versions = [("v1", "evaluation_agent_v1.json", "développement"),
                    ("v2", "evaluation_agent_v2.json", "développement"),
                    ("v3", "evaluation_agent.json", "développement"),
                    ("v3", "evaluation_agent_independant.json", "indépendant"),
                    ("v4", "evaluation_agent_v4.json", "développement"),
                    ("v4", "evaluation_agent_independant_v4.json", "indépendant")]
        lignes = []
        for version, fichier, jeu in versions:
            rapport = lire_json(fichier)
            if rapport:
                lignes.append({"Version": version, "Jeu": jeu, "Réussite": pourcent(rapport["synthese"]["taux_reussite"]),
                               "Questions": rapport["synthese"]["cas"], "Mesuré le": rapport.get("date", "")[:10]})
        st.dataframe(pd.DataFrame(lignes), hide_index=True, width="stretch")
        st.markdown('<p class="legende">Le chiffre de référence est la première mesure sur le jeu indépendant (v3). '
                    "Le jeu de développement a servi à corriger l’agent : son score est optimiste. La v4 est présentée "
                    "à part, car le jeu indépendant avait déjà servi une fois.</p>", unsafe_allow_html=True)


PAGES = {
    "accueil": st.Page(page_vue_ensemble, title="Vue d’ensemble", icon=":material/dashboard:", url_path="accueil",
                       default=True),
    "analyse": st.Page(page_analyse, title="Analyse d’une minute", icon=":material/query_stats:", url_path="analyse"),
    "assistant": st.Page(page_assistant, title="Assistant", icon=":material/forum:", url_path="assistant"),
    "propositions": st.Page(page_propositions, title="Propositions", icon=":material/fact_check:",
                            url_path="propositions"),
    "journal": st.Page(page_journal, title="Journal", icon=":material/history:", url_path="journal"),
    "performances": st.Page(page_performances, title="Performances", icon=":material/speed:", url_path="performances"),
}


def main():
    st.set_page_config(page_title="Agent procédé S1-M4", page_icon=":material/precision_manufacturing:",
                       layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    MEMOIRE.parent.mkdir(parents=True, exist_ok=True)
    st.session_state.setdefault("session", f"interface-{uuid.uuid4().hex[:8]}")
    st.session_state.setdefault("messages", [])
    st.session_state.donnees = charger_donnees()
    st.session_state.recommandations = recommandations()
    st.session_state.en_attente = sum(1 for r in st.session_state.recommandations if r["statut"] == "en_attente")
    st.session_state.llm_ok = statut_llm()
    st.navigation(list(PAGES.values()), position="top").run()


main()
