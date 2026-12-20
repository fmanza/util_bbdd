# Pruebas contra Oracle 11.2 (util_bbdd_bench_oracle11) con python-oracledb en modo thick: Instant Client 19c
# (las versiones 21c y 23ai ya no conectan con 11.2). Solo para pruebas locales; el repositorio se monta en /repo (ro).
FROM python:3.15-slim-bookworm

ARG IC_VERSION=19.33.0.0.0
ARG IC_DIR=1933000
RUN apt-get update \
 && apt-get install -y --no-install-recommends libaio1 unzip curl ca-certificates \
 && curl -fsSL "https://download.oracle.com/otn_software/linux/instantclient/${IC_DIR}/instantclient-basiclite-linux.x64-${IC_VERSION}dbru.zip" -o /tmp/ic.zip \
 && sha256sum /tmp/ic.zip \
 && unzip -q /tmp/ic.zip -d /opt/oracle \
 && rm /tmp/ic.zip \
 && echo /opt/oracle/instantclient_19_33 > /etc/ld.so.conf.d/oracle-instantclient.conf \
 && ldconfig \
 && apt-get purge -y unzip curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

# Mismas versiones que el venv de desarrollo (2026-12-20).
RUN pip install --no-cache-dir \
    "SQLAlchemy==2.1.10" "pandas==3.1.2" "numpy==2.5.5" "oracledb==26.2.0" \
    "openpyxl==3.1.5" "python-docx==1.2.0" "Jinja2==3.1.6" "networkx==3.7" "packaging" \
    "pytest==9.2.0" "pytest-asyncio==1.5.0" "aiosqlite==0.22.1"

ENV PYTHONPATH=/repo/src PYTHONDONTWRITEBYTECODE=1 ORACLE_CLIENT_LIB=/opt/oracle/instantclient_19_33
WORKDIR /repo
COPY run_thick.py /opt/run_thick.py
ENTRYPOINT ["python", "/opt/run_thick.py"]
