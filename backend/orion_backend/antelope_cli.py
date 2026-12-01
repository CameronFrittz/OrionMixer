"""Run Antelope-Ctl's CLI with OrionMixer's Windows fixes applied.

    python -m orion_backend.antelope_cli --profile profiles\\orion_studio_sc.json identity

Takes the same arguments as `python -m antelope.cli`; used by
scripts/Test-OrionConnection.ps1.
"""
import runpy

from . import ensure_vendor_on_path
from .winhid import patch_transport

if __name__ == "__main__":
    ensure_vendor_on_path()
    patch_transport()
    runpy.run_module("antelope.cli", run_name="__main__", alter_sys=True)
