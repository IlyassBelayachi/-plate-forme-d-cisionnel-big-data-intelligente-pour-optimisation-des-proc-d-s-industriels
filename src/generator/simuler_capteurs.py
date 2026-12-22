"""Simule les capteurs de la ligne : ajoute une mesure JSON par ligne dans data/flux/evenements.jsonl.

Le connecteur Kafka Connect `source-capteurs` lit ce fichier au fil de l'eau et publie
chaque ligne dans le topic `process_events`. Le script ne parle jamais à Kafka pour écrire ;
il lit seulement l'offset de fin du topic quand on lui demande d'attendre la livraison.
"""
import argparse
import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CSV = "/app/data/raw/continuous_factory_process.csv"
FICHIER = "/app/data/flux/evenements.jsonl"
PREMIERE_LIGNE_FLUX = 11270


def dernier_event_seq(fichier: Path) -> int:
    """Renvoie le dernier event_seq déjà écrit, ou -1, pour reprendre sans doublon."""
    if not fichier.exists() or fichier.stat().st_size == 0:
        return -1
    with fichier.open("rb") as f:
        f.seek(max(0, fichier.stat().st_size - 1_000_000))
        lignes = [ligne for ligne in f.read().splitlines() if ligne.strip()]
    for ligne in reversed(lignes):
        try:
            return int(json.loads(ligne)["event_seq"])
        except (ValueError, KeyError):
            continue
    return -1


def evenement(ligne: dict, seq: int) -> dict:
    event = {k.replace(".", "_"): v for k, v in ligne.items()}
    event["event_seq"] = seq
    event["source"] = "simulated_replay"
    event["emit_ts"] = datetime.now(timezone.utc).isoformat()
    return event


def offset_fin(bootstrap: str, topic: str) -> int:
    from confluent_kafka import Consumer, TopicPartition

    consommateur = Consumer({"bootstrap.servers": bootstrap, "group.id": "verif-simulateur"})
    try:
        _, haut = consommateur.get_watermark_offsets(TopicPartition(topic, 0), timeout=10)
        return haut
    finally:
        consommateur.close()


def attendre_livraison(bootstrap: str, topic: str, attendu: int, delai: int) -> None:
    fin = time.time() + delai
    livres = 0
    while time.time() < fin:
        try:
            livres = offset_fin(bootstrap, topic)
        except Exception as erreur:  # topic pas encore créé ou broker en démarrage
            print(f"En attente de Kafka : {erreur}", flush=True)
        if livres >= attendu:
            print(f"Kafka Connect a publié {livres} messages dans {topic}.")
            return
        time.sleep(2)
    print(f"ERREUR : {livres} messages dans {topic} sur {attendu} attendus après {delai} s. "
          "Vérifier : docker compose logs kafka-connect")
    sys.exit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", default=CSV)
    p.add_argument("--fichier", default=FICHIER)
    p.add_argument("--start", type=int, default=PREMIERE_LIGNE_FLUX)
    p.add_argument("--max", type=int, default=0, help="0 = toutes les lignes restantes")
    p.add_argument("--rate", type=float, default=20.0, help="mesures par seconde (0 = sans pause)")
    p.add_argument("--attendre", action="store_true",
                   help="attendre que Kafka Connect ait tout publié dans le topic")
    p.add_argument("--topic", default="process_events")
    p.add_argument("--bootstrap", default="kafka:9093")
    p.add_argument("--delai", type=int, default=300)
    a = p.parse_args()

    fichier = Path(a.fichier)
    fichier.parent.mkdir(parents=True, exist_ok=True)
    deja = dernier_event_seq(fichier)
    if deja >= a.start:
        print(f"Reprise après event_seq {deja} (lignes déjà écrites ignorées).")

    ecrits = 0
    with open(a.csv, newline="", encoding="utf-8-sig") as source, fichier.open("a", encoding="utf-8") as sortie:
        for seq, ligne in enumerate(csv.DictReader(source)):
            if seq < a.start or seq <= deja:
                continue
            if a.max and ecrits >= a.max:
                break
            sortie.write(json.dumps(evenement(ligne, seq)) + "\n")
            sortie.flush()
            ecrits += 1
            if ecrits % 500 == 0:
                print(f"{ecrits} mesures écrites", flush=True)
            if a.rate > 0:
                time.sleep(1.0 / a.rate)

    total = sum(1 for ligne in fichier.open(encoding="utf-8") if ligne.strip())
    print(f"{ecrits} nouvelles mesures écrites, {total} au total dans {fichier}.")
    if a.attendre:
        attendre_livraison(a.bootstrap, a.topic, total, a.delai)


if __name__ == "__main__":
    main()
