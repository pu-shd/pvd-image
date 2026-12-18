#!/usr/bin/env zsh
# Manage direct Desktop Virtualization User assignments on one published desktop.
emulate -L zsh
set -euo pipefail
SCRIPT_DIR="${0:A:h}"
source "$SCRIPT_DIR/common.sh"

command -v python3 >/dev/null || { print -u2 'access.sh requires Python 3.11+'; exit 1; }
if [[ ${1-} != -h && ${1-} != --help ]]; then
  # Never fill a gap in one deployment config from another deployment's shell.
  typeset -a fields=(AVD_SUBSCRIPTION_ID AVD_RESOURCE_GROUP AVD_WORKSPACE AVD_HOST_POOL AVD_APP_GROUP)
  unset "${fields[@]}"
  load_settings "${fields[@]}"
  require_az
fi
exec python3 -I "$SCRIPT_DIR/access.py" "$@"
