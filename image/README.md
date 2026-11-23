# Images

Flashable DietPi images with `clei-frame` preinstalled.

## Building

```sh
make image                 # build the package if needed, then the image
./image/build.sh --deb clei-frame_0.1.0_all.deb
./image/build.sh --keep-work
```

Outputs, in `build/image/` (ignored by git):

```
clei-frame_0.1.0_DietPi_RPi1-ARMv6-Trixie.img.xz
clei-frame_0.1.0_DietPi_RPi1-ARMv6-Trixie.img.xz.sha256
```

A build takes about ten minutes on a desktop: four of them are `apt` under
`qemu-arm`, the rest is compression. The compressed image is ~255 MiB; it
unpacks to 1.47 GiB and grows to the card on first boot.

Requirements on the build machine:

- Docker, with permission to run `--privileged` containers (loop mounts and
  chroot need it).
- ARM emulation registered once:

  ```sh
  docker run --rm --privileged tonistiigi/binfmt --install arm
  ```

The script re-executes itself inside `clei-frame-image-tools`
(`image/tools.Dockerfile`), so the tools it needs are pinned with the build.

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
| Image (ARMv6) | `DietPi_RPi1-ARMv6-Trixie.img.xz`, built 2026-11-23 |
| Image (ARMv8) | `DietPi_RPi234-ARMv8-Trixie.img.xz`, built 2026-11-22 |
| Source | <https://dietpi.com/downloads/images/> |
| SHA-256 (ARMv6) | `9cc2b7bb651a06cd6bcf60c9d76c1952fc25d8e562131b5a366f91a469e98f08` |
| SHA-256 (ARMv8) | `eb60e9b6afe90ee1173ed03cd9115c09da93b902a846d1ee25366f37ade56779` |
| Unpacked | 979 MiB, MBR: 128 MiB FAT boot + 850 MiB ext4 root |
| Debian | 13 (trixie), DietPi 9.x |

DietPi rebuilds these files in place under the same name; the ARMv6 image
changed on 2026-11-23. A build refuses a base whose hash does not match the
pin, and deliberately re-downloads rather than silently using a cached older
copy. Updating the pin means checking the new signature too.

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

## Releases

A version tag publishes the package and both images as a GitHub Release (D19):

```sh
git tag v0.1.0 && git push origin v0.1.0
```

The tag must match the version in `backend/debian/changelog`. The workflow
(`.github/workflows/release.yml`) builds the `.deb`, then the ARMv6 and ARMv8
images in parallel, verifies the image checksums, writes a combined
`SHA256SUMS`, and attaches everything to the release. The companion app
(Android, iOS, macOS) joins the same release from M9-02.

A manual `workflow_dispatch` runs the same build and preparation steps but
does not publish, which is how the pipeline is checked without spending a
version number.

## What the script does

1. Download the base image and verify it twice: SHA-256, then the detached
   signature against the vendored key in `image/keys/dietpi.asc`. The
   checksum alone would only prove the file matches a file on the same
   server. The key fingerprint is pinned in `build.sh`; changing the base
   means changing URL, checksum and key together.

2. Unpack and work on a copy:

   ```sh
   xz -dk DietPi_RPi1-ARMv6-Trixie.img.xz
   sha256sum -c DietPi_RPi1-ARMv6-Trixie.img.xz.sha256
   cp DietPi_RPi1-ARMv6-Trixie.img work.img
   ```

2. Grow the root filesystem. The shipped root has only 19 MiB free; the
   package and its dependencies do not fit.

   ```sh
   truncate -s 3G work.img
   printf ', +\n' | sfdisk --force --no-reread -N 2 work.img
   losetup -fP work.img        # /dev/loopX
   e2fsck -f -y /dev/loopXp2
   resize2fs /dev/loopXp2      # 850 MiB -> 2.9 GiB, 2 GiB free
   ```

3. Mount both partitions and prepare a chroot:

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

4. Install and configure inside the chroot.

   ```sh
   chroot root /bin/bash -eux -c '
     export DEBIAN_FRONTEND=noninteractive
     apt-get update
     apt-get install -y /tmp/clei-frame.deb
     CLEI_FRAME_ASSUME_WITTYPI=1 clei-frame-setup --apply
     sed -i "s/^CONFIG_SERIAL_CONSOLE_ENABLE=1/CONFIG_SERIAL_CONSOLE_ENABLE=0/" /boot/dietpi.txt
   '
   ```

5. Mark it preinstalled, make it unique, and clean it.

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

6. Unmount, shrink the filesystem to its minimum, rewrite the partition
   table to match, truncate the file, compress it with `xz` and write the
   SHA-256 next to it. A read-only mount of the result checks that the
   package, the service unit and stage `10` survived the shrink.

7. Run the daemon inside the image under `qemu-arm` and require
   `GET /v1/info` to answer before the image is accepted.

## SSH

Release images boot with SSH **off**. There is no password login in any case:
Dropbear runs with `-s`, and nothing else on the network accepts a password.

To turn it on, put two files at the root of the boot partition (the FAT
partition that mounts on your computer when the card is inserted):

```
ssh                     an empty file, the switch
authorized_keys         one or more public keys, one per line
```

At the next boot `ssh-opt-in` generates fresh host keys for that device,
installs the keys for `root`, and starts Dropbear. Removing `ssh` turns it off
again on the following boot. Without `authorized_keys`, SSH starts but nobody
can log in, which is the safe failure.

Console login still uses DietPi's default password; change it on a new frame
if physical access matters. It is not reachable over the network.

Development images (`./image/build.sh --dev`, or `--ssh-key PATH`) pre-seed
`ssh` and `authorized_keys` with the building user's public key, and are named
`...-dev.img.xz`. They still refuse password logins.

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

## Not done yet

- First boot on a real card (M6-05); everything above is proven under
  emulation, not on the Pi's bootloader.
- Pre-seeding Wi-Fi through `dietpi-wifi.txt` is **not** applied: DietPi does
  that in its first-boot service, which a preinstalled image disables. M6-05
  has to decide how the preseed works, or say it does not.
- The first boot after flipping the `ssh` file is untested on hardware, like
  the rest of the first boot (M6-05).
- ARMv8 image for the Zero 2 WH (M6-08); then the hands-on ARMv6 run (M6-07).
- Reproducible builds: the base is pinned, but `apt` still resolves moving
  package versions and file timestamps differ, so two builds do not produce
  the same checksum. M6-09 should record the package set (or pin it) before
  publishing checksums as a release artifact.
