#!/bin/bash
set -euo pipefail
umask 077

if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo 'Apple Silicon native arm64 macOS is required.' >&2
  exit 1
fi

WORK="${1:-$HOME/Library/Application Support/FLOPMiner}"
mkdir -p "$WORK"
RUN="$(mktemp -d "$WORK/official-calibration-20261215.XXXXXX")"
cd "$RUN"
echo "CALIBRATION_DIR=$RUN"
echo '=== NATIVE HARDWARE ==='
sw_vers -productVersion
sysctl -n machdep.cpu.brand_string hw.memsize

export UV_CACHE_DIR="$RUN/uv-cache"
export UV_PYTHON_INSTALL_DIR="$RUN/uv-python"
export UV_TOOL_DIR="$RUN/uv-tools"
export UV_TOOL_BIN_DIR="$RUN/uv-bin"
unset MLX_METAL_GPU_ARCH PYTHONPATH PYTHONHOME VIRTUAL_ENV
if ! command -v uv >/dev/null 2>&1; then
  python3 -m venv "$RUN/uv-env"
  "$RUN/uv-env/bin/python" -m pip install --disable-pip-version-check uv
  export PATH="$RUN/uv-env/bin:$PATH"
fi
uv --version

echo '=== OFFICIAL PACK ==='
BASE='https://flop.network/releases/cli/miner-pack-testnet-20261215-2'
PACK='flop-miner-pack-public-testnet.tar.gz'
curl -qfL --proto '=https' "$BASE/$PACK" -o "$PACK"
printf '%s  %s\n' '2e92eabe04819c182c0af92b66de42f3afd5feb724268996a43406e8cdbc34b2' "$PACK" | shasum -a 256 -c -
tar -xzf "$PACK"
cd flop-miner-pack

echo '=== OFFICIAL LOCAL BF16 CALIBRATION ==='
echo 'Calibration only, no signer, no sponsorship, no service.'
./install.sh miner-01 2>&1 | tee "$RUN/calibration.log"
echo 'OFFICIAL_INSTALLER_EXIT=0'
echo 'Use the official verified_locally result to establish calibration success.'
echo "CALIBRATION_LOG=$RUN/calibration.log"
