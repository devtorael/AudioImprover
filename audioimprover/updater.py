"""Atualização automática pelo GitHub (repositório público). Só baixa código; nada da sua voz sai do PC.

Compara o último commit do GitHub com o instalado (versao.txt) e, se mudou, baixa o zip e
substitui os arquivos do app. Gravações, perfil e config ficam intactos.
"""
from __future__ import annotations

import io
import json
import shutil
import urllib.request
import zipfile

from .paths import ROOT

REPO = "devtorael/AudioImprover"
VERSION_FILE = ROOT / "versao.txt"
KEEP = {"gravacoes", "perfil", "config.json", "erro.log", "versao.txt", ".venv", ".git"}


def _open(url, timeout=10):
    try:
        import truststore   # antivírus que inspeciona HTTPS (Kaspersky): usa os certificados do Windows
        truststore.inject_into_ssl()
    except Exception:
        pass
    req = urllib.request.Request(url, headers={"User-Agent": "AudioImprover-updater"})
    return urllib.request.urlopen(req, timeout=timeout)


def installed() -> str:
    return VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else ""


def latest() -> str:
    with _open(f"https://api.github.com/repos/{REPO}/commits/main") as r:
        return json.load(r)["sha"]


def check() -> str | None:
    """Devolve o sha novo se houver atualização (ou None). Sem internet: None."""
    if (ROOT / ".git").exists():   # pasta de desenvolvimento: nunca sobrescreve
        return None
    try:
        sha = latest()
    except Exception:
        return None
    return sha if sha != installed() else None


def apply(sha: str):
    with _open(f"https://codeload.github.com/{REPO}/zip/{sha}", timeout=120) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        top = z.namelist()[0].split("/")[0] + "/"
        for name in z.namelist():
            rel = name[len(top):]
            if not rel or rel.split("/")[0] in KEEP:
                continue
            dest = ROOT / rel
            if name.endswith("/"):
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    VERSION_FILE.write_text(sha)
