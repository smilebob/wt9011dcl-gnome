#!/bin/sh
# Fixed-path privileged helper invoked via pkexec to install WT9011DCL ESP32 udev rules.
# Accepts no variable arguments.
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
RULE_SRC="${SCRIPT_DIR}/../resources/99-wt9011-esp32.rules"
RULE_DST="/etc/udev/rules.d/99-wt9011-esp32.rules"

if [ ! -f "${RULE_SRC}" ]; then
    echo "Erreur : fichier de regle udev introuvable : ${RULE_SRC}" >&2
    exit 1
fi

install -m 644 "${RULE_SRC}" "${RULE_DST}"
udevadm control --reload-rules
udevadm trigger --subsystem-match=tty --subsystem-match=usb
