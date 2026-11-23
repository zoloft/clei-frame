# Images

Flashable DietPi images with `clei-frame` preinstalled. This directory starts
as the M6-03 spike: the method is proven, the release pipeline is M6-04.

## What was proven, 2026-11-23

A pinned DietPi ARMv6 image can be prepared on an x86 machine, without
hardware, so that the first boot on the frame only finalises:

| Step | Result |
| --- | --- |
| Base image booted in a chroot under `qemu-arm` | package installs, daemon runs |
| `clei-frame` and its dependencies installed | `dpkg-query` reports `0.1.0 install ok installed` |
| Daemon started with `--sim` under emulation | identity `eink-<short-id>`, `GET /v1/info` → `200` |
| Boot configuration applied | SPI, I2C, no chip select, Witty Pi TXD overlay |
| First boot marked | `.install_stage` = `10`; `dietpi-firstboot` disabled |

The daemon is really ARMv6 code running under emulation, not just an import:
it starts its worker, creates the control socket, opens the HTTP port and
answers the API.

## Base image

| | |
| --- | --- |
| Image | `DietPi_RPi1-ARMv6-Trixie.img.xz` |
| Source | <https://dietpi.com/downloads/images/> |
| SHA-256 | `f95e0315df7d28d3514aaa03fd28759d5afd4666d7b3a358dd9269bdde93f79e` |
| Unpacked | 979 MiB, MBR: 128 MiB FAT boot + 850 MiB ext4 root |
| Debian | 13 (trixie), DietPi 9.x |

M6-04 must pin this by date **and** verify the detached signature
(`.img.xz.asc`) as well as the checksum; the checksum file comes from the same
server, so it is not proof on its own.

## How DietPi's preinstalled editions work

A normal image boots at `.install_stage` = `-1`: `dietpi-firstboot` applies
`dietpi.txt`, resets the machine ID and SSH keys, then sets stage `0`; the
first login runs `dietpi-update` (stage `1`) and `dietpi-software` (stage `2`).

A preinstalled edition has already done that work at build time and ships
stage `10`. `dietpi-postboot` then creates the swap file, runs the survey,
switches to stage `2`, and the system continues as a normal boot. The first
boot still resizes the filesystem to the card (`dietpi-fs_partition_resize`
is already enabled in `local-fs.target.wants`).

The build must therefore **disable `dietpi-firstboot`**, or the first boot
would reset the machine ID again and overwrite the settings applied here.

## The spike recipe

Run on a host with Docker access; `qemu-arm` is registered through
`tonistiigi/binfmt`. Everything after the download happens inside a
privileged container, because loop mounts and chroot need it.

1. Register ARM emulation if `/proc/sys/fs/binfmt_misc/qemu-arm` is absent:

   ```sh
   docker run --rm --privileged tonistiigi/binfmt --install arm
   ```

2. Download and verify the image, then work on a copy:

   ```sh
   xz -dk DietPi_RPi1-ARMv6-Trixie.img.xz
   sha256sum -c DietPi_RPi1-ARMv6-Trixie.img.xz.sha256
   cp DietPi_RPi1-ARMv6-Trixie.img work.img
   ```

3. Grow the root filesystem. The shipped root has only 19 MiB free; the
   package and its dependencies do not fit.

   ```sh
   truncate -s 3G work.img
   printf ', +\n' | sfdisk --force --no-reread -N 2 work.img
   losetup -fP work.img        # /dev/loopX
   e2fsck -f -y /dev/loopXp2
   resize2fs /dev/loopXp2      # 850 MiB -> 2.9 GiB, 2 GiB free
   ```

4. Mount both partitions and prepare a chroot:

   ```sh
   mount /dev/loopXp2 root
   mount /dev/loopXp1 root/boot/firmware
   for d in proc sys dev dev/pts; do mount --bind /$d root/$d; done
   mount -t tmpfs -o mode=1777,nodev,nosuid tmpfs root/tmp
   mount -t tmpfs -o size=50M tmpfs root/var/log
   cp /etc/resolv.conf root/etc/resolv.conf
   cp clei-frame_0.1.0_all.deb root/tmp/
   ```

   The tmpfs mounts are not optional. On a booted system `/tmp` and
   `/var/log` come from `fstab`; in a chroot the on-disk `/tmp` is `0755`, and
   `apt`'s `_apt` user fails with `Unable to mkstemp`.

5. Install and configure inside the chroot:

   ```sh
   chroot root /bin/bash -eux -c '
     export DEBIAN_FRONTEND=noninteractive
     apt-get update
     apt-get install -y /tmp/clei-frame.deb
     CLEI_FRAME_ASSUME_WITTYPI=1 clei-frame-setup --apply
     sed -i "s/^CONFIG_SERIAL_CONSOLE_ENABLE=1/CONFIG_SERIAL_CONSOLE_ENABLE=0/" /boot/dietpi.txt
   '
   ```

6. Mark it preinstalled, make it unique, and clean it:

   ```sh
   chroot root /bin/bash -eux -c '
     rm -f /etc/systemd/system/multi-user.target.wants/dietpi-firstboot.service
     echo 10 > /boot/dietpi/.install_stage
     sed -i "s/^CONFIG_CHECK_DIETPI_UPDATES=1/CONFIG_CHECK_DIETPI_UPDATES=0/" /boot/dietpi.txt
     : > /etc/machine-id
     rm -f /var/lib/dbus/machine-id /etc/ssh/ssh_host_* /etc/dropbear/*
     rm -f /etc/systemd/system/multi-user.target.wants/dropbear.service
     apt-get clean
     rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* /var/tmp/*
   '
   ```

7. Unmount and keep the image. M6-04 adds shrinking, compressing and
   checksums.

## Findings that shaped the package

The spike was worth running before writing `build.sh`:

- **The base root is 98% full.** Growing before installing is mandatory, and
  the release build has to shrink afterwards.
- **`clei-frame-setup` dropped SPI and I2C when the Witty Pi appeared.** The
  managed block was rebuilt from "lines not present outside the block", so
  lines that lived only inside the old block vanished. Fixed, with a
  regression test: apply without a board, then apply again with one, and all
  four lines survive.
- **A build machine has no I²C bus**, so the Witty Pi overlay was skipped.
  `CLEI_FRAME_ASSUME_WITTYPI=1` lets an image build include it; the package
  still probes on a real install.
- **GPIO14 is the Witty Pi's TXD line**, so the image disables DietPi's serial
  console (`CONFIG_SERIAL_CONSOLE_ENABLE=0`) rather than let it claim the pin.
- **The base image ships shared Dropbear host keys** and a default password.
  The image disables SSH and removes the keys; M6-06 owns the syntax for
  enabling it from the boot partition and the `-dev` variant.
- **`/tmp` and `/var/log` are boot-time tmpfs**, which a chroot does not get.

## Not done yet (M6-04 onwards)

- Shrink the root filesystem and truncate the image after the install.
- Compress, checksum, and verify the detached signature of the base image.
- Preset `dietpi.txt`: Wi-Fi country, hostname policy, no update check at
  boot, no serial console.
- First boot on a real card (M6-05) and the ARMv6 hands-on run (M6-07).
- ARMv8 image for the Zero 2 WH (M6-08).
