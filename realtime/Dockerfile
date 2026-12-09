# Image du temps réel (volet 4) : Spark 3.5 + connecteur Kafka, relais de l'outbox, simulateur, vérification.
# Debian 12 (bookworm) épinglée : python:3.12-slim est passée à Debian 13, qui ne fournit plus Java 17.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Connecteur Kafka de Spark, téléchargé à la construction (pas au démarrage) ; versions alignées sur Spark 3.5.1.
ARG MVN=https://repo1.maven.org/maven2
RUN JARS=$(python -c "import pyspark,os;print(os.path.join(os.path.dirname(pyspark.__file__),'jars'))") && cd "$JARS" && \
    for f in \
      org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.1/spark-sql-kafka-0-10_2.12-3.5.1.jar \
      org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.1/spark-token-provider-kafka-0-10_2.12-3.5.1.jar \
      org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar \
      org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar ; \
    do curl -fsSL -O "$MVN/$f" ; done

COPY fragrancia_realtime ./fragrancia_realtime

# Les checkpoints (volume Docker) appartiennent à cet utilisateur : le job ne tourne pas en root.
RUN useradd --system --create-home appuser && mkdir -p /checkpoints && chown appuser /checkpoints
USER appuser

CMD ["python", "-m", "fragrancia_realtime.job"]
