FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ARG CURSOR_SDK_VERSION=1.6.0
ARG INSTALL_CURSOR_SDK_FROM_VENDOR=0
ARG INSTALL_CURSOR_SDK_FROM_WHEELHOUSE=0

COPY vendor/ /tmp/vendor/
COPY wheelhouse/ /tmp/wheelhouse/
COPY requirements.lock /tmp/requirements.lock

RUN if [ "${INSTALL_CURSOR_SDK_FROM_VENDOR}" = "1" ]; then \
        site_packages="$(python -c 'import site; print(site.getsitepackages()[0])')" \
        && cp -a /tmp/vendor/. "${site_packages}/"; \
    elif [ "${INSTALL_CURSOR_SDK_FROM_WHEELHOUSE}" = "1" ]; then \
        python -m pip install --no-index --find-links /tmp/wheelhouse --require-hashes -r /tmp/requirements.lock; \
    else \
        apt-get update \
        && apt-get install --no-install-recommends --yes ca-certificates \
        && rm -rf /var/lib/apt/lists/* \
        && python -m pip install --no-cache-dir "cursor-sdk==${CURSOR_SDK_VERSION}"; \
    fi \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/app --shell /usr/sbin/nologin app

WORKDIR /provider
COPY provider_entrypoint.py /provider/provider_entrypoint.py
COPY egress_gateway.py /provider/egress_gateway.py

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOME=/tmp

USER 10001:10001
ENTRYPOINT ["python", "/provider/provider_entrypoint.py"]
