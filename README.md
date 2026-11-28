# bootc-desktop

A GNOME Wayland desktop shipped as a bootable OCI container image, built on
Fedora Silverblue with [bootc](https://bootc-dev.github.io/bootc/).

This repository is both a working example and an explainer. It covers what
bootc is, how a container image becomes a machine you can boot, and how the
same image keeps that machine updated afterwards.

## What bootc is

bootc ("bootable containers") treats an entire operating system as an OCI
container image: kernel, initramfs, systemd, drivers, desktop environment and
your own packages, all built from a `Containerfile` with ordinary container
tooling.

The important nuance: **the container image is the packaging and transport
format, not the runtime.** An installed bootc system does not run inside a
container. It boots natively on the hardware (or in a VM) like any other Linux
install. GRUB loads the kernel, systemd starts as PID 1, GDM starts GNOME
Shell as a Wayland compositor, and the GPU is driven directly. Podman is not
involved at runtime at all.

What the container format buys you:

- **Building** uses tools everyone already knows (`podman build`, `docker
  build`, buildah, any CI system).
- **Shipping** uses any OCI registry (ghcr.io, quay.io, GitLab, Harbor). No
  custom update server is needed.
- **Inspecting** works before anything boots: `podman run -it <image> bash`
  drops you into the exact userspace that will be installed.
- **Updating** is pulling a newer image. The machine stages it next to the
  running OS and switches to it on the next reboot, with the previous
  version kept for rollback.

Under the hood bootc stores deployments with ostree and composefs, which is
what makes the updates atomic and the rollback instant.

## The filesystem on an installed system

| Path | Behavior |
|------|----------|
| `/usr` | Read-only, comes entirely from the image. Replaced wholesale on update. |
| `/etc` | Three-way merge: image defaults plus whatever you changed locally. |
| `/var` | Persistent machine state, never touched by updates. |
| `/home` | Lives under `/var/home`, persistent. |

This is why image-owned configuration belongs under `/usr` (for example
`/usr/lib/systemd`, `/usr/share/glib-2.0/schemas`) and why the
`Containerfile` cleans up anything it leaves in `/var`, `/run` or `/tmp`.

## From Containerfile to a running desktop

There are three distinct stages. Only the last one boots anything.

```
 Containerfile
      |
      |  1. podman build
      v
 OCI image  localhost/bootc-desktop:latest
 (layers containing kernel, systemd, GNOME, your packages)
      |
      |  2. podman run bootc-image-builder
      v
 output/qcow2/disk.qcow2
 (a disk: partition table, bootloader, filesystem)
      |
      |  3. qemu-system-x86_64
      v
 A VM showing GRUB, then GDM, then GNOME on Wayland
```

### Stage 1: build the OS as an image

A normal container build. Because the base image is Fedora Silverblue, the
result contains a complete operating system, but at this point it is just
files in layers. Nothing runs. You can push it to a registry like any other
image.

### Stage 2: turn the image into a disk

Firmware cannot boot a container image; it needs a disk with partitions and
a bootloader. `bootc-image-builder` is a conversion tool that happens to be
distributed as a container, much like running a compiler from a container.
It runs with `--rm`, does its job and disappears. It:

1. creates a disk file and partitions it (BIOS boot, EFI, boot, root),
2. unpacks the OS image onto the root partition in bootc's ostree layout,
3. installs the bootloader and creates the user from `config.toml`,
4. writes the result to `./output`, which is mounted from the host.

It needs `--privileged` because it builds partitions on loop devices, and it
mounts `/var/lib/containers/storage` because it reads the image from root's
podman storage. That is why the helper script runs podman through `sudo` for
both the build and this step.

The same tool can produce an installer ISO for real hardware (`--type iso`),
a raw disk to `dd` onto a drive (`--type raw`), or cloud images such as AMIs.

### Stage 3: boot it

QEMU uses the qcow2 as the VM's hard drive. From here it is an ordinary
machine: firmware, GRUB, kernel, systemd, GDM, GNOME. On real hardware you
would write the ISO to a USB stick and install from it instead.

## The lifecycle after installation

Stage 2 happens once per machine. From then on the machine updates itself
from the registry:

```bash
sudo bootc status                                   # which image, which digest
sudo bootc switch ghcr.io/<owner>/bootc-desktop:latest   # track a registry image
sudo bootc upgrade                                  # stage the newest image
sudo systemctl reboot                               # boot into it
sudo bootc rollback                                 # go back if needed
```

So the day-to-day workflow for your desktop becomes:

1. edit the `Containerfile` and push,
2. CI builds and publishes the image (`.github/workflows/build.yml`),
3. every machine tracking that tag picks it up on its next upgrade.

### Continuous integration

The workflow runs on every push to `main`, on pull requests (build only) and
on manual dispatch from the Actions tab. Each published build is tagged
twice: `:latest`, which machines track, and a dated `:YYYYMMDD` you can pin
or roll back to. Old versions are pruned so only the newest 7 remain.

For a desktop you actually live on, add a nightly schedule. Fedora rebuilds
its base images daily, so a scheduled build is how security updates reach
your machines without you touching the repository:

```yaml
on:
  schedule:
    - cron: "0 4 * * *"
```

This repository is an experiment, so it only builds on demand.

GitHub-hosted runners and package storage are free for public repositories,
which matters for a multi-gigabyte image. New ghcr.io packages start private:
after the first run, set the package visibility to public once under the
package settings so machines can pull it without credentials.

`bootc switch` can move a machine to a completely different image, for
example from a `:testing` tag to `:stable`, or from GNOME to KDE, keeping
`/var` and `/home` intact.

## Comparison with NixOS

The outcome is similar: an OS defined in version-controlled text, atomic
upgrades and rollback. The mechanism is very different.

| | NixOS | bootc |
|---|---|---|
| OS definition | `configuration.nix`, declarative and functional | `Containerfile`, imperative build steps |
| Build | `nix build` of the system toplevel | `podman build` |
| Distribution | Binary cache, `nix copy` | Any OCI registry |
| Installer | NixOS installer ISO | `bootc-image-builder` |
| Apply update | `nixos-rebuild boot`, then reboot | `bootc upgrade`, then reboot |
| Rollback | Previous generation in the boot menu | `bootc rollback` |
| Reproducibility | Strong, per derivation | As good as the package repos at build time; pin by image digest |
| Granularity | Per package and per option | Whole image layers |
| Tooling | Nix-specific | Anything that understands OCI images |
| Local `/etc` changes | Fully managed by the config | Allowed, merged with image defaults |

The two can be combined: a bootc image for the base OS and drivers, with Nix
and home-manager on top for user environments. That needs care because
`/nix` must live on persistent storage under `/var`.

## Choosing a desktop base

Any bootc-enabled desktop image works as `BASE_IMAGE`:

| Image | Desktop | Notes |
|-------|---------|-------|
| `quay.io/fedora/fedora-silverblue:45` | GNOME | Upstream Fedora, the default here |
| `quay.io/fedora/fedora-kinoite:45` | KDE Plasma | Upstream Fedora |
| `ghcr.io/ublue-os/bluefin:stable` | GNOME | Universal Blue: codecs, developer tooling, NVIDIA variants |
| `ghcr.io/ublue-os/aurora:stable` | KDE Plasma | Universal Blue |
| `ghcr.io/ublue-os/bazzite:stable` | KDE or GNOME | Universal Blue, gaming focused |
| `quay.io/fedora/fedora-bootc:45` | none | Minimal; install a desktop group and `gdm` yourself |

Universal Blue is a good real-world reference: its images are built in
GitHub Actions exactly like the workflow in this repository, and thousands
of desktops update from them daily.

## What makes this approach interesting

- **CI builds your OS.** Rebuild nightly to pick up security updates, or on
  every commit to the `Containerfile`.
- **Fleets by tag.** `:stable`, `:testing` and `:laptop` tags, with each
  machine pointed at the one it should follow.
- **Derived images.** A shared base image, with `FROM` layers on top for a
  developer workstation, a kiosk or a gaming box.
- **Standard supply chain tools.** Scan the OS image with the same scanners
  you use for application images, and sign it with cosign.
- **One image, many targets.** The same image becomes a VM disk, an
  installer ISO or a cloud image.

## Caveats

- GUI applications are better installed as Flatpaks at runtime than baked
  into the image; the image should hold the OS, drivers and CLI tooling.
- Kernel modules (NVIDIA, out-of-tree drivers) must be built into the image.
  Universal Blue publishes images that already do this.
- Updates take effect on reboot, not live.
- Build reproducibility depends on the package repositories at build time.
  Pin `BASE_IMAGE` by digest when you need an exact result.

## Repository layout

| Path | Purpose |
|------|---------|
| `Containerfile` | The OS definition: base image, packages, services |
| `files/` | Copied onto `/` in the image; keep image-owned config under `/usr` |
| `config.example.toml` | User, SSH key and disk size for bootc-image-builder |
| `scripts/bootc_desktop.py` | Local build, disk image and QEMU helpers |
| `.github/workflows/build.yml` | Builds on push or manual dispatch, publishes to ghcr.io |
| `.hadolint.yaml` | Containerfile lint settings |

## Trying it locally

Requirements: podman, sudo, and QEMU with KVM.

```bash
cp config.example.toml config.toml   # set user, password, SSH key
python3 scripts/bootc_desktop.py build          # stage 1
python3 scripts/bootc_desktop.py disk           # stage 2: output/qcow2/disk.qcow2
python3 scripts/bootc_desktop.py vm             # stage 3: GNOME in a QEMU window
ssh -p 2222 demo@localhost                      # while the VM runs
```

`disk --type iso` produces an installer for real hardware. `vm --no-gl`
falls back to plain virtio VGA if the host lacks virgl.

To look around the image without booting it:

```bash
sudo podman run --rm -it localhost/bootc-desktop:latest bash
```

## Customizing

- Packages and services: edit the `dnf install` and `systemctl enable` lines
  in the `Containerfile`.
- Desktop defaults: GSettings overrides in
  `files/usr/share/glib-2.0/schemas/`.
- Another desktop: change `BASE_IMAGE` (see the table above).

`bootc container lint` runs as the last build step and fails the build on
common image mistakes, such as leftover content in `/run`, `/tmp` or `/var`.
