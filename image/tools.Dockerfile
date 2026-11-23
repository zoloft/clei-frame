# Tools for image/build.sh. Not the runtime: this only prepares the image.
#
#   docker build -t clei-frame-image-tools -f image/tools.Dockerfile image/
#
# The container runs privileged because loop mounts and chroot need it.
FROM debian:trixie

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      dosfstools \
      e2fsprogs \
      fdisk \
      gnupg \
      rsync \
      xz-utils \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*
