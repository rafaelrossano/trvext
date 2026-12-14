"""Launcher for the trvext extension: ``python trvext.py -p 9092``.

Lets the extension run from a copy of this repository without installing
it. If a ``venv`` sits next to this file and is not the interpreter already
running, the extension is started with that venv's Python, so ``g-python``
does not have to be installed system-wide.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHON = ROOT / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def main() -> None:
    """Start the extension, switching to the venv's interpreter if there is one."""
    if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
        command = [str(VENV_PYTHON), "-m", "trvext", *sys.argv[1:]]
        sys.exit(subprocess.run(command, cwd=ROOT).returncode)

    if not (ROOT / "trvext" / "__init__.py").exists():
        sys.exit(f"Pasta do pacote trvext não encontrada ao lado de {Path(__file__).name}.")

    # The trvext/ folder wins over this file on import: a package directory
    # is found before a module of the same name in the same folder.
    sys.path.insert(0, str(ROOT))
    from trvext.extension import main as run

    run()


if __name__ == "__main__":
    main()
