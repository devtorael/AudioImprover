"""Interface do AudioImprover (abre pelo atalho, sem prompt de comando). Tudo local, sem internet."""
from __future__ import annotations

import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

ROOT_DIR = Path(__file__).resolve().parent
LOG = ROOT_DIR / "erro.log"
PRESETS = {   # testes rápidos: cada clique já liga/reinicia com a config
    "1 Natural": dict(mode="ia", nr=75, eq=100, makeup=8.0, tone=None),
    "2 Limpa": dict(mode="ia", nr=100, eq=100, makeup=8.0, tone=dict(box_db=-2.0, presence_db=2.0)),
    "3 Perto do mic": dict(mode="ia", nr=100, eq=110, makeup=10.0,
                           tone=dict(bass_db=3.0, box_db=-4.0, presence_db=3.0, air_db=1.5)),
    "4 Locutor": dict(mode="ia", nr=100, eq=100, makeup=14.0,
                      tone=dict(pitch_st=-2.0, bass_db=9.0, box_db=-6.0, presence_db=4.0, air_db=3.5,
                                ratio=5.0, thr=-30.0)),
    "5 Leve (PC fraco)": dict(mode="leve", nr=80, eq=100, makeup=8.0, tone=dict(box_db=-2.0, presence_db=2.0)),
}
MODES = {"Automático (IA se o PC aguentar)": "auto", "Leve (regra do seu ruído, sem travar)": "leve",
         "IA sempre (mais limpo, pesa no PC)": "ia"}


def log_only(exc):
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(time.strftime("\n[%Y-%m-%d %H:%M:%S]\n") + "".join(traceback.format_exception(exc)))
    except OSError:
        pass


def report(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(time.strftime("\n[%Y-%m-%d %H:%M:%S]\n") + text)
    except OSError:
        pass
    messagebox.showerror("AudioImprover", f"Algo deu errado:\n\n{exc}\n\nOs detalhes ficaram em:\n{LOG}")


try:
    import numpy as np
    import soundfile as sf

    import sounddevice as sd

    import calibrar
    from audioimprover import apo, devices
    from audioimprover.audioio import load_audio
    from audioimprover.dsp import SR, Profile
    from audioimprover.engine import Engine, Recorder
    from audioimprover.paths import MODEL, PROFILE, REC_DIR
except Exception:  # bibliotecas faltando etc.: mostra numa janela, já que não há console
    _r = tk.Tk()
    _r.withdraw()
    report(*sys.exc_info())
    sys.exit(1)

# ----------------------------------------------------------------- aparência
BG = "#14161b"
CARD = "#1e2129"
CARD2 = "#272b35"
FG = "#e9eaee"
MUTED = "#9aa1ad"
ACCENT = "#4f8cff"
ACCENT_HI = "#6b9fff"
GOOD = "#3ecf8e"
WARN = "#f5a524"
BAD = "#ef5350"
FONT = "Segoe UI"


def setup_style(root: tk.Tk):
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=FG, font=(FONT, 10), borderwidth=0)
    st.configure("TFrame", background=BG)
    st.configure("Card.TFrame", background=CARD)
    st.configure("TLabel", background=BG, foreground=FG)
    st.configure("Card.TLabel", background=CARD, foreground=FG)
    st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
    st.configure("MutedBg.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
    st.configure("Title.TLabel", background=BG, foreground=FG, font=(FONT, 18, "bold"))
    st.configure("H.TLabel", background=CARD, foreground=FG, font=(FONT, 11, "bold"))
    st.configure("Big.TLabel", background=CARD, foreground=FG, font=(FONT, 11))
    st.configure("TButton", background=CARD2, foreground=FG, padding=(14, 7), relief="flat")
    st.map("TButton", background=[("disabled", CARD), ("active", "#323745")],
           foreground=[("disabled", "#5c626e")])
    st.configure("Accent.TButton", background=ACCENT, foreground="white", font=(FONT, 11, "bold"), padding=(22, 10))
    st.map("Accent.TButton", background=[("disabled", "#2c3a57"), ("active", ACCENT_HI)])
    st.configure("Stop.TButton", background=BAD, foreground="white", font=(FONT, 11, "bold"), padding=(22, 10))
    st.map("Stop.TButton", background=[("active", "#ff6b67")])
    st.configure("Link.TButton", background=CARD, foreground=ACCENT, padding=(0, 0), font=(FONT, 9, "underline"))
    st.map("Link.TButton", background=[("active", CARD)])
    st.configure("TCheckbutton", background=CARD, foreground=FG, focuscolor=CARD)
    st.map("TCheckbutton", background=[("active", CARD)], foreground=[("disabled", "#5c626e")],
           indicatorcolor=[("selected", ACCENT), ("!selected", CARD2)])
    st.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=FG, arrowcolor=FG,
                 selectbackground=CARD2, selectforeground=FG, padding=5)
    st.map("TCombobox", fieldbackground=[("readonly", CARD2)], foreground=[("readonly", FG)])
    root.option_add("*TCombobox*Listbox.background", CARD2)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    st.configure("Horizontal.TScale", background=CARD, troughcolor=CARD2)
    st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=CARD2, thickness=8)
    st.configure("TNotebook", background=BG, tabmargins=(0, 0, 0, 0))
    st.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(18, 8), font=(FONT, 10, "bold"))
    st.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", FG)])


def card(parent, title=None, subtitle=None):
    f = ttk.Frame(parent, style="Card.TFrame", padding=(16, 12))
    if title:
        ttk.Label(f, text=title, style="H.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(f, text=subtitle, style="Muted.TLabel", wraplength=640, justify="left").pack(anchor="w", pady=(2, 0))
    return f


class Meter(tk.Canvas):
    """Barra de nível em dBFS (-60 a 0)."""

    def __init__(self, master, width=300, height=10):
        super().__init__(master, width=width, height=height, bg=CARD2, highlightthickness=0, bd=0)
        self.w, self.h = width, height
        self.bar = self.create_rectangle(0, 0, 0, height, fill=GOOD, width=0)

    def set(self, peak: float):
        d = 20 * np.log10(max(peak, 1e-6))
        frac = min(1.0, max(0.0, (d + 60) / 60))
        color = BAD if d > -3 else WARN if d > -12 else GOOD
        self.coords(self.bar, 0, 0, frac * self.winfo_width(), self.h)
        self.itemconfigure(self.bar, fill=color)


class Curve(tk.Canvas):
    """Gráfico da correção (dB x frequência em escala log)."""

    F_LO, F_HI, D_LO, D_HI = 50, 16000, -18, 12

    def __init__(self, master, width=640, height=115):
        super().__init__(master, width=width, height=height, bg=CARD2, highlightthickness=0)
        self.bind("<Configure>", lambda e: self.draw())
        self.profile = None

    def show(self, profile):
        self.profile = profile
        self.draw()

    def _xy(self, f, d, w, h, pad=30):
        x = pad + (np.log10(f) - np.log10(self.F_LO)) / (np.log10(self.F_HI) - np.log10(self.F_LO)) * (w - pad - 10)
        y = 10 + (self.D_HI - d) / (self.D_HI - self.D_LO) * (h - 30)
        return x, y

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50:
            return
        for d in (-12, -6, 0, 6, 12):
            _, y = self._xy(100, d, w, h)
            self.create_line(30, y, w - 10, y, fill="#3a3f4b" if d else "#5a606c")
            self.create_text(24, y, text=f"{d:+d}" if d else "0", fill=MUTED, anchor="e", font=(FONT, 8))
        for f, lab in ((100, "100"), (300, "300"), (1000, "1k"), (3000, "3k"), (10000, "10k")):
            x, _ = self._xy(f, 0, w, h)
            self.create_line(x, 10, x, h - 20, fill="#30343f")
            self.create_text(x, h - 10, text=lab, fill=MUTED, font=(FONT, 8))
        if self.profile is None:
            self.create_text(w / 2, h / 2 - 10, text="Ainda sem calibração", fill=MUTED, font=(FONT, 10))
            return
        fr = np.geomspace(self.F_LO, self.F_HI, 300)
        g = np.clip(np.interp(fr, self.profile.freqs, self.profile.gain_db), self.D_LO, self.D_HI)
        pts = []
        for f, d in zip(fr, g):
            pts += self._xy(f, d, w, h)
        self.create_line(*pts, fill=ACCENT, width=2.5, smooth=True)


# ----------------------------------------------------------------- app
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AudioImprover")
        self.configure(bg=BG)
        self.geometry("800x900")
        self.minsize(760, 700)
        if self.winfo_screenheight() < 960:
            self.geometry(f"800x{self.winfo_screenheight() - 80}+40+0")
        setup_style(self)
        self.report_callback_exception = report

        self.engine = Engine()
        self.cfg = devices.load_config()
        if self.cfg.get("cfg_versao", 1) < 3:   # v3: redução de ruído por IA, que não abafa: força padrão 85%
            self.cfg["forca_ruido"] = 85 if MODEL.exists() else 60
            self.cfg["cfg_versao"] = 3
        self.profile = Profile.load(PROFILE) if PROFILE.exists() else None
        self.in_map: dict[str, int] = {}
        self.out_map: dict[str, int] = {}
        self.recorder = None
        self.rec_state = None
        self.want_listen = False

        head = ttk.Frame(self, padding=(20, 16, 20, 8))
        head.pack(fill="x")
        ttk.Label(head, text="AudioImprover", style="Title.TLabel").pack(anchor="w")
        ttk.Label(head, text="Deixa a voz do seu microfone mais agradável  ·  100% no seu PC, sem internet",
                  style="MutedBg.TLabel").pack(anchor="w")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=20, pady=(4, 16))
        self.tab_use = ttk.Frame(nb, style="Card.TFrame")
        self.tab_cal = ttk.Frame(nb, style="Card.TFrame")
        nb.add(self.tab_use, text="  Usar  ")
        nb.add(self.tab_cal, text="  Calibrar  ")
        self.nb = nb

        self.build_use_tab()
        self.build_cal_tab()
        self.refresh_devices()
        self.update_profile_ui()
        if self.profile is None:
            nb.select(self.tab_cal)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(50, self.tick)
        self.after(400, self.startup)

    def startup(self):
        # perfil feito por uma versão antiga e os áudios ainda existem: refaz com a correção atual
        if (self.profile is not None and self.profile.meta.get("versao", 1) < calibrar.PROFILE_VERSION
                and all(self.slots.get(k) and self.slots[k].exists() for k in ("ruim", "bom"))):
            self.build_profile()
        cable = any("cable input" in n.lower() for n in self.out_map)
        if self.v_auto.get() and cable and not self.engine.running:
            self.toggle_run()
        threading.Thread(target=self.check_update, daemon=True).start()

    def check_update(self):
        from audioimprover import updater
        sha = updater.check()
        if sha:
            self.after(0, lambda: self.offer_update(sha))

    def offer_update(self, sha):
        from audioimprover import updater
        if not messagebox.askyesno("AudioImprover", "Tem uma versão nova do AudioImprover. Atualizar agora?\n"
                                                    "(leva alguns segundos; suas gravações e ajustes ficam)"):
            return
        try:
            self.engine.stop()
            updater.apply(sha)
        except Exception as e:
            log_only(e)
            messagebox.showerror("AudioImprover", f"Não consegui atualizar agora:\n{e}")
            return
        import subprocess
        self.save_cfg()
        subprocess.Popen([sys.executable, str(ROOT_DIR / "gui.py")], cwd=str(ROOT_DIR))
        self.destroy()

    # ---------------------------------------------------------- aba Usar
    def build_use_tab(self):
        t = self.tab_use
        c = card(t, "Dispositivos")
        c.pack(fill="x", padx=4, pady=(8, 4))
        self.dev_card = c
        grid = ttk.Frame(c, style="Card.TFrame")
        grid.pack(fill="x", pady=(8, 0))
        ttk.Label(grid, text="Microfone", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        self.cb_in = ttk.Combobox(grid, state="readonly", width=48)
        self.cb_in.grid(row=0, column=1, sticky="we", padx=10, pady=4)
        ttk.Label(grid, text="Enviar para", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        self.cb_out = ttk.Combobox(grid, state="readonly", width=48)
        self.cb_out.grid(row=1, column=1, sticky="we", padx=10, pady=4)
        ttk.Label(grid, text="Me ouvir em", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        self.cb_mon = ttk.Combobox(grid, state="readonly", width=48)
        self.cb_mon.grid(row=2, column=1, sticky="we", padx=10, pady=4)
        ttk.Button(grid, text="↻ Atualizar", command=self.refresh_devices).grid(row=0, column=2, rowspan=3)
        self.cb_in.bind("<<ComboboxSelected>>", lambda e: self.restart_if_running())
        self.cb_out.bind("<<ComboboxSelected>>", lambda e: self.restart_if_running())
        self.cb_mon.bind("<<ComboboxSelected>>", lambda e: self.apply_monitor())
        grid.columnconfigure(1, weight=1)
        self.cable_hint = ttk.Label(c, text="", style="Muted.TLabel", wraplength=640, justify="left")
        self.cable_hint.pack(anchor="w", pady=(8, 0))
        self.cable_link = ttk.Button(c, text="Baixar o VB-Cable (grátis)", style="Link.TButton",
                                     command=lambda: webbrowser.open("https://vb-audio.com/Cable/"))

        c = card(t, "Direto no microfone (sem VB-Cable)")
        c.pack(fill="x", padx=4, pady=4)
        self.apo_card = c
        row = ttk.Frame(c, style="Card.TFrame")
        row.pack(fill="x", pady=(8, 0))
        self.btn_apo = ttk.Button(row, text="Aplicar no microfone do Windows", command=self.apo_apply)
        self.btn_apo.pack(side="left")
        self.btn_apo_off = ttk.Button(row, text="Desativar", command=self.apo_disable)
        self.btn_apo_off.pack(side="left", padx=8)
        self.lbl_apo = ttk.Label(c, text="", style="Muted.TLabel", wraplength=660, justify="left")
        self.lbl_apo.pack(anchor="w", pady=(6, 0))
        self.apo_link = ttk.Button(c, text="Baixar o Equalizer APO (grátis)", style="Link.TButton",
                                   command=lambda: webbrowser.open("https://sourceforge.net/projects/equalizerapo/"))

        c = card(t, "Efeitos")
        c.pack(fill="x", padx=4, pady=4)
        self.fx_card = c
        row = ttk.Frame(c, style="Card.TFrame")
        row.pack(fill="x", pady=(8, 4))
        self.v_nr = tk.BooleanVar(value=self.cfg.get("ruido_on", True))
        self.v_eq = tk.BooleanVar(value=self.cfg.get("eq_on", True))
        self.v_comp = tk.BooleanVar(value=self.cfg.get("comp_on", True))
        ttk.Checkbutton(row, text="Redução de ruído (IA)" if MODEL.exists() else "Redução de ruído", variable=self.v_nr, command=self.apply_flags).pack(side="left")
        self.chk_eq = ttk.Checkbutton(row, text="Timbre do mic bom (EQ)", variable=self.v_eq, command=self.apply_flags)
        self.chk_eq.pack(side="left", padx=18)
        ttk.Checkbutton(row, text="Volume constante", variable=self.v_comp, command=self.apply_flags).pack(side="left")
        mrow = ttk.Frame(c, style="Card.TFrame")
        mrow.pack(fill="x", pady=(6, 0))
        ttk.Label(mrow, text="Modo do filtro", style="Card.TLabel").pack(side="left")
        self.cb_mode = ttk.Combobox(mrow, state="readonly", width=46, values=list(MODES))
        self.cb_mode.set(self.cfg.get("modo", next(iter(MODES))))
        self.cb_mode.pack(side="left", padx=10)
        self.cb_mode.bind("<<ComboboxSelected>>", lambda e: self.restart_if_running())

        self.v_nr_s = tk.DoubleVar(value=self.cfg.get("forca_ruido", 85))
        self.v_eq_s = tk.DoubleVar(value=self.cfg.get("forca_eq", 100))
        self.v_gain = tk.DoubleVar(value=self.cfg.get("ganho", 0))
        self.slider(c, "Força da redução de ruído", self.v_nr_s, 0, 100, "%", self.apply_nr)
        self.slider(c, "Força do timbre", self.v_eq_s, 0, 150, "%", None, on_release=self.apply_eq)
        self.slider(c, "Volume final", self.v_gain, -12, 12, " dB", self.apply_gain)
        ttk.Label(c, text="A redução de ruído por IA já faz o papel do Krisp: no Discord, deixe a Supressão de ruído "
                          "DESLIGADA (senão processa duas vezes e abafa). Voz robótica? Baixe a força para 60-70%.",
                  style="Muted.TLabel", wraplength=660, justify="left").pack(anchor="w", pady=(6, 0))

        c = card(t)
        c.pack(fill="x", padx=4, pady=4)
        row = ttk.Frame(c, style="Card.TFrame")
        row.pack(fill="x")
        self.btn_run = ttk.Button(row, text="▶  Ligar", style="Accent.TButton", command=self.toggle_run)
        self.btn_run.pack(side="left")
        self.btn_listen = ttk.Button(row, text="🎧  Me ouvir (teste)", command=self.toggle_listen)
        self.btn_listen.pack(side="left", padx=(12, 0))
        self.btn_ab = ttk.Button(row, text="Ouvir original", command=self.toggle_bypass, state="disabled")
        self.btn_ab.pack(side="left", padx=8)
        self.lbl_status = ttk.Label(row, text="Desligado", style="Muted.TLabel")
        self.lbl_status.pack(side="left", padx=6)
        self.v_auto = tk.BooleanVar(value=self.cfg.get("ligar_ao_abrir", True))
        ttk.Checkbutton(c, text="Ligar sozinho quando abrir o app", variable=self.v_auto,
                        command=self.save_cfg).pack(anchor="w", pady=(10, 0))
        self.tone, self.makeup = PRESETS.get(self.cfg.get("preset"), {}).get("tone"), 8.0
        if self.cfg.get("preset") in PRESETS:
            self.makeup = PRESETS[self.cfg["preset"]]["makeup"]
        prow = ttk.Frame(c, style="Card.TFrame")
        prow.pack(fill="x", pady=(10, 0))
        ttk.Label(prow, text="Testes rápidos:", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.preset_btns = {}
        for name in PRESETS:
            b = ttk.Button(prow, text=name, command=lambda n=name: self.apply_preset(n))
            b.pack(side="left", padx=2)
            self.preset_btns[name] = b
        self.lbl_ai = ttk.Label(c, text="", style="Card.TLabel")
        self.lbl_ai.pack(anchor="w", pady=(8, 0))
        meters = ttk.Frame(c, style="Card.TFrame")
        meters.pack(fill="x", pady=(14, 0))
        ttk.Label(meters, text="Entrada", style="Muted.TLabel", width=8).grid(row=0, column=0, sticky="w")
        self.m_in = Meter(meters)
        self.m_in.grid(row=0, column=1, sticky="we", pady=3)
        ttk.Label(meters, text="Saída", style="Muted.TLabel", width=8).grid(row=1, column=0, sticky="w")
        self.m_out = Meter(meters)
        self.m_out.grid(row=1, column=1, sticky="we", pady=3)
        meters.columnconfigure(1, weight=1)
        c.pack_configure(before=self.dev_card, pady=(8, 4))   # controles sempre no topo
        self.dev_card.pack_configure(pady=4)
        self.apo_card.pack_configure(after=self.fx_card)

    def update_apo_ui(self):
        self.apo_link.pack_forget()
        if not apo.installed():
            self.lbl_apo.configure(text="Aplica o timbre do mic bom no próprio microfone: o Discord e os jogos já "
                                        "recebem a voz corrigida, sem ligar nada aqui. Precisa do Equalizer APO: "
                                        "no instalador, marque o seu microfone na aba \"Capture devices\" e reinicie.",
                                   foreground=MUTED)
            self.apo_link.pack(anchor="w", pady=(4, 0))
            self.btn_apo.configure(state="disabled")
            self.btn_apo_off.configure(state="disabled")
        elif apo.active():
            self.lbl_apo.configure(text="✓ Ativo no microfone. Mudou a força do timbre ou recalibrou? Clique em "
                                        "Aplicar de novo. (Redução de ruído: use a do Discord.)", foreground=GOOD)
            self.btn_apo.configure(state="normal" if self.profile else "disabled")
            self.btn_apo_off.configure(state="normal")
        else:
            self.lbl_apo.configure(text="Equalizer APO encontrado. Escolha o microfone acima e clique em Aplicar."
                                   if self.profile else "Calibre primeiro (aba Calibrar).", foreground=MUTED)
            self.btn_apo.configure(state="normal" if self.profile else "disabled")
            self.btn_apo_off.configure(state="disabled")

    def apo_apply(self):
        name = self.cb_in.get()
        if not name or self.profile is None:
            return
        if self.engine.running:
            messagebox.showinfo("AudioImprover", "Vou desligar o modo \"Ligar\" daqui para a voz não ser "
                                                 "corrigida duas vezes.")
            self.toggle_run()
        try:
            apo.apply(self.profile, name, self.v_eq_s.get() / 100)
        except Exception as e:
            messagebox.showerror("AudioImprover", f"Não consegui aplicar:\n\n{e}")
        self.update_apo_ui()

    def apo_disable(self):
        apo.disable()
        self.update_apo_ui()

    def slider(self, parent, label, var, lo, hi, unit, on_change, on_release=None):
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, style="Card.TLabel", width=26).pack(side="left")
        val = ttk.Label(row, style="Muted.TLabel", width=7)
        val.pack(side="right")

        def changed(*_):
            val.configure(text=f"{var.get():.0f}{unit}")
            if on_change:
                on_change()
        s = ttk.Scale(row, from_=lo, to=hi, variable=var, command=changed)
        s.pack(side="left", fill="x", expand=True, padx=8)
        if on_release:
            s.bind("<ButtonRelease-1>", lambda e: on_release())
        changed()

    # ---------------------------------------------------------- aba Calibrar
    def build_cal_tab(self):
        t = self.tab_cal
        ttk.Label(t, text="Grave o mesmo texto nos dois microfones. O programa aprende a diferença de timbre "
                          "e faz o mic ruim soar como o bom. Use a mesma distância da boca nos dois.",
                  style="Muted.TLabel", wraplength=680, justify="left").pack(anchor="w", padx=16, pady=(12, 4))
        self.steps = {}
        self.slots: dict[str, Path | None] = {}
        self.playing = None
        for key, title in (("ruim", "RUIM  ·  o fone que você vai usar"),
                           ("bom", "BOM  ·  o fone com a voz boa (referência)")):
            c = card(t)
            c.pack(fill="x", padx=4, pady=4)
            head = ttk.Frame(c, style="Card.TFrame")
            head.pack(fill="x")
            tk.Label(head, text=" RUIM " if key == "ruim" else " BOM ", bg=WARN if key == "ruim" else GOOD,
                     fg="#111", font=(FONT, 9, "bold")).pack(side="left")
            ttk.Label(head, text=title.split("·", 1)[1].strip(), style="H.TLabel").pack(side="left", padx=8)
            if key == "ruim":
                ttk.Button(head, text="⇅  Inverter bom e ruim", command=self.swap_slots).pack(side="right")
            row = ttk.Frame(c, style="Card.TFrame")
            row.pack(fill="x", pady=(8, 0))
            ttk.Label(row, text="Microfone:", style="Card.TLabel").pack(side="left")
            cb = ttk.Combobox(row, state="readonly", width=30)
            cb.pack(side="left", padx=(6, 8))
            btn = ttk.Button(row, text="●  Gravar", command=lambda k=key: self.start_recording(k))
            btn.pack(side="left")
            btn_att = ttk.Button(row, text="📎  Anexar áudio…", command=lambda k=key: self.attach(k))
            btn_att.pack(side="left", padx=8)
            row2 = ttk.Frame(c, style="Card.TFrame")
            row2.pack(fill="x", pady=(8, 0))
            btn_play = ttk.Button(row2, text="▶  Ouvir", command=lambda k=key: self.play(k), state="disabled")
            btn_play.pack(side="left")
            status = ttk.Label(row2, text="Nenhum áudio ainda", style="Muted.TLabel")
            status.pack(side="left", padx=10)
            prog = ttk.Progressbar(c, maximum=1.0)
            meter = Meter(c, height=6)
            self.steps[key] = {"cb": cb, "btn": btn, "btn_att": btn_att, "btn_play": btn_play, "status": status,
                               "prog": prog, "meter": meter, "card": c}
            saved = self.cfg.get(f"arquivo_{key}")
            path = Path(saved) if saved else REC_DIR / f"{key}.wav"
            self.set_slot(key, path if path.exists() else None)

        self.prompt = card(t)
        self.prompt.pack(fill="x", padx=4, pady=4)
        self.lbl_prompt = ttk.Label(self.prompt, text="Em cada fone: escolha o microfone e clique em Gravar, "
                                                      "ou anexe um áudio que você já gravou. Depois clique em "
                                                      "\"Gerar perfil\".",
                                    style="Big.TLabel", wraplength=660, justify="left")
        self.lbl_prompt.pack(anchor="w")

        row = ttk.Frame(t, style="Card.TFrame", padding=(16, 4))
        row.pack(fill="x")
        self.btn_build = ttk.Button(row, text="Gerar perfil", style="Accent.TButton", command=self.build_profile)
        self.btn_build.pack(side="left")

        c = card(t, "Correção aprendida")
        c.pack(fill="both", expand=True, padx=4, pady=(8, 4))
        self.curve = Curve(c)
        self.curve.pack(fill="both", expand=True, pady=(8, 4))
        self.lbl_bands = ttk.Label(c, text="", style="Muted.TLabel")
        self.lbl_bands.pack(anchor="w")
        self.update_build_button()

    # ---------------------------------------------------------- dispositivos
    def refresh_devices(self):
        if self.engine.running or self.recorder is not None:
            messagebox.showinfo("AudioImprover", "Desligue o melhorador (e espere a gravação acabar) para atualizar a lista.")
            return
        devices.refresh()
        ins = devices.list_devices("input")
        outs = devices.list_devices("output")
        self.in_map = {d["name"]: i for i, d in ins}
        self.out_map = {d["name"]: i for i, d in outs}
        names_in, names_out = list(self.in_map), list(self.out_map)

        def pick(cb, names, wanted, kind):
            cb["values"] = names
            if wanted in names:
                cb.set(wanted)
            elif names:
                default = devices.default_device(kind)
                cb.set(next((n for n, i in (self.in_map if kind == "input" else self.out_map).items()
                             if i == default), names[0]))
            else:
                cb.set("")

        pick(self.cb_in, names_in, self.cb_in.get() or self.cfg.get("entrada"), "input")
        cable = next((n for n in names_out if "cable input" in n.lower()), None)
        saved_out = self.cb_out.get() or self.cfg.get("saida")
        # com VB-Cable, a voz vai sempre para ele (o Discord pega de lá), a não ser que você tenha escolhido outro
        pick(self.cb_out, names_out, saved_out if saved_out in names_out and self.cfg.get("saida_manual") else cable
             or saved_out, "output")
        phones = [n for n in names_out if "cable" not in n.lower()]
        pick(self.cb_mon, phones, self.cb_mon.get() or self.cfg.get("me_ouvir"), "output")
        if self.cb_mon.get() not in phones and phones:
            self.cb_mon.set(phones[0])
        pick(self.steps["ruim"]["cb"], names_in, self.steps["ruim"]["cb"].get() or self.cfg.get("entrada"), "input")
        pick(self.steps["bom"]["cb"], names_in, self.steps["bom"]["cb"].get() or self.cfg.get("mic_bom"), "input")
        if cable:
            self.cable_hint.configure(text="VB-Cable encontrado. IMPORTANTE: no Discord, em Configurações → Voz e "
                                           "vídeo → Dispositivo de entrada, escolha \"CABLE Output\". Senão o "
                                           "Discord continua pegando o microfone direto e ninguém ouve a diferença.")
            self.cable_link.pack_forget()
            self.apo_card.pack_forget()   # com VB-Cable o caminho pelo APO não é necessário
        else:
            self.cable_hint.configure(text="Para o Discord e os jogos ouvirem a voz melhorada, instale o VB-Cable "
                                           "(grátis, roda no seu PC) e depois clique em \"↻ Atualizar\".")
            self.cable_link.pack(anchor="w", pady=(4, 0))
            self.apo_card.pack(fill="x", padx=4, pady=4, after=self.fx_card)

    # ---------------------------------------------------------- tempo real
    def status_text(self):
        if not self.engine.running:
            self.lbl_ai.configure(text="")
            return "Desligado"
        if self.engine.chain.neural:
            self.lbl_ai.configure(text="🤖 IA LIGADA: limpando ruído e eco da sala", foreground="#3ddc84")
        else:
            self.lbl_ai.configure(text="⚙ Modo leve (sem IA). Para a IA, clique em um teste de 1 a 4.",
                                  foreground="#f0b429")
        dest = "Discord/jogo" if "cable" in self.cb_out.get().lower() else self.cb_out.get()
        s = f"Ligado → {dest}  ·  ~{self.engine.latency_ms:.0f} ms  ·  {'IA' if self.engine.chain.neural else 'leve'}"
        if self.engine.monitor is not None:
            s += "  ·  🎧 você está se ouvindo"
        if self.engine.chain is not None and self.engine.chain.bypass:
            s += "  ·  ORIGINAL"
        return s

    def toggle_listen(self):
        """Modo teste: liga/desliga o retorno no fone sem parar nada."""
        if not self.engine.running:
            self.want_listen = True
            self.toggle_run()
            return
        self.want_listen = self.engine.monitor is None
        self.apply_monitor()

    def apply_monitor(self):
        if not self.engine.running:
            return
        dev = self.out_map.get(self.cb_mon.get()) if self.want_listen else None
        if dev is not None and dev == self.out_map.get(self.cb_out.get()):
            dev = None   # já está ouvindo pela saída principal
        try:
            self.engine.set_monitor(dev)
        except Exception as e:
            messagebox.showerror("AudioImprover", f"Não consegui tocar em \"{self.cb_mon.get()}\":\n\n{e}")
            self.want_listen = False
        on = self.engine.monitor is not None
        self.btn_listen.configure(text="🎧  Parar de me ouvir" if on else "🎧  Me ouvir (teste)")
        self.lbl_status.configure(text=self.status_text())

    def toggle_run(self):
        if self.engine.running:
            self.engine.stop()
            self.want_listen = False
            self.btn_run.configure(text="▶  Ligar", style="Accent.TButton")
            self.btn_ab.configure(state="disabled", text="Ouvir original")
            self.btn_listen.configure(text="🎧  Me ouvir (teste)")
            self.lbl_status.configure(text="Desligado")
            return
        last_error = None
        for attempt in range(2):
            name_in, name_out = self.cb_in.get(), self.cb_out.get()
            if name_in not in self.in_map or name_out not in self.out_map:
                messagebox.showwarning("AudioImprover", "Escolha o microfone e a saída.")
                return
            try:
                self.engine.start(self.in_map[name_in], self.out_map[name_out], self.profile,
                                  eq_strength=self.v_eq_s.get() / 100, nr_strength=self.v_nr_s.get() / 100,
                                  gain_db=self.v_gain.get(), use_nr=self.v_nr.get(), use_eq=self.v_eq.get(),
                                  use_comp=self.v_comp.get(), mode=MODES[self.cb_mode.get()],
                                  tone=self.tone, makeup_db=self.makeup)
                last_error = None
                break
            except Exception as e:  # lista de dispositivos velha (ex.: depois de instalar o VB-Cable): relê e tenta de novo
                last_error = e
                self.engine.stop()
                self.refresh_devices()
        if last_error is not None:
            log_only(last_error)
            messagebox.showerror("AudioImprover", f"Não consegui abrir os dispositivos:\n\n{last_error}\n\n"
                                                  "Tente outro dispositivo na lista. Se for o CABLE, reinicie o PC "
                                                  "(o driver do VB-Cable só funciona direito depois de reiniciar).")
            return
        self.btn_run.configure(text="■  Desligar", style="Stop.TButton")
        self.btn_ab.configure(state="normal")
        self.apply_monitor()
        self.save_cfg()

    def toggle_bypass(self):
        ch = self.engine.chain
        if ch is None:
            return
        ch.bypass = not ch.bypass
        self.btn_ab.configure(text="Ouvir melhorado" if ch.bypass else "Ouvir original")
        self.lbl_status.configure(text=self.status_text())

    def apply_flags(self):
        ch = self.engine.chain
        if ch is not None:
            ch.use_nr = self.v_nr.get()
            ch.use_eq = self.v_eq.get() and ch.fir is not None
            ch.use_comp = self.v_comp.get()

    def apply_preset(self, name):
        p = PRESETS[name]
        self.cfg["preset"] = name
        self.tone, self.makeup = p["tone"], p["makeup"]
        self.cb_mode.set(next(k for k, v in MODES.items() if v == p["mode"]))
        self.v_nr_s.set(p["nr"])
        self.v_eq_s.set(p["eq"])
        self.v_nr.set(True)
        self.v_comp.set(True)
        for n, b in self.preset_btns.items():
            b.configure(text=("✔ " if n == name else "") + n)
        if self.engine.running:
            self.restart_if_running()
        else:
            self.toggle_run()
        self.save_cfg()

    def apply_nr(self):
        if self.engine.chain is not None:
            self.engine.chain.nr.strength = self.v_nr_s.get() / 100

    def apply_gain(self):
        if self.engine.chain is not None:
            self.engine.chain.out_gain = 10 ** (self.v_gain.get() / 20)

    def apply_eq(self):
        self.engine.set_eq_strength(self.v_eq_s.get() / 100)

    def restart_if_running(self):
        """Troca de dispositivo/perfil com o áudio ligado: reinicia sozinho, mantendo o 'me ouvir'."""
        if self.engine.running:
            listen = self.engine.monitor is not None
            self.toggle_run()
            self.want_listen = listen
            self.toggle_run()
        self.save_cfg()

    # ---------------------------------------------------------- gravação
    def start_recording(self, key):
        if self.recorder is not None:
            return
        step = self.steps[key]
        name = step["cb"].get()
        if name not in self.in_map:
            messagebox.showwarning("AudioImprover", "Escolha o microfone primeiro.")
            return
        if self.engine.running:
            self.toggle_run()
        self.stop_playing()
        for k, s in self.steps.items():
            for b in ("btn", "btn_att", "btn_play"):
                s[b].configure(state="disabled")
        self.btn_build.configure(state="disabled")
        step["prog"].pack(fill="x", pady=(10, 2))
        step["meter"].pack(fill="x")
        step["status"].configure(text="gravando…", foreground=WARN)
        self.rec_state = {"key": key, "dev": self.in_map[name], "phase": "silence", "parts": []}
        self.lbl_prompt.configure(text="🤫  Fique em SILÊNCIO total por alguns segundos\n"
                                       "(estou medindo o ruído de fundo)…", foreground=FG)
        try:
            self.recorder = Recorder(self.in_map[name], calibrar.SILENCE_S)
        except Exception as e:
            self.end_recording(error=str(e))

    def poll_recording(self):
        r, st = self.recorder, self.rec_state
        step = self.steps[st["key"]]
        total = calibrar.SILENCE_S + calibrar.SPEECH_S
        done_s = (0 if st["phase"] == "silence" else calibrar.SILENCE_S) + r.progress * (
            calibrar.SILENCE_S if st["phase"] == "silence" else calibrar.SPEECH_S)
        step["prog"]["value"] = done_s / total
        step["meter"].set(r.level)
        if not r.done:
            return
        st["parts"].append(r.finish())
        self.recorder = None
        if st["phase"] == "silence":
            st["phase"] = "speech"
            self.lbl_prompt.configure(text="🎙  Agora LEIA EM VOZ ALTA, do jeito que você fala jogando:\n" +
                                           calibrar.TEXTO.replace("\n   ", "\n").strip())
            try:
                self.recorder = Recorder(st["dev"], calibrar.SPEECH_S)
            except Exception as e:
                self.end_recording(error=str(e))
            return
        audio = np.concatenate(st["parts"])
        REC_DIR.mkdir(exist_ok=True)
        sf.write(REC_DIR / f"{st['key']}.wav", audio, SR)
        ok, msg = calibrar.level_message(audio)
        self.end_recording(ok=ok, msg=msg)

    def end_recording(self, ok=False, msg="", error=None):
        st = self.rec_state
        step = self.steps[st["key"]]
        if self.recorder is not None:
            self.recorder.finish()
            self.recorder = None
        step["prog"].pack_forget()
        step["meter"].pack_forget()
        for k, s in self.steps.items():
            for b in ("btn", "btn_att"):
                s[b].configure(state="normal")
            s["btn_play"].configure(state="normal" if self.slots.get(k) else "disabled")
        if error:
            messagebox.showerror("AudioImprover", f"Não consegui gravar desse microfone:\n\n{error}")
            self.lbl_prompt.configure(text="A gravação falhou. Escolha outro microfone ou clique em \"↻ Atualizar\" "
                                           "na aba Usar.", foreground=BAD)
        else:
            key = st["key"]
            self.set_slot(key, REC_DIR / f"{key}.wav")
            if not ok:
                step["status"].configure(foreground=WARN)
            self.cfg[f"arquivo_{key}"] = None
            self.cfg["entrada" if key == "ruim" else "mic_bom"] = step["cb"].get()
            other = "bom" if key == "ruim" else "ruim"
            if self.slots.get(other) is None:
                nxt = (f"Clique em ▶ Ouvir para conferir. Agora faça o mesmo no fone {other.upper()} "
                       "(se trocou de fone, clique em \"↻ Atualizar\" na aba Usar).")
            else:
                nxt = "Os dois áudios estão prontos. Confira com ▶ Ouvir e clique em \"Gerar perfil\"."
            self.lbl_prompt.configure(text=(msg + "\n" if msg else "") + nxt, foreground=FG if ok else WARN)
            self.save_cfg()
        self.rec_state = None
        self.update_build_button()

    # ---------------------------------------------------------- áudios (gravados ou anexados)
    def set_slot(self, key, path: Path | None):
        step = self.steps[key]
        self.slots[key] = path
        if path is None:
            step["status"].configure(text="Nenhum áudio ainda", foreground=MUTED)
            step["btn_play"].configure(state="disabled")
            return
        dur = ""
        try:
            dur = f"  ·  {sf.info(str(path)).duration:.0f} s"
        except Exception:
            try:
                import av
                with av.open(str(path)) as c:
                    if c.duration:
                        dur = f"  ·  {c.duration / 1_000_000:.0f} s"
            except Exception:
                pass
        origin = "gravado aqui" if path.parent == REC_DIR else "anexado"
        step["status"].configure(text=f"✓ {path.name}{dur}  ({origin})", foreground=GOOD)
        step["btn_play"].configure(state="normal")

    def attach(self, key):
        types = [("Áudio", "*.wav *.mp3 *.m4a *.flac *.ogg *.aac *.wma *.opus"), ("Todos", "*.*")]
        name = "RUIM (o fone que você vai usar)" if key == "ruim" else "BOM (a voz boa)"
        p = filedialog.askopenfilename(title=f"Escolha o áudio do fone {name}", filetypes=types)
        if not p:
            return
        try:
            x, sr = load_audio(p)
        except Exception as e:
            messagebox.showerror("AudioImprover", str(e))
            return
        if len(x) < sr * 5:
            messagebox.showwarning("AudioImprover", "Esse áudio é muito curto. Grave pelo menos uns 15 segundos falando.")
        self.set_slot(key, Path(p))
        self.cfg[f"arquivo_{key}"] = p
        self.save_cfg()
        self.update_build_button()

    def swap_slots(self):
        a, b = self.slots.get("ruim"), self.slots.get("bom")
        self.stop_playing()
        self.set_slot("ruim", b)
        self.set_slot("bom", a)
        self.cfg["arquivo_ruim"] = str(b) if b else None
        self.cfg["arquivo_bom"] = str(a) if a else None
        self.save_cfg()
        self.update_build_button()

    def play(self, key):
        if self.playing == key:
            self.stop_playing()
            return
        self.stop_playing()
        path = self.slots.get(key)
        if path is None:
            return
        try:
            x, sr = load_audio(path)
            sd.play(x.astype(np.float32), sr)
        except Exception as e:
            messagebox.showerror("AudioImprover", f"Não consegui tocar o áudio:\n\n{e}")
            return
        self.playing = key
        self.steps[key]["btn_play"].configure(text="■  Parar")
        self._play_job = self.after(int(len(x) / sr * 1000) + 200, self.stop_playing)

    def stop_playing(self):
        if self.playing is None:
            return
        try:
            sd.stop()
        except Exception:
            pass
        self.steps[self.playing]["btn_play"].configure(text="▶  Ouvir")
        if getattr(self, "_play_job", None):
            self.after_cancel(self._play_job)
            self._play_job = None
        self.playing = None

    # ---------------------------------------------------------- perfil
    def update_build_button(self):
        ready = all(self.slots.get(k) is not None and self.slots[k].exists() for k in ("ruim", "bom"))
        self.btn_build.configure(state="normal" if ready else "disabled")

    def build_profile(self):
        self.stop_playing()
        self.run_build(self.slots["ruim"], self.slots["bom"])

    def run_build(self, bad: Path, good: Path):
        self.btn_build.configure(state="disabled")
        self.lbl_prompt.configure(text="Calculando a correção…", foreground=FG)
        result = {}

        def work():
            try:
                result["p"] = calibrar.build(bad, good, verbose=False)
            except Exception as e:  # noqa: BLE001
                result["e"] = e

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def wait():
            if th.is_alive():
                self.after(100, wait)
                return
            self.update_build_button()
            if "e" in result:
                self.lbl_prompt.configure(text=f"Não deu para gerar o perfil: {result['e']}", foreground=BAD)
                return
            self.profile = result["p"]
            self.update_profile_ui()
            self.lbl_prompt.configure(text="✓ Perfil pronto! Vá na aba Usar e clique em Ligar.", foreground=GOOD)
            self.restart_if_running()
        wait()

    def update_profile_ui(self):
        self.curve.show(self.profile)
        self.update_apo_ui()
        if self.profile is None:
            self.chk_eq.configure(state="disabled", text="Timbre do mic bom (calibre primeiro)")
            self.lbl_bands.configure(text="")
            return
        self.chk_eq.configure(state="normal", text="Timbre do mic bom (EQ)")
        bands = "   ·   ".join(f"{n} {v:+.0f} dB" for n, v in calibrar.band_summary(self.profile))
        self.lbl_bands.configure(text=bands)

    # ---------------------------------------------------------- loop e saída
    def tick(self):
        if self.recorder is not None:
            self.poll_recording()
        if self.engine.running:
            self.m_in.set(self.engine.levels["in"])
            self.m_out.set(self.engine.levels["out"])
        else:
            self.m_in.set(0)
            self.m_out.set(0)
        self.after(50, self.tick)

    def save_cfg(self):
        cable = next((n for n in self.out_map if "cable input" in n.lower()), None)
        self.cfg.update(saida_manual=bool(cable) and self.cb_out.get() != cable, me_ouvir=self.cb_mon.get(),
                        ligar_ao_abrir=self.v_auto.get(), modo=self.cb_mode.get())
        self.cfg.update(entrada=self.cb_in.get(), saida=self.cb_out.get(), ruido_on=self.v_nr.get(),
                        eq_on=self.v_eq.get(), comp_on=self.v_comp.get(), forca_ruido=round(self.v_nr_s.get()),
                        forca_eq=round(self.v_eq_s.get()), ganho=round(self.v_gain.get(), 1))
        devices.save_config(**self.cfg)

    def on_close(self):
        try:
            self.save_cfg()
        finally:
            self.engine.stop()
            if self.recorder is not None:
                self.recorder.finish()
            self.destroy()


def main():
    try:  # texto nítido em telas com escala (125%, 150%)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
