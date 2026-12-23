"""Releve regulierement le nombre de messages du topic Kafka et l'enregistre dans
PostgreSQL (table stream_metrics) pour la supervision temps reel dans Grafana."""
import argparse
import os
import sys
import time

import psycopg2
from confluent_kafka import Consumer, KafkaException, TopicPartition

sys.path.append("/app/src")
from governance.catalogue import appliquer_droits, mot_de_passe_lecteur  # noqa: E402


def connexion():
    con = psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "postgres"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        dbname=os.environ.get("POSTGRES_DB", "bigdata"),
        user=os.environ.get("POSTGRES_USER", "bigdata"),
        password=os.environ["POSTGRES_PASSWORD"],
    )
    con.autocommit = True
    return con


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--topic", default="process_events")
    p.add_argument("--bootstrap", default="kafka:9093")
    p.add_argument("--intervalle", type=float, default=5.0, help="secondes entre deux releves")
    p.add_argument("--duree", type=float, default=0, help="duree totale en secondes (0 = sans fin)")
    a = p.parse_args()

    consumer = Consumer({"bootstrap.servers": a.bootstrap, "group.id": "monitor-debit",
                         "enable.auto.commit": False})
    con = connexion()
    cur = con.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS stream_metrics (
                       ts timestamptz DEFAULT now(), topic text, messages_total bigint)""")
    appliquer_droits(cur, mot_de_passe_lecteur())  # Grafana lit stream_metrics en lecture seule
    debut = time.time()
    print(f"Supervision du topic {a.topic} toutes les {a.intervalle} s (Ctrl+C pour arreter)", flush=True)
    try:
        while True:
            try:
                _, haut = consumer.get_watermark_offsets(TopicPartition(a.topic, 0), timeout=5)
                cur.execute("INSERT INTO stream_metrics (topic, messages_total) VALUES (%s, %s)",
                            (a.topic, haut))
                print(f"{time.strftime('%H:%M:%S')}  messages dans {a.topic} : {haut}", flush=True)
            except KafkaException as e:
                print(f"Kafka indisponible : {e}", flush=True)
            if a.duree and time.time() - debut >= a.duree:
                break
            time.sleep(a.intervalle)
    except KeyboardInterrupt:
        pass
    consumer.close()


if __name__ == "__main__":
    main()