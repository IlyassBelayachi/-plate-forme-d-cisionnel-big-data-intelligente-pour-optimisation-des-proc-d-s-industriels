FROM python:3.11-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pyspark==3.5.10 delta-spark==3.3.3 pandas
RUN pip install --no-cache-dir confluent-kafka==2.16.2
RUN pip install --no-cache-dir great-expectations==1.25.0
RUN pip install --no-cache-dir mlflow==3.18.0
RUN python -m venv /opt/airflow-venv \
    && /opt/airflow-venv/bin/pip install --no-cache-dir "apache-airflow==3.1.8" \
       --constraint https://raw.githubusercontent.com/apache/airflow/constraints-3.1.8/constraints-3.11.txt
RUN pip install --no-cache-dir psycopg2-binary==2.9.13
ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
WORKDIR /app