"""Leitura de arquivos de áudio: wav/flac/ogg/mp3 pelo soundfile, m4a/aac/etc. pelo PyAV (se instalado)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf


def load_audio(path) -> tuple[np.ndarray, int]:
    """Devolve (amostras mono float64, taxa)."""
    path = Path(path)
    try:
        x, sr = sf.read(str(path), always_2d=False, dtype="float64")
        if x.ndim == 2:
            x = x.mean(axis=1)
        return x, int(sr)
    except Exception as first:
        try:
            import av
        except Exception:
            raise ValueError(f"Não consegui ler \"{path.name}\". Salve em WAV ou MP3 e tente de novo.") from first
        try:
            chunks = []
            with av.open(str(path)) as c:
                stream = c.streams.audio[0]
                res = av.AudioResampler(format="flt", layout="mono", rate=48000)
                for frame in c.decode(stream):
                    for f in res.resample(frame):
                        chunks.append(f.to_ndarray().reshape(-1))
                for f in res.resample(None):
                    chunks.append(f.to_ndarray().reshape(-1))
        except Exception as e:
            raise ValueError(f"Não consegui ler \"{path.name}\": {e}") from e
        if not chunks:
            raise ValueError(f"\"{path.name}\" não tem áudio.")
        return np.concatenate(chunks).astype(np.float64), 48000
