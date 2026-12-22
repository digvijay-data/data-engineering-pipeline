FROM apache/airflow:3.4.1-python3.12

# rideflow and dbt live in their own environment, away from Airflow's pinned dependencies
USER root
RUN python3 -m venv /opt/rideflow-venv && chown -R airflow /opt/rideflow-venv \
    && mkdir -p /opt/rideflow/data /opt/airflow/state \
    && chown -R airflow /opt/rideflow /opt/airflow/state
USER airflow
WORKDIR /opt/rideflow
COPY --chown=airflow:0 pyproject.toml README.md ./
COPY --chown=airflow:0 src src
RUN /opt/rideflow-venv/bin/pip install --no-cache-dir ".[bigquery]"
COPY --chown=airflow:0 config config
COPY --chown=airflow:0 dbt dbt
COPY --chown=airflow:0 dags /opt/airflow/dags

ENV RIDEFLOW_HOME=/opt/rideflow \
    RIDEFLOW_BIN=/opt/rideflow-venv/bin/rideflow \
    AIRFLOW__CORE__LOAD_EXAMPLES=False \
    AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False
