# Image du lake (volet 2) : Spark 3.5 + Delta Lake 3.2 + accès MinIO (S3A) + JDBC PostgreSQL.
# Les jars sont téléchargés une fois à la construction (pas de téléchargement au démarrage).
# Debian 12 (bookworm) épinglée : python:3.12-slim est passée à Debian 13, qui ne fournit plus Java 17.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Jars versions alignées sur Spark 3.5.1 / Hadoop 3.3.4 (le Kafka sert au streaming, étape suivante du volet 2).
ARG MVN=https://repo1.maven.org/maven2
RUN JARS=$(python -c "import pyspark,os;print(os.path.join(os.path.dirname(pyspark.__file__),'jars'))") && cd "$JARS" && \
    for f in \
      io/delta/delta-spark_2.12/3.2.0/delta-spark_2.12-3.2.0.jar \
      io/delta/delta-storage/3.2.0/delta-storage-3.2.0.jar \
      org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar \
      com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar \
      org/postgresql/postgresql/42.7.3/postgresql-42.7.3.jar \
      org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.1/spark-sql-kafka-0-10_2.12-3.5.1.jar \
      org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.1/spark-token-provider-kafka-0-10_2.12-3.5.1.jar \
      org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar \
      org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar ; \
    do curl -fsSL -O "$MVN/$f" ; done

COPY fragrancia_lake ./fragrancia_lake

# Job éphémère (docker compose run) : il écrit les docs générées dans un dossier monté depuis le dépôt.
CMD ["python", "-m", "fragrancia_lake.jobs.run_batch"]
