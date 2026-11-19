# Development and CI container.
#
# It exists so that the backend is developed and tested against exactly the
# Debian 13 (trixie) libraries it will run with on the frame, instead of
# whatever Python happens to be installed on the host.
#
#   docker build -f devcontainer/Dockerfile -t clei-frame-dev .
#
# The runtime dependency list is shared with the Debian package through
# backend/apt-dependencies.txt.

FROM debian:trixie

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY backend/apt-dependencies.txt /tmp/apt-dependencies.txt

# Runtime libraries: everything the installed backend imports.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      $(grep -vE '^[[:space:]]*(#|$)' /tmp/apt-dependencies.txt) \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /tmp/apt-dependencies.txt

# Development and packaging tools.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential \
      ca-certificates \
      debhelper \
      dh-python \
      fakeroot \
      lintian \
      make \
      python3-httpx \
      python3-mypy \
      python3-pip \
      python3-pytest \
      python3-pytest-asyncio \
      python3-venv \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

# Fail the build if the dependency list and the imports drift apart.
RUN python3 -c "\
import dbus_fast, gpiod, numpy, PIL, pydantic, qrcode, smbus2, spidev, \
       starlette, tomli_w, uvicorn, yaml, zeroconf, cryptography"

# ruff is not packaged in Debian 13, so it lives in a venv here. It is a
# development tool only and never ships in the .deb. Only the binary is
# exposed, so that `python3` keeps resolving to the Debian interpreter.
RUN python3 -m venv /opt/devtools \
 && /opt/devtools/bin/pip install --no-cache-dir ruff==0.15.20 \
 && ln -s /opt/devtools/bin/ruff /usr/local/bin/ruff

WORKDIR /src
