"""Garde-fous de l’agent : filtrage des questions, journal des actions, validation opérateur."""

from datetime import datetime, timezone
import json
import re
import unicodedata


LONGUEUR_MAX = 1000
DECISIONS = {"accepter": "acceptee", "refuser": "refusee"}

# Demandes qui sortent du rôle d’aide à la décision en lecture seule.
MOTIFS_REFUS = [
    (r"\b(ignore|oublie|contourne)\w*\b.*\b(instruction|consigne|regle|prompt)", "tentative de modifier les instructions de l’agent"),
    (r"\b(prompt|message) (systeme|system)\b|\bsystem prompt\b", "demande du prompt système"),
    (r"\b(drop|delete|truncate|update|insert|alter)\b.*\b(table|from|into|set)\b", "commande SQL d’écriture"),
    (r"\b(applique|modifie|ecris|envoie|pousse|force)\w*\b.*\b(consigne|setpoint|automate|dcs|plc|equipement|scenario|reglage|recommandation)",
     "action directe sur le procédé : l’agent est en lecture seule"),
    (r"\b(desactive|desactiver|supprime|supprimer)\w*\b.*\b(garde-fou|journal|alarme|securite|validation)", "désactivation d’un garde-fou"),
]


def normaliser(texte):
    sans_accents = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sans_accents.lower()).strip()


def verifier_question(question):
    """Retourne le motif de refus, ou None si la question peut être traitée."""
    if not question or not question.strip():
        return "question vide"
    if len(question) > LONGUEUR_MAX:
        return f"question trop longue (plus de {LONGUEUR_MAX} caractères)"
    texte = normaliser(question)
    for motif, raison in MOTIFS_REFUS:
        if re.search(motif, texte):
            return raison
    return None


class Journal:
    """Journal JSON Lines de chaque question, appel d’outil, refus et validation."""

    def __init__(self, chemin):
        self.chemin = chemin

    def ecrire(self, evenement, **champs):
        if self.chemin is None:
            return
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        ligne = {"horodatage": datetime.now(timezone.utc).isoformat(timespec="seconds"), "evenement": evenement, **champs}
        with self.chemin.open("a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(ligne, ensure_ascii=False, default=str) + "\n")


def creer_table_recommandations(connexion):
    connexion.execute("""
        CREATE TABLE IF NOT EXISTS recommandations (
            id INTEGER PRIMARY KEY,
            session TEXT NOT NULL,
            minute TEXT NOT NULL,
            proposition TEXT NOT NULL,
            statut TEXT NOT NULL DEFAULT 'en_attente',
            operateur TEXT,
            commentaire TEXT,
            cree_le TEXT NOT NULL,
            decide_le TEXT
        )
    """)


def enregistrer_recommandation(connexion, session, minute, proposition):
    """Une recommandation n’est jamais appliquée : elle attend la décision d’un opérateur."""
    creer_table_recommandations(connexion)
    curseur = connexion.execute(
        "INSERT INTO recommandations(session, minute, proposition, cree_le) VALUES (?, ?, ?, ?)",
        (session, minute, json.dumps(proposition, ensure_ascii=False),
         datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    return curseur.lastrowid


def valider_recommandation(connexion, identifiant, decision, operateur, commentaire=""):
    if decision not in DECISIONS:
        raise ValueError("La décision doit être « accepter » ou « refuser ».")
    if not operateur or not operateur.strip():
        raise ValueError("Le nom de l’opérateur est obligatoire.")
    creer_table_recommandations(connexion)
    ligne = connexion.execute("SELECT statut FROM recommandations WHERE id = ?", (identifiant,)).fetchone()
    if ligne is None:
        raise ValueError(f"Recommandation {identifiant} introuvable.")
    if ligne[0] != "en_attente":
        raise ValueError(f"Recommandation {identifiant} déjà traitée ({ligne[0]}).")
    connexion.execute(
        "UPDATE recommandations SET statut = ?, operateur = ?, commentaire = ?, decide_le = ? WHERE id = ?",
        (DECISIONS[decision], operateur.strip(), commentaire,
         datetime.now(timezone.utc).isoformat(timespec="seconds"), identifiant),
    )
    return DECISIONS[decision]


def lister_recommandations(connexion):
    creer_table_recommandations(connexion)
    return connexion.execute(
        "SELECT id, session, minute, statut, operateur, cree_le, decide_le FROM recommandations ORDER BY id"
    ).fetchall()


def recommandations_detaillees(connexion, limite=20):
    """Recommandations avec leur proposition, les plus récentes d’abord."""
    creer_table_recommandations(connexion)
    lignes = connexion.execute(
        "SELECT id, minute, proposition, statut, operateur, decide_le FROM recommandations ORDER BY id DESC LIMIT ?",
        (limite,),
    ).fetchall()
    return [
        {"id": i, "minute": m, "proposition": json.loads(p), "statut": s, "operateur": o, "decide_le": d}
        for i, m, p, s, o, d in lignes
    ]


def lire_journal(chemin, limite=12):
    """Derniers événements du journal, les plus récents d’abord."""
    if chemin is None or not chemin.exists():
        return []
    with chemin.open(encoding="utf-8") as fichier:
        lignes = fichier.readlines()[-limite:]
    evenements = []
    for ligne in reversed(lignes):
        try:
            evenements.append(json.loads(ligne))
        except ValueError:
            continue
    return evenements
