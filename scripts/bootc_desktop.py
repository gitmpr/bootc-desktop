"""Build the bootc desktop image, turn it into a disk image, and boot it in QEMU.

Usage:
    python3 scripts/bootc_desktop.py build
    python3 scripts/bootc_desktop.py disk [--type qcow2|iso|raw]
    python3 scripts/bootc_desktop.py vm [--no-gl]

bootc-image-builder reads images from root's container storage, so the build
and disk steps run podman through sudo.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = REPO_ROOT / "output"
IMAGE_REF = "localhost/bootc-desktop:latest"
BUILDER_IMAGE = "quay.io/centos-bootc/bootc-image-builder:latest"
ROOT_STORAGE = "/var/lib/containers/storage"
DISK_SUBDIRS = {
    "qcow2": "qcow2/disk.qcow2",
    "raw": "image/disk.raw",
    "iso": "bootiso/install.iso",
}


def run(cmd: list[str]) -> None:
    """Echo and run a command, exiting with its status on failure."""
    print("+", " ".join(cmd), flush=True)
    result = subprocess.run(cmd)
    if result.returncode != 0:
        sys.exit(result.returncode)


def build_image(_: argparse.Namespace) -> None:
    """Build the Containerfile into root's container storage."""
    run(["sudo", "podman", "build", "--pull=newer", "-t", IMAGE_REF, str(REPO_ROOT)])


def builder_command(disk_type: str, config: Path) -> list[str]:
    """Assemble the bootc-image-builder invocation."""
    return [
        "sudo",
        "podman",
        "run",
        "--rm",
        "--privileged",
        "--pull=newer",
        "--security-opt",
        "label=type:unconfined_t",
        "-v",
        f"{OUTPUT_DIR}:/output",
        "-v",
        f"{config}:/config.toml:ro",
        "-v",
        f"{ROOT_STORAGE}:{ROOT_STORAGE}",
        BUILDER_IMAGE,
        "--type",
        disk_type,
        "--rootfs",
        "btrfs",
        IMAGE_REF,
    ]


def build_disk(args: argparse.Namespace) -> None:
    """Convert the container image into a bootable disk or installer ISO."""
    config = REPO_ROOT / "config.toml"
    if not config.exists():
        sys.exit(
            "config.toml missing: copy config.example.toml and add your user and SSH key"
        )
    OUTPUT_DIR.mkdir(exist_ok=True)
    run(builder_command(args.type, config))
    run(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(OUTPUT_DIR)])
    print(f"Disk image: {OUTPUT_DIR / DISK_SUBDIRS[args.type]}")


def qemu_command(disk: Path, use_gl: bool) -> list[str]:
    """Assemble a QEMU command suited to a GNOME Wayland guest."""
    display = (
        ["-device", "virtio-vga-gl", "-display", "gtk,gl=on"]
        if use_gl
        else ["-vga", "virtio"]
    )
    return [
        "qemu-system-x86_64",
        "-machine",
        "q35,accel=kvm",
        "-cpu",
        "host",
        "-smp",
        "4",
        "-m",
        "6144",
        "-drive",
        f"file={disk},if=virtio,format=qcow2",
        "-nic",
        "user,model=virtio-net-pci,hostfwd=tcp::2222-:22",
        "-device",
        "virtio-tablet-pci",
        *display,
    ]


def boot_vm(args: argparse.Namespace) -> None:
    """Boot the generated qcow2 with SSH forwarded to localhost:2222."""
    disk = OUTPUT_DIR / DISK_SUBDIRS["qcow2"]
    if not disk.exists():
        sys.exit(f"{disk} not found: run the disk step first")
    run(qemu_command(disk, use_gl=not args.no_gl))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    steps = parser.add_subparsers(required=True)
    steps.add_parser("build", help="build the container image").set_defaults(
        func=build_image
    )
    disk = steps.add_parser("disk", help="create a disk image with bootc-image-builder")
    disk.add_argument("--type", choices=sorted(DISK_SUBDIRS), default="qcow2")
    disk.set_defaults(func=build_disk)
    vm = steps.add_parser("vm", help="boot the qcow2 in QEMU")
    vm.add_argument(
        "--no-gl", action="store_true", help="plain virtio VGA if virgl is unavailable"
    )
    vm.set_defaults(func=boot_vm)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
