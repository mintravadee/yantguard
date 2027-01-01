#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."
framework="/Library/Frameworks/Python.framework/Versions/3.11"
python_bin="${PYTHON_BIN:-$framework/bin/python3.11}"
if [[ ! -x "$python_bin" ]]; then
    echo "Install python.org Python 3.11 for macOS. Missing $python_bin" >&2
    exit 1
fi

check_python() {
    "$1" -I - "$framework" <<'PYTHON'
import platform
import sys
from pathlib import Path

if sys.version_info[:2] != (3, 11) or Path(sys.base_prefix).resolve() != Path(sys.argv[1]):
    sys.exit("Use python.org Python 3.11. Found " + sys.version.split()[0] + " at " + sys.base_prefix)
if sys.platform != "darwin" or platform.machine() != "arm64":
    sys.exit("Build on an Apple Silicon Mac with native arm64 Python.")
PYTHON
}

check_python "$python_bin"
python=".venv/bin/python"
if [[ ! -d .venv ]]; then
    "$python_bin" -I -m venv .venv
fi
check_python "$python"
"$python" -I -m pip install -r requirements/macos.txt
"$python" -I -m PyInstaller --noconfirm --clean desktop/yantguard.spec

for name in YantGuard YantChat; do
    bundle="dist/$name.app"
    test -x "$bundle/Contents/MacOS/$name"
    codesign --verify --deep --strict "$bundle"
done

# A native dependency can require a newer OS than the bundled interpreter.
find dist/YantGuard.app dist/YantChat.app -type f \( -perm -111 -o -name '*.so' -o -name '*.dylib' \) -print0 |
    xargs -0 otool -arch arm64 -l |
    awk '/cmd LC_BUILD_VERSION/ { field = "minos" }
         /cmd LC_VERSION_MIN_MACOSX/ { field = "version" }
         field && $1 == field { print $2; field = "" }' |
    sort -Vu > build/macos-deployment-targets.txt
test -s build/macos-deployment-targets.txt
echo "Built dist/YantGuard.app and dist/YantChat.app. Highest native deployment target: $(tail -1 build/macos-deployment-targets.txt)"
