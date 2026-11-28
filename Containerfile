# Bootable GNOME (Wayland) desktop image built on Fedora Silverblue.
# Swap BASE_IMAGE for another bootc desktop, e.g. ghcr.io/ublue-os/bluefin:stable
# or quay.io/fedora/fedora-kinoite:45 for KDE Plasma.
ARG BASE_IMAGE=quay.io/fedora/fedora-silverblue:45
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.source="https://github.com/gitmpr/bootc-desktop" \
      org.opencontainers.image.description="Bootable GNOME Wayland desktop built with bootc"

# Extra packages baked into the read-only /usr. GUI apps are better installed
# as Flatpaks at runtime; put CLI tools and system services here.
RUN dnf -y install \
        fish \
        neovim \
        tmux \
        htop \
        distrobox \
    && dnf clean all \
    && rm -rf /var/cache/* /var/log/* /var/lib/dnf /run/dnf /tmp/*

# Image-owned configuration lives under /usr so updates can change it.
COPY files/ /

RUN glib-compile-schemas /usr/share/glib-2.0/schemas \
    && systemctl enable sshd.service

# Fails the build on common bootc image mistakes.
RUN bootc container lint
