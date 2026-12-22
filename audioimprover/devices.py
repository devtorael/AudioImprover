"""Escolha de dispositivos de áudio (WASAPI do Windows, com conversão automática de taxa)."""
from __future__ import annotations

import json

import sounddevice as sd

from .paths import CONFIG


def refresh():
    """Relê a lista de dispositivos (ex.: depois de trocar o fone)."""
    sd._terminate()
    sd._initialize()


def hostapi():
    apis = sd.query_hostapis()
    for wanted in ("Windows WASAPI", "MME"):
        for i, a in enumerate(apis):
            if a["name"] == wanted:
                return i, wanted
    i = sd.default.hostapi
    return i, apis[i]["name"]


def extra_settings():
    _, name = hostapi()
    return sd.WasapiSettings(auto_convert=True) if name == "Windows WASAPI" else None


def settings_for(idx: int):
    """Configuração do WASAPI só para dispositivos WASAPI (MME/DirectSound não aceitam)."""
    api = sd.query_hostapis(sd.query_devices(idx)["hostapi"])["name"]
    return sd.WasapiSettings(auto_convert=True) if api == "Windows WASAPI" else None


def alternatives(idx: int, kind: str) -> list[int]:
    """O mesmo aparelho por outros caminhos do Windows (MME, DirectSound), para quando o WASAPI recusa."""
    name = sd.query_devices(idx)["name"]
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    apis = {a["name"]: i for i, a in enumerate(sd.query_hostapis())}
    out = []
    for api_name in ("MME", "Windows DirectSound"):
        api = apis.get(api_name)
        if api is None:
            continue
        for i, d in enumerate(sd.query_devices()):
            if d["hostapi"] == api and d[key] > 0 and i != idx:
                n = d["name"]
                if name.startswith(n[:31]) or n.startswith(name[:31]):
                    out.append(i)
    return out


def list_devices(kind: str):
    api, _ = hostapi()
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    return [(i, d) for i, d in enumerate(sd.query_devices()) if d["hostapi"] == api and d[key] > 0]


def default_device(kind: str):
    api, _ = hostapi()
    info = sd.query_hostapis(api)
    return info["default_input_device" if kind == "input" else "default_output_device"]


def find(spec, kind: str):
    """Aceita número do dispositivo ou parte do nome."""
    devs = list_devices(kind)
    if spec is None:
        return None
    s = str(spec).strip()
    if s.isdigit():
        idx = int(s)
        return idx if any(i == idx for i, _ in devs) else None
    for i, d in devs:
        if s.lower() in d["name"].lower():
            return i
    return None


def choose(kind: str, title: str, suggestion=None) -> int:
    devs = list_devices(kind)
    if not devs:
        raise SystemExit(f"Nenhum dispositivo de {'entrada' if kind == 'input' else 'saída'} encontrado.")
    default = find(suggestion, kind) if suggestion is not None else None
    if default is None:
        default = default_device(kind)
    print(f"\n{title}")
    for i, d in devs:
        mark = "  <- padrão" if i == default else ""
        print(f"  [{i}] {d['name']}{mark}")
    while True:
        ans = input("Número (Enter = padrão): ").strip()
        if not ans and default is not None and default >= 0:
            return default
        found = find(ans, kind)
        if found is not None:
            return found
        print("Não achei esse dispositivo, tente de novo.")


def name_of(idx: int) -> str:
    return sd.query_devices(idx)["name"]


def load_config() -> dict:
    if CONFIG.exists():
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    return {}


def save_config(**kw):
    cfg = load_config()
    cfg.update(kw)
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
