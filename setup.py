"""Let pip install the single-file .pyw app.

Setuptools only discovers ``.py`` modules, so the small custom ``build_py``
below feeds ``tiktok_mp3_app.pyw`` to the build as the ``tiktok_mp3_app``
module. The repository keeps one copy of the app, and wheels get a normal
importable module plus the ``tiktok-mp3`` GUI entry point.
"""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

class build_py(_build_py):
    def find_modules(self):
        # Setuptools wants paths relative to setup.py and only looks for *.py,
        # so hand it the .pyw source under the module name instead.
        return [("", "tiktok_mp3_app", "tiktok_mp3_app.pyw")]


setup(cmdclass={"build_py": build_py})
