"""Aplica a correção direto no microfone do Windows pelo Equalizer APO (sem cabo virtual).

O config.txt do Equalizer APO (em Program Files) ganha UMA vez a linha `Include:` apontando para
um arquivo nosso, fora de Program Files. Depois disso só reescrevemos esse arquivo (vale na hora,
sem administrador). Desativar = deixar nosso arquivo vazio.
"""
from __future__ import annotations

import ctypes
import re
from pathlib import Path

import numpy as np

from .paths import PROFILE_DIR

APO_CONFIG = Path(r"C:\Program Files\EqualizerAPO\config\config.txt")
OUR_FILE = PROFILE_DIR / "aplicar_no_microfone.txt"
INCLUDE_LINE = f"Include: {OUR_FILE}"


def installed() -> bool:
    return APO_CONFIG.exists()


def included() -> bool:
    try:
        return INCLUDE_LINE.lower() in APO_CONFIG.read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def device_pattern(name: str) -> str:
    """'Microfone (Headset X)' -> 'Microfone Headset X' (palavras que o APO procura no nome)."""
    return re.sub(r"\s*\((.*)\)\s*$", r" \1", name).strip()


def snippet(profile, mic_name: str, strength: float = 1.0) -> str:
    pts = np.geomspace(20, 20000, 127)
    g = np.interp(pts, profile.freqs, profile.gain_db) * strength
    body = "; ".join(f"{f:.0f} {v:.1f}" for f, v in zip(pts, g))
    return (f"# Gerado pelo AudioImprover. Só afeta o microfone abaixo.\n"
            f"Device: {device_pattern(mic_name)}\n"
            f"Stage: capture\n"
            f"Preamp: {-max(0.0, float(g.max())):.1f} dB\n"
            f"GraphicEQ: {body}\n"
            f"Device: all\n"
            f"Stage: post-mix capture\n")


def _ensure_include():
    """Põe a linha Include no config.txt; pede administrador só se precisar."""
    if included():
        return
    try:
        with APO_CONFIG.open("a", encoding="utf-8") as f:
            f.write(f"\n{INCLUDE_LINE}\n")
        return
    except PermissionError:
        pass
    ps = (f"Add-Content -LiteralPath '{APO_CONFIG}' -Value \"`r`n{INCLUDE_LINE}\" -Encoding UTF8")
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe",
                                             f"-NoProfile -WindowStyle Hidden -Command {ps}", None, 0)
    if rc <= 32:
        raise PermissionError("O Windows não deu permissão de administrador.")
    import time
    for _ in range(50):
        if included():
            return
        time.sleep(0.2)
    raise PermissionError("Não consegui alterar o config do Equalizer APO (permissão negada?).")


def apply(profile, mic_name: str, strength: float = 1.0):
    if not installed():
        raise FileNotFoundError("Equalizer APO não está instalado.")
    OUR_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUR_FILE.write_text(snippet(profile, mic_name, strength), encoding="utf-8")
    _ensure_include()


def disable():
    if OUR_FILE.exists():
        OUR_FILE.write_text("# AudioImprover desativado\n", encoding="utf-8")


def active() -> bool:
    return included() and OUR_FILE.exists() and "GraphicEQ" in OUR_FILE.read_text(encoding="utf-8")
