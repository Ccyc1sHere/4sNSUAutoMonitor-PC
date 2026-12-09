"""把业务代码打包成 app/app.pyz（不含启动器和依赖）。"""
from __future__ import annotations

import shutil
import zipapp
from pathlib import Path

from version import APP_VERSION

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / "build" / "app_stage"
OUTPUT = ROOT / "build" / "app.pyz"

EXCLUDE = {"launcher.py", "launcher_deps.py", "launcher_version.py", "build_app.py"}


def main():
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    for path in ROOT.glob("*.py"):
        if path.name in EXCLUDE:
            continue
        shutil.copy2(path, STAGE / path.name)
    (STAGE / "__main__.py").write_text(
        "import sys\nfrom main import main\nsys.exit(main())\n",
        encoding="utf-8",
    )
    if OUTPUT.exists():
        OUTPUT.unlink()
    zipapp.create_archive(STAGE, OUTPUT, interpreter=None)
    print(f"app.pyz {APP_VERSION} -> {OUTPUT} ({OUTPUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
