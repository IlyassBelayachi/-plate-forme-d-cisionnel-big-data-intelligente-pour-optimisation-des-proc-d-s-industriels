"""Secours : publie le flux directement avec un producteur Python. La voie normale est Kafka Connect (simuler_capteurs.py)."""
import argparse
import csv
import json
import sys
import time
from datetime import datetime, timezone

from confluent_kafka import Producer

CSV = "/app/data/raw/continuous_factory_process.csv"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--topic", default="process_events")
    p.add_argument("--bootstrap", default="kafka:9093")
    p.add_argument("--start", type=int, default=11270)
    p.add_argument("--max", type=int, default=0, help="0 = tout envoyer")
    p.add_argument("--rate", type=float, default=20.0, help="evenements par seconde")
    a = p.parse_args()

    livres = [0]
    echecs = []

    def rapport(err, msg):
        if err is not None:
            echecs.append(str(err))
        else:
            livres[0] += 1

    producer = Producer({"bootstrap.servers": a.bootstrap, "message.timeout.ms": 15000})
    envoyes = 0
    with open(CSV, newline="", encoding="utf-8-sig") as f:
        for seq, ligne in enumerate(csv.DictReader(f)):
            if seq < a.start:
                continue
            if a.max and envoyes >= a.max:
                break
            event = {k.replace(".", "_"): v for k, v in ligne.items()}
            event["event_seq"] = seq
            event["source"] = "simulated_replay"
            event["emit_ts"] = datetime.now(timezone.utc).isoformat()
            producer.produce(a.topic, key=str(seq), value=json.dumps(event), callback=rapport)
            producer.poll(0)
            envoyes += 1
            if envoyes % 500 == 0:
                print(f"{envoyes} evenements mis en file | livres : {livres[0]} | echecs : {len(echecs)}",
                      flush=True)
            if a.rate > 0:
                time.sleep(1.0 / a.rate)

    restants = producer.flush(60)
    print(f"Livres a Kafka : {livres[0]} sur {envoyes} | echecs : {len(echecs)} | non livres : {restants}")
    if echecs or restants:
        print("ERREUR : verifiez que le conteneur kafka est demarre (docker compose ps)")
        sys.exit(1)
    print(f"Termine : {envoyes} evenements livres sur {a.topic}")


main()