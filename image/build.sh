#!/bin/bash
# Build a flashable DietPi image with clei-frame preinstalled.
#
#   ./image/build.sh                 build the package if needed, then the image
#   ./image/build.sh --deb PATH      use an existing package
#   ./image/build.sh --dev           SSH on with your ~/.ssh key, image named -dev
#   ./image/build.sh --armv8         build for Pi 2/3/4 and Zero 2 WH instead
#   ./image/build.sh --keep-work     keep the uncompressed image
#
# The host needs Docker and ARM emulation. The script re-executes itself inside
# a privileged container, because loop mounts and chroot need it; everything
# after the first checks happens there.
#
# Output: build/image/clei-frame_<version>_DietPi_RPi1-ARMv6-Trixie.img.xz
#         and a .sha256 next to it. Both are build outputs and stay uncommitted.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
IMAGE_DIR=$REPO/image
WORK=${CLEI_FRAME_IMAGE_WORK:-$REPO/build/image}
TOOLBOX=clei-frame-image-tools

# The base is pinned by date, checksum and signing key (T23). Bump the pair
# together, never just the URL.
ARM=${CLEI_FRAME_ARM:-armv6}
BASE_KEY=974105F494304547F1A9E5E00442B9ADE65643FE
GROW_SIZE=3G

log() { printf '\n=== %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

inside=0
deb=
keep=0
dev=0
ssh_key=
while [ $# -gt 0 ]; do
    case $1 in
        --inside) inside=1; shift ;;
        --deb) deb=${2:?--deb needs a path}; shift 2 ;;
        --keep-work) keep=1; shift ;;
        --dev) dev=1; shift ;;
        --armv8) ARM=armv8; shift ;;
        --ssh-key) ssh_key=${2:?--ssh-key needs a path}; shift 2 ;;
        -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done

# Inside the container the repository is mounted read-only; all work happens
# in the writable /work mount.
[ "$inside" -eq 1 ] && WORK=/work

case $ARM in
    armv6)
        BASE_NAME=DietPi_RPi1-ARMv6-Trixie
        BASE_DATE=2026-11-23
        BASE_SHA256=9cc2b7bb651a06cd6bcf60c9d76c1952fc25d8e562131b5a366f91a469e98f08
        EMULATOR=qemu-arm
        ;;
    armv8)
        # Covers Pi 2/3/4 and the Zero 2 WH.
        BASE_NAME=DietPi_RPi234-ARMv8-Trixie
        BASE_DATE=2026-11-22
        BASE_SHA256=eb60e9b6afe90ee1173ed03cd9115c09da93b902a846d1ee25366f37ade56779
        EMULATOR=qemu-aarch64
        ;;
    *) die "unknown architecture $ARM" ;;
esac
BASE_URL=https://dietpi.com/downloads/images/$BASE_NAME.img.xz

# -- on the host: prepare the container and re-execute inside it -------------

if [ "$inside" -eq 0 ]; then
    command -v docker >/dev/null || die "docker is required"

    if [ ! -e "/proc/sys/fs/binfmt_misc/$EMULATOR" ]; then
        die "ARM emulation ($EMULATOR) is not registered; run:
  docker run --rm --privileged tonistiigi/binfmt --install $([ "$ARM" = armv6 ] && echo arm || echo arm64)"
    fi

    if [ -z "$deb" ]; then
        deb=$(ls -t "$REPO"/clei-frame_*_all.deb 2>/dev/null | head -1 || true)
        if [ -z "$deb" ]; then
            log "building the package"
            (cd "$REPO" && make deb)
            deb=$(ls -t "$REPO"/clei-frame_*_all.deb | head -1)
        fi
    fi
    [ -f "$deb" ] || die "no package at $deb"

    if (( dev )); then
        if [ -z "$ssh_key" ]; then
            ssh_key=$(ls "$HOME"/.ssh/id_*.pub 2>/dev/null | head -1 || true)
        fi
        [ -n "$ssh_key" ] && [ -f "$ssh_key" ] \
            || die "--dev needs a public key: pass --ssh-key PATH or create ~/.ssh/id_*.pub"
        cp "$ssh_key" "$WORK/dev-authorized_keys"
    fi

    mkdir -p "$WORK"
    cp "$deb" "$WORK/"

    # Built every run: layer caching makes it cheap, and a stale toolbox image
    # was how gnupg went missing once.
    docker build -q -t "$TOOLBOX" -f "$IMAGE_DIR/tools.Dockerfile" "$IMAGE_DIR" >/dev/null

    args=(--inside)
    (( keep )) && args+=(--keep-work)
    status=0
    docker run --rm --privileged \
        -v /dev:/dev \
        -v "$REPO":/repo:ro \
        -v "$WORK":/work \
        -e CLEI_FRAME_DEB="$(basename "$deb")" \
        -e CLEI_FRAME_DEV="$dev" \
        -e CLEI_FRAME_ARM="$ARM" \
        -e CLEI_FRAME_OWNER="$(id -u):$(id -g)" \
        "$TOOLBOX" bash /repo/image/build.sh "${args[@]}" || status=$?

    if [ "$status" -eq 0 ]; then
        newest=$(ls -t "$WORK"/clei-frame_*.img.xz | head -1)
        printf '\nimage:    %s\nchecksum: %s\n' "$newest" "$newest.sha256"
    fi
    exit "$status"
fi

# -- inside the container ----------------------------------------------------

DEB=/work/${CLEI_FRAME_DEB:?CLEI_FRAME_DEB is not set}
[ -f "$DEB" ] || die "missing package $DEB"
IMG=$WORK/clei-frame.img
MOUNT=$WORK/root
BASE_XZ=$WORK/$BASE_NAME.img.xz
BASE_ASC=$WORK/$BASE_NAME.img.xz.asc
DEV=${CLEI_FRAME_DEV:-0}
VERSION=$(dpkg-deb -f "$DEB" Version)
SUFFIX=
if (( DEV )); then SUFFIX=-dev; fi
OUT=$WORK/clei-frame_${VERSION}_${BASE_NAME}${SUFFIX}.img.xz

cleanup() {
    for path in "$MOUNT/tmp" "$MOUNT/var/log" "$MOUNT/dev/pts" "$MOUNT/dev" "$MOUNT/proc" "$MOUNT/sys"; do
        umount -R "$path" 2>/dev/null || true
    done
    umount -R "$MOUNT" 2>/dev/null || true
    [ -n "${LOOP:-}" ] && losetup -d "$LOOP" 2>/dev/null || true
}
trap cleanup EXIT

# -- base image: download, checksum, signature -------------------------------

log "base image $BASE_NAME ($BASE_DATE)"
# A cached copy from an older pin (DietPi rebuilds images in place) must not
# be used silently: drop it and fetch the one the pin names.
if [ -f "$BASE_XZ" ] && ! echo "$BASE_SHA256  $BASE_XZ" | sha256sum -c - >/dev/null 2>&1; then
    echo "cached base does not match the pin; downloading it again"
    rm -f "$BASE_XZ" "$BASE_ASC"
fi
if [ ! -f "$BASE_XZ" ]; then
    curl -fL --retry 3 -o "$BASE_XZ.part" "$BASE_URL"
    mv "$BASE_XZ.part" "$BASE_XZ"
fi
echo "$BASE_SHA256  $BASE_XZ" | sha256sum -c -

[ -f "$BASE_ASC" ] || curl -fsSL -o "$BASE_ASC" "$BASE_URL.asc"
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
gpg --batch --quiet --import /repo/image/keys/dietpi.asc
fingerprint=$(gpg --batch --with-colons --fingerprint | awk -F: '/^fpr:/{print $10; exit}')
[ "$fingerprint" = "$BASE_KEY" ] || die "signing key is $fingerprint, expected $BASE_KEY"
gpg --batch --verify "$BASE_ASC" "$BASE_XZ"

# -- grow the root filesystem so the package fits ----------------------------

log "unpacking and growing the image"
rm -f "$IMG"
xz -dc "$BASE_XZ" > "$IMG"
truncate -s "$GROW_SIZE" "$IMG"
printf ', +\n' | sfdisk --force --no-reread -N 2 "$IMG" >/dev/null
LOOP=$(losetup -f --show -P "$IMG")
e2fsck -f -y "${LOOP}p2" >/dev/null
resize2fs "${LOOP}p2" >/dev/null

# -- install inside the image, under qemu-arm -------------------------------

log "mounting and installing"
mkdir -p "$MOUNT"/{proc,sys,dev,dev/pts,tmp,var/log}
mount "${LOOP}p2" "$MOUNT"
mount "${LOOP}p1" "$MOUNT/boot/firmware"
for dir in proc sys dev dev/pts; do mount --bind "/$dir" "$MOUNT/$dir"; done
# At boot these are tmpfs from fstab; apt's _apt user needs the 1777 /tmp.
mount -t tmpfs -o mode=1777,nodev,nosuid tmpfs "$MOUNT/tmp"
mount -t tmpfs -o size=50M,nodev,nosuid tmpfs "$MOUNT/var/log"
cp /etc/resolv.conf "$MOUNT/etc/resolv.conf"
install -m 0644 "$DEB" "$MOUNT/tmp/clei-frame.deb"

# Image-only files: SSH opt-in is a boot policy, not part of the .deb.
install -d "$MOUNT/usr/lib/clei-frame"
install -m 0755 /repo/image/rootfs/usr/lib/clei-frame/ssh-opt-in \
    "$MOUNT/usr/lib/clei-frame/ssh-opt-in"
install -m 0644 /repo/image/rootfs/etc/systemd/system/clei-frame-ssh-opt-in.service \
    "$MOUNT/etc/systemd/system/clei-frame-ssh-opt-in.service"
ln -sf /etc/systemd/system/clei-frame-ssh-opt-in.service \
    "$MOUNT/etc/systemd/system/multi-user.target.wants/clei-frame-ssh-opt-in.service"

if (( DEV )); then
    install -m 0600 /work/dev-authorized_keys "$MOUNT/boot/firmware/authorized_keys"
    : > "$MOUNT/boot/firmware/ssh"
fi

chroot "$MOUNT" /bin/bash -euxo pipefail -c '
    export DEBIAN_FRONTEND=noninteractive

    apt-get update -qq
    # bluez-firmware is a Recommends (T15); name it so a changed default
    # cannot silently drop the real Bluetooth address.
    apt-get install -y -qq /tmp/clei-frame.deb bluez bluez-firmware

    # The image is for a frame, and the build machine has no I2C bus to probe.
    CLEI_FRAME_ASSUME_WITTYPI=1 clei-frame-setup --apply

    # GPIO14 carries the Witty Pi TXD line; the serial console must not claim it.
    sed -i "s/^CONFIG_SERIAL_CONSOLE_ENABLE=1/CONFIG_SERIAL_CONSOLE_ENABLE=0/" /boot/dietpi.txt
    # No update check on the frame, and no survey.
    sed -i "s/^CONFIG_CHECK_DIETPI_UPDATES=1/CONFIG_CHECK_DIETPI_UPDATES=0/" /boot/dietpi.txt
    sed -i "s/^SURVEY_OPTED_IN=.*/SURVEY_OPTED_IN=-1/" /boot/dietpi.txt

    # Preinstalled image: the first boot only finalises (DietPi postboot 10->2).
    rm -f /etc/systemd/system/multi-user.target.wants/dietpi-firstboot.service
    echo 10 > /boot/dietpi/.install_stage

    # SSH is off unless the boot partition asks for it (M6-06), and it is
    # always key-only: "-s" makes Dropbear refuse passwords, so the base
    # default password is not usable over the network even when the
    # owner enables SSH. Console login keeps working for recovery.
    if [ -f /etc/default/dropbear ]; then
        sed -i "s/^#*DROPBEAR_EXTRA_ARGS=.*/DROPBEAR_EXTRA_ARGS=\"-s\"/" /etc/default/dropbear
    else
        echo "DROPBEAR_EXTRA_ARGS=\"-s\"" > /etc/default/dropbear
    fi
    # Its unit has no key generation and the base ships shared keys, so both
    # the enablement and the keys go; ssh-opt-in starts it and makes new keys.
    rm -f /etc/systemd/system/multi-user.target.wants/dropbear.service
    rm -rf /etc/dropbear

    # Unique per device: systemd regenerates an empty machine-id at first boot.
    : > /etc/machine-id
    rm -f /var/lib/dbus/machine-id /etc/ssh/ssh_host_*

    apt-get clean
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* /var/tmp/* /root/.bash_history

    # -- checks: the image says what it is, and the daemon runs -------------
    test "$(cat /boot/dietpi/.install_stage)" = 10
    test -L /etc/systemd/system/multi-user.target.wants/clei-frame.service
    test -L /etc/systemd/system/multi-user.target.wants/clei-frame-ssh-opt-in.service
    test -x /usr/lib/clei-frame/ssh-opt-in
    test ! -e /etc/systemd/system/multi-user.target.wants/dietpi-firstboot.service
    test ! -d /etc/dropbear
    grep -q "^DROPBEAR_EXTRA_ARGS=.*-s" /etc/default/dropbear
    if [ "${CLEI_FRAME_DEV:-0}" = 1 ]; then
        test -e /boot/firmware/ssh
        test -s /boot/firmware/authorized_keys
    else
        test ! -e /boot/firmware/ssh
        test ! -e /boot/firmware/authorized_keys
    fi
    test "$(wc -c < /etc/machine-id)" -eq 0
    test -z "$(ls -A /var/lib/apt/lists)"
    CLEI_FRAME_ASSUME_WITTYPI=1 clei-frame-setup --check
    grep -q "^CONFIG_SERIAL_CONSOLE_ENABLE=0" /boot/dietpi.txt
    grep -q "^dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on" /boot/firmware/config.txt

    export CLEI_FRAME_ROOT=/tmp/cf-image-check CLEI_FRAME_PAIRING_CODE=123456
    /usr/bin/clei-frame --sim --skip-ready > /tmp/cf-image.log 2>&1 &
    pid=$!
    # Poll the endpoint itself: the log line is truthful now, but a loaded
    # runner can still be between the bind and accepting connections.
    for _ in $(seq 1 60); do
        curl -fsS http://127.0.0.1:8080/v1/info >/dev/null 2>&1 && break
        sleep 1
    done
    if ! curl -fsS http://127.0.0.1:8080/v1/info >/dev/null; then
        cat /tmp/cf-image.log
        exit 1
    fi
    kill $pid 2>/dev/null || true
    wait $pid 2>/dev/null || true
    rm -rf /tmp/cf-image-check /tmp/cf-image.log
'

# -- shrink, so the archive is not 3 GiB ------------------------------------

log "shrinking"
cleanup
LOOP=

# Reattach only to shrink the filesystem, then detach before rewriting the table.
LOOP=$(losetup -f --show -P "$IMG")
e2fsck -f -y "${LOOP}p2" >/dev/null
resize2fs -M "${LOOP}p2" >/dev/null
sectors=$(dumpe2fs -h "${LOOP}p2" 2>/dev/null | awk -F: '/Block count/ {print $2}' | tr -d " ")
block_size=$(dumpe2fs -h "${LOOP}p2" 2>/dev/null | awk -F: '/Block size/ {print $2}' | tr -d " ")
losetup -d "$LOOP"
LOOP=

fs_sectors=$(( sectors * block_size / 512 ))
read -r part_start part_size < <(sfdisk -d "$IMG" | sed -n "s/.*start=[[:space:]]*\\([0-9]*\\), size=[[:space:]]*\\([0-9]*\\).*/\\1 \\2/p" | tail -1)
[ "$fs_sectors" -le "$part_size" ] || die "filesystem ($fs_sectors) larger than its partition ($part_size)"
printf 'start=%s, size=%s, type=83\n' "$part_start" "$fs_sectors" \
    | sfdisk --force --no-reread -N 2 "$IMG" >/dev/null
truncate -s "$(( (part_start + fs_sectors) * 512 ))" "$IMG"

# The shrunk image must still be a valid filesystem with our pieces in it.
LOOP=$(losetup -f --show -P "$IMG")
mount -o ro "${LOOP}p2" "$MOUNT"
mount -o ro "${LOOP}p1" "$MOUNT/boot/firmware"
test -x "$MOUNT/usr/bin/clei-frame"
test "$(cat "$MOUNT/boot/dietpi/.install_stage")" = 10
test -f "$MOUNT/usr/lib/systemd/system/clei-frame.service"
umount -R "$MOUNT"
losetup -d "$LOOP"
LOOP=

# -- compress and checksum --------------------------------------------------

log "compressing"
rm -f "$OUT"
xz -T0 -6 -c "$IMG" > "$OUT"
(cd "$WORK" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")

if (( ! keep )); then
    rm -f "$IMG"
    rm -rf "$MOUNT"
fi
rm -rf "${GNUPGHOME:-}"

if [ -n "${CLEI_FRAME_OWNER:-}" ]; then
    # The container runs as root; leave the host user owning the outputs.
    chown -R "$CLEI_FRAME_OWNER" /work
fi

log "done"
ls -lh "$OUT" "$OUT.sha256"
cat "$OUT.sha256"
