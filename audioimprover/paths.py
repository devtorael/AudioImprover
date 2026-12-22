"""Pasta onde ficam gravações, perfil e config: a do projeto, ou a do .exe quando empacotado."""
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent.parent

REC_DIR = ROOT / "gravacoes"
PROFILE_DIR = ROOT / "perfil"
PROFILE = PROFILE_DIR / "perfil.npz"
CONFIG = ROOT / "config.json"
MODEL = ROOT / "modelos" / "dpdfnet2_48khz_hr.onnx"   # IA de redução de ruído (DPDFNet 48 kHz)
