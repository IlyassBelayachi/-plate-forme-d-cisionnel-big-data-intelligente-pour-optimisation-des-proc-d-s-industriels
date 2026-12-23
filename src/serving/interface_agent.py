"""Console opérateur Streamlit de l’agent Projet 37.

Lancement : streamlit run src/serving/interface_agent.py  (service « interface » sur http://localhost:8501)
Style inspiré des écrans de conduite ISA-101 : fond gris neutre, la couleur est réservée aux écarts.
Les polices sont servies localement (src/serving/static/polices) : aucune ressource Internet n’est chargée.
"""

from contextlib import closing
from datetime import datetime
import html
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

# Palette ISA-101 : gris neutres pour le normal, couleur seulement pour ce qui demande l’attention.
ACIER, PANNEAU, ARDOISE, ENCRE, GRIS, TRAIT = "#C9CED1", "#F1F3F3", "#22303A", "#1B2328", "#56626A", "#A9B1B5"
ACTION, DERIVE, A_CONFIRMER, PERSISTANT, REFUS, NORMAL = "#1F5A7A", "#D18B00", "#E6C46B", "#8C6D2F", "#A8322A", "#8E989E"

STATUTS = {
    "stable": ("Stable", NORMAL),
    "ecart_persistant": ("Écart persistant", PERSISTANT),
    "ecart_a_confirmer": ("Écart à confirmer", A_CONFIRMER),
    "derive": ("Dérive", DERIVE),
    "indisponible": ("Donnée absente", "#DADFE1"),
}

STYLE = f"""
<style>
.block-container {{ padding-top: 1rem; max-width: 1320px; }}
header[data-testid="stHeader"] {{ background: transparent; height: 0; }}
h1, h2, h3 {{ letter-spacing: 0; }}

/* Bandeau de conduite : seul aplat sombre de la page */
.bandeau {{ background: {ARDOISE}; color: #E9EEF0; border-radius: 3px; padding: .9rem 1.2rem; margin-bottom: .35rem;
           display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .8rem 2rem; }}
.bandeau h1 {{ font-family: 'Barlow Semi Condensed', Barlow, sans-serif; font-weight: 600; font-size: 1.75rem;
              color: #FFFFFF; margin: 0; padding: 0; line-height: 1.1; }}
.bandeau .contexte {{ color: #A9B8C0; font-size: .95rem; margin-top: .2rem; }}
.voyants {{ display: flex; flex-wrap: wrap; gap: .5rem 1.4rem; font-size: .95rem; }}
.voyant {{ display: inline-flex; align-items: center; gap: .5rem; white-space: nowrap; }}
.voyant i {{ width: .7rem; height: .7rem; border-radius: 50%; background: #6FA27C;
            box-shadow: 0 0 0 3px rgba(111,162,124,.22); }}
.voyant.ko i {{ background: {REFUS}; box-shadow: 0 0 0 3px rgba(168,50,42,.3); }}
.voyant.attente i {{ background: {DERIVE}; box-shadow: 0 0 0 3px rgba(209,139,0,.28); }}
.voyant.eteint i {{ background: #5D6B73; box-shadow: none; }}

/* Panneaux */
div[class*="st-key-panneau"] {{ background: {PANNEAU}; border: 1px solid {TRAIT}; border-radius: 3px;
                                padding: .9rem 1.1rem 1rem; }}
div[class*="st-key-panneau"] h3 {{ font-size: 1.2rem; margin: 0 0 .25rem 0; padding: 0; }}
.legende {{ color: {GRIS}; font-size: .9rem; line-height: 1.4; margin: 0; }}
.legende-statuts {{ display: flex; flex-wrap: wrap; gap: .3rem 1.1rem; color: {GRIS}; font-size: .86rem; margin: .2rem 0 .1rem; }}
.legende-statuts span::before {{ content: ""; display: inline-block; width: .75rem; height: .75rem; border-radius: 2px;
                                 margin-right: .35rem; vertical-align: -1px; background: var(--c); }}

/* Fiche de la minute choisie */
.fiche-heure {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.15rem; color: {GRIS}; }}
.fiche-valeur {{ font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 3.4rem; line-height: 1;
                font-variant-numeric: tabular-nums; color: {ENCRE}; margin: .15rem 0 .35rem; }}
.fiche-statut {{ display: inline-block; padding: .2rem .6rem; border-radius: 2px; font-weight: 600; font-size: .95rem;
                background: var(--c); color: var(--t); }}
.fiche-detail {{ color: {GRIS}; font-size: .92rem; margin: .55rem 0 .7rem; line-height: 1.45; }}

/* Conversation */
div[data-testid="stChatMessage"] {{ background: transparent; padding: .5rem 0; }}
div[data-testid="stChatMessage"] h3 {{ font-size: 1.05rem; margin-top: .5rem; }}
.trace {{ display: flex; flex-wrap: wrap; gap: .35rem; margin-top: .45rem; }}
.trace span {{ font-size: .82rem; color: {ACTION}; border: 1px solid #9DB6C4; border-radius: 2px; padding: .05rem .45rem;
              background: #E6EEF2; font-variant-numeric: tabular-nums; }}
.trace span.refus {{ color: {REFUS}; border-color: #D9A7A2; background: #F6E9E7; }}
.trace span.degrade {{ color: {PERSISTANT}; border-color: #CDB98F; background: #F4EEDF; }}

/* Propositions et journal */
.reco {{ border-left: 4px solid {DERIVE}; padding: .4rem .7rem; margin: .55rem 0 .35rem; background: #F7F0DF; }}
.reco.acceptee {{ border-left-color: {ACTION}; background: transparent; }}
.reco.refusee {{ border-left-color: {NORMAL}; background: transparent; color: {GRIS}; }}
.journal {{ display: grid; grid-template-columns: 4.2rem 7.5rem 1fr; gap: .4rem; font-size: .88rem; color: {GRIS};
           font-variant-numeric: tabular-nums; padding: .22rem 0; border-bottom: 1px solid #DDE1E3; }}
.journal b {{ color: {ENCRE}; font-weight: 500; }}
.journal.refus b {{ color: {REFUS}; }}

/* Boutons : contour bleu de conduite, plein au survol */
.stButton > button {{ border: 1px solid {ACTION}; color: {ACTION}; background: {PANNEAU}; font-weight: 500;
                     transition: background-color .12s ease, color .12s ease; }}
.stButton > button:hover {{ background: {ACTION}; color: #FFFFFF; border-color: {ACTION}; }}
.stButton > button:focus-visible {{ outline: 3px solid {DERIVE}; outline-offset: 2px; }}
div[class*="st-key-exemple"] .stButton > button {{ border-color: {TRAIT}; color: {ENCRE}; text-align: left;
                                                   justify-content: flex-start; font-weight: 400; white-space: normal; height: auto; min-height: 2.6rem; }}
div[class*="st-key-exemple"] .stButton > button p {{ text-align: left; white-space: normal; overflow: visible;
                                                     text-overflow: clip; }}
div[class*="st-key-exemple"] .stButton > button:hover {{ border-color: {ACTION}; color: #FFFFFF; }}
div[class*="st-key-panneau_tendance"] [data-testid="stVegaLiteChart"] {{ overflow-x: auto; max-width: 100%; }}
@media (prefers-reduced-motion: reduce) {{ .stButton > button {{ transition: none; }} }}
</style>
"""

LIBELLES = {
    "question": "Question", "reponse": "Réponse", "appel_outil": "Outil", "refus": "Refus",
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
    tableau["libelle"] = tableau["statut"].map(lambda s: STATUTS.get(s, (s, ""))[0])
    return tableau, calibration


def lire_nouveaux_evenements(depuis):
    """Événements du journal écrits après la ligne `depuis` (trace des outils appelés pour une question)."""
    if not JOURNAL.exists():
        return [], 0
    with JOURNAL.open(encoding="utf-8") as fichier:
        lignes = fichier.readlines()
    evenements = []
    for ligne in lignes[depuis:]:
        try:
            evenements.append(json.loads(ligne))
        except ValueError:
            continue
    return evenements, len(lignes)


def graphique(tableau, seuil, minute_choisie):
    """Bande des minutes (une case par minute, couleur du statut) au-dessus de la courbe de l’écart."""
    domaine = list(STATUTS)
    couleurs = alt.Scale(domain=domaine, range=[STATUTS[s][1] for s in domaine])
    axe_x = alt.X("minute:T", title=None, axis=alt.Axis(format="%H:%M", labelColor=GRIS, tickColor=TRAIT,
                                                       domainColor=TRAIT, grid=False, labelFontSize=12))
    infobulle = [alt.Tooltip("minute:T", format="%H:%M", title="Minute"),
                 alt.Tooltip("ecart_consigne_moy:Q", format="+.3f", title="Écart"),
                 alt.Tooltip("libelle:N", title="Statut")]
    choix = alt.selection_point(name="minute_choisie", fields=["minute"], on="click", nearest=False,
                                clear=False)
    repere = pd.DataFrame({"minute": [minute_choisie]}) if minute_choisie is not None else pd.DataFrame({"minute": []})

    cases = alt.Chart(tableau).mark_rect(stroke=PANNEAU, strokeWidth=1.5, cursor="pointer").encode(
        x=alt.X("debut:T", title=None, axis=None), x2="fin:T",
        color=alt.Color("statut:N", scale=couleurs, legend=None),
        tooltip=infobulle,
    ).transform_calculate(debut="toDate(datum.minute) - 30000", fin="toDate(datum.minute) + 30000").add_params(choix).properties(height=34, width="container")
    cadre = alt.Chart(repere).mark_rect(fill=None, stroke=ENCRE, strokeWidth=2.5).encode(
        x="debut:T", x2=alt.X2("fin:T")).transform_calculate(debut="toDate(datum.minute) - 30000", fin="toDate(datum.minute) + 30000")
    bande = (cases + cadre) if minute_choisie is not None else cases

    seuils = alt.Chart(pd.DataFrame({"seuil": [-seuil, seuil]})).mark_rule(
        color=DERIVE, strokeDash=[5, 4], strokeWidth=1.2).encode(y="seuil:Q")
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=TRAIT, strokeWidth=1).encode(y="y:Q")
    ligne = alt.Chart(tableau).mark_line(color=GRIS, strokeWidth=1.5, interpolate="monotone").encode(
        x=axe_x, y=alt.Y("ecart_consigne_moy:Q", title="Écart à la consigne",
                         axis=alt.Axis(labelColor=GRIS, titleColor=GRIS, gridColor="#DDE1E3", domainColor=TRAIT,
                                       titleFontWeight=500, titleFontSize=12)))
    points = alt.Chart(tableau).mark_circle(opacity=1, size=46, cursor="pointer").encode(
        x="minute:T", y="ecart_consigne_moy:Q",
        color=alt.Color("statut:N", scale=couleurs, legend=None), tooltip=infobulle)
    verticale = alt.Chart(repere).mark_rule(color=ENCRE, strokeWidth=1, strokeDash=[2, 2]).encode(x="minute:T")
    courbe = (zero + seuils + ligne + points + verticale).properties(height=210, width="container")

    return alt.vconcat(bande, courbe, spacing=6).resolve_scale(x="shared").properties(
        background=PANNEAU).configure_view(stroke=None).configure(font="Barlow")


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


def puces_trace(evenements):
    """Outils réellement appelés pour cette réponse, d’après le journal (rien n’est déduit du texte du LLM)."""
    puces = []
    for evenement in evenements:
        nom = evenement.get("evenement")
        if nom == "appel_outil":
            minute = (evenement.get("arguments") or {}).get("minute")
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
    return '<div class="trace">' + "".join(
        f'<span class="{c}">{html.escape(t)}</span>' for c, t in puces) + "</div>"


def entete(llm_ok, gold_ok, en_attente):
    voyants = [
        ("" if llm_ok else "ko", f"LLM {MODELE} connecté" if llm_ok else "LLM injoignable : réponses en mode dégradé"),
        ("" if gold_ok else "ko", "Base Gold en ligne" if gold_ok else "Base Gold hors ligne"),
        ("attente" if en_attente else "eteint",
         f"{en_attente} proposition{'s' if en_attente > 1 else ''} à valider" if en_attente else "Aucune proposition en attente"),
    ]
    rendu = "".join(f'<span class="voyant {c}"><i></i>{html.escape(t)}</span>' for c, t in voyants)
    st.markdown(
        '<div class="bandeau"><div><h1>Agent d’optimisation du procédé</h1>'
        '<div class="contexte">Étape 1, mesure S1-M4, run du 6 mars 2019. Les réglages sont simulés et ne '
        "s’appliquent qu’après décision d’un opérateur.</div></div>"
        f'<div class="voyants">{rendu}</div></div>', unsafe_allow_html=True)


def minute_par_defaut(tableau):
    """Première minute en dérive, sinon la dernière minute : la fiche s’ouvre sur ce qui compte."""
    derive = tableau[tableau["statut"] == "derive"]
    return (derive if not derive.empty else tableau).iloc[0 if not derive.empty else -1]["minute"]


def bloc_tendance(donnees):
    with st.container(key="panneau_tendance"):
        if donnees is None:
            st.markdown("### Écart de S1-M4 à sa consigne")
            st.warning(f"Données Gold indisponibles ({st.session_state.get('erreur_gold', 'erreur')}). "
                       "Lancer le DAG Airflow puis recharger la page.")
            return
        tableau, calibration = donnees
        seuil = calibration["seuil"]
        if st.session_state.get("minute") is None:
            st.session_state.minute = minute_par_defaut(tableau)

        courbe, fiche = st.columns([3.1, 1], gap="large")
        with courbe:
            derive = tableau[tableau["statut"] == "derive"]
            debut, fin = tableau["minute"].min(), tableau["minute"].max()
            st.markdown("### Écart de S1-M4 à sa consigne, minute par minute")
            st.markdown(
                f'<p class="legende">{debut:%H:%M} à {fin:%H:%M} : {len(derive)} minute'
                f'{"s" if len(derive) > 1 else ""} en dérive. Seuil ±{seuil:.3f}, alerte après '
                f'{calibration["duree_minimale_minutes"]} minutes du même signe. Cliquez une case pour l’examiner.</p>',
                unsafe_allow_html=True)
            statuts_presents = [s for s in STATUTS if s in set(tableau["statut"])]
            st.markdown('<div class="legende-statuts">' + "".join(
                f'<span style="--c:{STATUTS[s][1]}">{STATUTS[s][0]}</span>' for s in statuts_presents) + "</div>",
                unsafe_allow_html=True)
            evenement = st.altair_chart(graphique(tableau, seuil, st.session_state.minute),
                                        width="stretch", on_select="rerun", key="tendance")
            selection = ((evenement or {}).get("selection") or {}).get("minute_choisie") if evenement else None
            if selection:
                choisie = pd.to_datetime(selection[0]["minute"], unit="ms")
                if choisie != st.session_state.minute:
                    st.session_state.minute = choisie
                    st.rerun()
        with fiche:
            bloc_fiche(tableau, calibration)


def bloc_fiche(tableau, calibration):
    ligne = tableau[tableau["minute"] == st.session_state.minute]
    if ligne.empty:
        st.markdown('<p class="legende">Choisissez une minute dans la bande.</p>', unsafe_allow_html=True)
        return
    ligne = ligne.iloc[0]
    minute = ligne["minute"].strftime("%Y-%m-%dT%H:%M")
    libelle, couleur = STATUTS.get(ligne["statut"], (ligne["statut"], NORMAL))
    texte_statut = "#FFFFFF" if ligne["statut"] in {"derive", "ecart_persistant", "stable"} else ENCRE
    ecart = ligne["ecart_consigne_moy"]
    valeur = f"{ecart:+.3f}" if pd.notna(ecart) else "n.d."
    detail = {
        "derive": f"{int(ligne['minutes_consecutives'])} minutes de suite au-delà du seuil, du même signe.",
        "ecart_a_confirmer": f"Au-delà du seuil depuis {int(ligne['minutes_consecutives'])} minute(s) : "
                             f"alerte à {calibration['duree_minimale_minutes']}.",
        "ecart_persistant": "Sous le seuil, mais la moyenne des 10 dernières minutes le dépasse.",
        "stable": f"Écart compris entre −{calibration['seuil']:.3f} et +{calibration['seuil']:.3f}.",
        "indisponible": "Aucune mesure valide pour cette minute.",
    }.get(ligne["statut"], "")
    st.markdown(
        f'<div class="fiche-heure">6 mars 2019, {minute[11:]}</div>'
        f'<div class="fiche-valeur">{valeur}</div>'
        f'<span class="fiche-statut" style="--c:{couleur};--t:{texte_statut}">{libelle}</span>'
        f'<div class="fiche-detail">{detail}</div>', unsafe_allow_html=True)
    if st.button("Expliquer cette minute", key="expliquer", width="stretch"):
        poser(f"Explique l’état du procédé à {minute}.")
        st.rerun()
    if st.button("Comparer les réglages simulés", key="comparer", width="stretch"):
        poser(f"Compare les réglages simulés pour {minute}.")
        st.rerun()


def bloc_conversation():
    with st.container(key="panneau_conversation"):
        st.markdown("### Conversation avec l’agent")
        if not st.session_state.messages:
            st.markdown('<p class="legende">Posez une question sur une minute du run, les réglages simulés, '
                        "le modèle ou la qualité des données. Par exemple :</p>", unsafe_allow_html=True)
            colonnes = st.columns(2)
            for indice, exemple in enumerate(EXEMPLES):
                if colonnes[indice % 2].button(exemple, key=f"exemple{indice}", width="stretch"):
                    poser(exemple)
                    st.rerun()
        else:
            # Fil de hauteur fixe qui défile vers le dernier message : la zone de saisie reste visible.
            with st.container(height=480, border=False, autoscroll=True):
                for message in st.session_state.messages:
                    auteur = "user" if message["role"] == "user" else "assistant"
                    icone = ":material/person:" if auteur == "user" else ":material/precision_manufacturing:"
                    with st.chat_message(auteur, avatar=icone):
                        st.markdown(message["content"])
                        if message.get("trace"):
                            st.markdown(puces_trace(message["trace"]), unsafe_allow_html=True)
        question = st.chat_input("Votre question à l’agent")
        if question:
            poser(question)
            st.rerun()


def bloc_validation(recommandations):
    operateur = st.text_input("Votre nom (obligatoire pour décider)", key="operateur")
    if not recommandations:
        st.markdown('<p class="legende">Aucune proposition. Demandez une comparaison de réglages '
                    "sur une minute en dérive.</p>", unsafe_allow_html=True)
    for reco in recommandations[:6]:
        variation = reco["proposition"].get("variation_consigne_alimentation", "?")
        texte = f"Proposition {reco['id']} : variation {variation:+d} pas simulés à {reco['minute'][11:16]}" \
            if isinstance(variation, int) else f"Proposition {reco['id']} à {reco['minute'][11:16]}"
        if reco["statut"] != "en_attente":
            decision = "acceptée" if reco["statut"] == "acceptee" else "refusée"
            st.markdown(f'<div class="reco {reco["statut"]}">{html.escape(texte)}<br>'
                        f'<span class="legende">{decision} par {html.escape(str(reco["operateur"]))}</span></div>',
                        unsafe_allow_html=True)
            continue
        st.markdown(f'<div class="reco">{html.escape(texte)}<br><span class="legende">en attente de décision</span></div>',
                    unsafe_allow_html=True)
        accepter, refuser = st.columns(2)
        for colonne, decision, libelle in ((accepter, "accepter", "Accepter"), (refuser, "refuser", "Refuser")):
            if colonne.button(libelle, key=f"{decision}{reco['id']}", disabled=not operateur.strip(),
                              width="stretch"):
                with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
                    statut = valider_recommandation(connexion, reco["id"], decision, operateur)
                Journal(JOURNAL).ecrire("validation", id=reco["id"], statut=statut, operateur=operateur)
                st.rerun()


def bloc_journal():
    evenements = lire_journal(JOURNAL, limite=14)
    if not evenements:
        st.markdown('<p class="legende">Chaque question, appel d’outil, refus et décision apparaîtra ici.</p>',
                    unsafe_allow_html=True)
    for evenement in evenements:
        heure = evenement.get("horodatage", "")[11:19]
        nom = evenement.get("evenement", "")
        detail = evenement.get("outil") or evenement.get("motif") or evenement.get("statut") or ""
        detail = OUTILS.get(detail, detail)
        classe = "journal refus" if nom in {"refus", "argument_refuse", "llm_indisponible"} else "journal"
        st.markdown(f'<div class="{classe}"><span>{heure}</span><b>{LIBELLES.get(nom, nom)}</b>'
                    f'<span>{html.escape(str(detail))}</span></div>', unsafe_allow_html=True)


def charger_donnees():
    try:
        return preparer_tendance()
    except Exception as erreur:  # base arrêtée, export absent : la page reste utilisable
        st.session_state.erreur_gold = type(erreur).__name__
        return None


def main():
    st.set_page_config(page_title="Agent procédé S1-M4", page_icon=":material/precision_manufacturing:",
                       layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    MEMOIRE.parent.mkdir(parents=True, exist_ok=True)
    st.session_state.setdefault("session", f"interface-{uuid.uuid4().hex[:8]}")
    st.session_state.setdefault("messages", [])

    donnees = charger_donnees()
    with closing(sqlite3.connect(MEMOIRE)) as connexion, connexion:
        recommandations = recommandations_detaillees(connexion)
    en_attente = sum(1 for r in recommandations if r["statut"] == "en_attente")

    entete(statut_llm(), donnees is not None, en_attente)
    bloc_tendance(donnees)
    gauche, droite = st.columns([1.85, 1], gap="medium")
    with gauche:
        bloc_conversation()
    with droite:
        with st.container(key="panneau_suivi"):
            propositions, journal = st.tabs([f"Propositions à valider ({en_attente})", "Journal des actions"])
            with propositions:
                bloc_validation(recommandations)
            with journal:
                bloc_journal()


main()
