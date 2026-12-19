"""
Platina AI - Overlay
Fica por cima do jogo mostrando o que você precisa fazer para platinar:
roteiro em checklist, lista de troféus, perdíveis, dicas e progresso salvo.

Instalação:
    pip install psutil keyboard
    (psutil é obrigatório; keyboard é opcional e só serve para os atalhos de teclado dentro do jogo)

Chave da API (necessária só para gerar os roteiros com IA). Use UMA das duas:
    Google Gemini (tem plano gratuito):  GEMINI_API_KEY      (chave em aistudio.google.com)
    Anthropic Claude (pago por uso):     ANTHROPIC_API_KEY   (chave em console.anthropic.com)

    Windows (PowerShell):  setx GEMINI_API_KEY "sua-chave"    (depois abra um novo terminal)
    Linux/macOS:           export GEMINI_API_KEY="sua-chave"

    Se as duas existirem, o Gemini é usado. Para forçar o Claude: setx PLATINA_PROVIDER "claude"

Sincronizar com a Steam (opcional, para ele ler as conquistas que você JÁ TEM e montar o roteiro só do que falta):
    1) Crie uma chave grátis em steamcommunity.com/dev/apikey (no campo de domínio pode escrever localhost)
    2) setx STEAM_API_KEY "sua-chave-steam"      (depois abra um novo terminal)
    3) Na Steam: Perfil > Editar perfil > Configurações de privacidade > "Detalhes do jogo" = Público
    O seu SteamID é detectado sozinho no Windows. Se não achar, defina STEAM_ID com o seu SteamID64.
    Sem Steam (PlayStation, Xbox etc.), use o botão "Meu progresso" e descreva o que você já fez.

Rodar:
    python platina_overlay.py
    (no Windows, pythonw platina_overlay.py roda sem janela de terminal)

Atalhos (funcionam com o jogo em foco, se o pacote keyboard estiver instalado):
    F8  = mostrar / esconder o overlay
    F9  = marcar o passo atual como feito
    F10 = modo click-through (o mouse atravessa o overlay; só Windows)
"""

import json
import os
import queue
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

import psutil

try:
    import keyboard  # opcional: atalhos globais
except Exception:
    keyboard = None

# ======================= CONFIGURAÇÕES =======================
API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")      # Claude (Anthropic)
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")      # Gemini (Google)
MODEL = "claude-sonnet-5-5"
GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]   # tentados se o principal der erro de cota
_forced = os.environ.get("PLATINA_PROVIDER", "").lower()
if _forced in ("claude", "gemini"):
    PROVIDER = _forced
else:
    PROVIDER = "gemini" if GEMINI_KEY else "claude"
HAS_KEY = bool(GEMINI_KEY if PROVIDER == "gemini" else API_KEY)
KEY_HELP = "GEMINI_API_KEY (Google) ou ANTHROPIC_API_KEY (Claude)"
STEAM_KEY = os.environ.get("STEAM_API_KEY", "")        # chave da Steam Web API
STEAM_ID = os.environ.get("STEAM_ID", "")              # SteamID64 (opcional: tenta detectar sozinho)
USE_WEB_SEARCH = True       # True = roteiro mais atual (patches, DLCs), porém mais caro. False = mais barato.
AUTO_GENERATE = True        # True = gera o roteiro sozinho ao detectar um jogo novo (uma vez por jogo; fica salvo).
START_VISIBLE = True        # True = o overlay já abre na tela ao iniciar.
SCAN_EVERY_SECONDS = 15
DATA_FILE = Path.home() / ".platina_overlay.json"

W, H = 400, 660             # tamanho da janela
WRAP = 340                  # largura do texto

# Cores
BG, CARD, FG = "#12151f", "#1c2030", "#eef0fa"
MUTED, ACCENT, GOLD = "#9aa2c4", "#6c8cff", "#f0c040"
GREEN, RED = "#4cd08a", "#ff6b81"

# ======================= DETECÇÃO DE JOGO =======================
IGNORE = re.compile(
    r"^(Steamworks Shared|SteamVR|Proton.*|Steam Linux Runtime.*|SteamLinuxRuntime.*|"
    r"Wallpaper Engine|Steam Controller.*|Epic Online Services|Launcher|Redist.*|DirectX)$",
    re.I,
)
PATTERNS = [
    re.compile(r"steamapps[\\/]common[\\/]([^\\/]+)", re.I),
    re.compile(r"GOG Galaxy[\\/]Games[\\/]([^\\/]+)", re.I),
    re.compile(r"Epic Games[\\/]([^\\/]+)[\\/]", re.I),
]


GAME_EXE = {}   # nome do jogo -> caminho do executável (usado para achar o AppID da Steam)


def detect_games():
    found = []
    for proc in psutil.process_iter(["exe"]):
        try:
            exe = proc.info.get("exe") or ""
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
        for pat in PATTERNS:
            m = pat.search(exe)
            if m:
                name = m.group(1).strip()
                if name and not IGNORE.match(name) and name not in found:
                    found.append(name)
                    GAME_EXE[name] = exe
                break
    return found


# ======================= DADOS (roteiros + progresso) =======================
def load_data():
    try:
        d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("guides", {})
    d.setdefault("progress", {})
    d.setdefault("notes", {})
    d.setdefault("appids", {})
    d.setdefault("alpha", 0.92)
    return d


def save_data(d):
    try:
        DATA_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


# ======================= IA =======================
PROMPT = (
    'Você é um especialista em troféus e conquistas de videogames. Gere o roteiro COMPLETO da platina '
    '(ou de 100% das conquistas) do jogo "__GAME__".\n'
    "Responda SOMENTE com um JSON válido, sem markdown e sem texto antes ou depois, neste formato:\n"
    "{\n"
    '  "resumo": "2 a 3 frases sobre o que esperar",\n'
    '  "dificuldade": 7,\n'
    '  "horas": "60-80h",\n'
    '  "jogatinas": 2,\n'
    '  "online": false,\n'
    '  "perdiveis": true,\n'
    '  "passos": [{"fase": "nome da fase", "titulo": "ação curta", "detalhe": "como fazer, com dicas", '
    '"tags": ["perdivel", "dificil", "online", "dlc"]}],\n'
    '  "trofeus": [{"nome": "...", "tipo": "platina|ouro|prata|bronze", "como": "como conseguir", "perdivel": false}],\n'
    '  "dicas": ["dica geral 1", "dica geral 2"]\n'
    "}\n"
    "Regras: os passos devem estar na ordem ideal para platinar, de 15 a 40 itens, agrupados em fases; "
    "liste TODOS os troféus (inclua a platina), e se houver mais de 60, liste os 60 mais relevantes; "
    "use tags só quando valer a pena; português do Brasil; detalhes com no máximo 2 frases; "
    "use a busca na web para informações atuais (patches, DLCs); não invente nada, e se tiver dúvida, diga isso no detalhe."
)


class ApiError(RuntimeError):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _post_json(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise ApiError(
                401,
                "A chave da API está vazia ou foi recusada (erro 401). Confira se a variável de ambiente "
                "está definida NESTE terminal (veja o topo do arquivo).",
            )
        raise ApiError(e.code, f"Erro {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}")


def _ask_claude_text(prompt):
    body = {"model": MODEL, "max_tokens": 8000, "messages": [{"role": "user", "content": prompt}]}
    if USE_WEB_SEARCH:
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 4}]
    data = _post_json(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        body,
    )
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _ask_gemini_text(prompt, model, search):
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 8192},
    }
    if search:
        body["tools"] = [{"google_search": {}}]
    data = _post_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": GEMINI_KEY, "content-type": "application/json"},
        body,
    )
    cands = data.get("candidates") or []
    if not cands:
        raise RuntimeError("O Gemini não devolveu resposta (pode ter sido bloqueada). Tente de novo.")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _ask_gemini_with_fallback(prompt):
    """Tenta o modelo principal (com busca e sem busca) e depois os modelos de reserva."""
    models = []
    for m in [GEMINI_MODEL] + GEMINI_FALLBACKS:
        if m not in models:
            models.append(m)
    last = None
    for model in models:
        for search in ([True, False] if USE_WEB_SEARCH else [False]):
            try:
                return _ask_gemini_text(prompt, model, search)
            except ApiError as e:
                if e.code not in (400, 404, 429, 500, 503):
                    raise  # chave inválida, sem permissão etc.: não adianta tentar outro modelo
                last = e
    if last is not None and last.code == 429:
        raise RuntimeError(
            "A cota do Gemini acabou para todos os modelos que tentei. Opções: esperar o reset diário "
            "(meia-noite no horário do Pacífico), ver os limites em aistudio.google.com/rate-limit, "
            "ativar o faturamento no AI Studio, ou usar a chave do Claude (ANTHROPIC_API_KEY)."
        )
    raise last


def ask_claude(game, extra=""):
    """Gera o roteiro com o provedor configurado (Gemini ou Claude)."""
    prompt = PROMPT.replace("__GAME__", game) + extra
    text = _ask_gemini_with_fallback(prompt) if PROVIDER == "gemini" else _ask_claude_text(prompt)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < 0:
        raise RuntimeError("A IA não devolveu um roteiro válido. Tente de novo.")
    try:
        return json.loads(text[a : b + 1])
    except json.JSONDecodeError:
        raise RuntimeError("A resposta veio cortada ou inválida. Tente de novo (ou use um jogo com menos troféus).")


def norm_tag(t):
    return str(t).lower().replace("í", "i").replace("é", "e").strip()


def clean(g):
    out = {
        "resumo": str(g.get("resumo", "")),
        "dificuldade": g.get("dificuldade"),
        "horas": str(g.get("horas", "")),
        "jogatinas": g.get("jogatinas"),
        "online": bool(g.get("online")),
        "perdiveis": bool(g.get("perdiveis")),
        "passos": [],
        "trofeus": [],
        "dicas": [str(x) for x in g.get("dicas", []) if x],
    }
    for s in g.get("passos", []):
        if isinstance(s, dict) and s.get("titulo"):
            out["passos"].append(
                {
                    "fase": str(s.get("fase") or "Geral"),
                    "titulo": str(s["titulo"]),
                    "detalhe": str(s.get("detalhe", "")),
                    "tags": [norm_tag(t) for t in s.get("tags", []) if isinstance(t, str)],
                }
            )
    for t in g.get("trofeus", []):
        if isinstance(t, dict) and t.get("nome"):
            out["trofeus"].append(
                {
                    "nome": str(t["nome"]),
                    "tipo": norm_tag(t.get("tipo", "")),
                    "como": str(t.get("como", "")),
                    "perdivel": bool(t.get("perdivel")),
                }
            )
    return out


TAGS = {"perdivel": "⚠ PERDÍVEL", "online": "🌐 ONLINE", "dificil": "🔥 DIFÍCIL", "dlc": "📦 DLC"}
EMOJI = {"platina": "🏆", "ouro": "🥇", "prata": "🥈", "bronze": "🥉"}


def tag_prefix(tags):
    return "".join(f"[{TAGS[t]}] " for t in tags if t in TAGS)


# ======================= STEAM =======================
def find_steam_appid(game):
    """Acha o AppID olhando o appmanifest_*.acf da biblioteca onde o jogo está instalado."""
    exe = GAME_EXE.get(game, "")
    m = re.search(r"^(.*steamapps)[\\/]common[\\/]([^\\/]+)", exe, re.I)
    if not m:
        return None
    lib, folder = m.group(1), m.group(2)
    try:
        for f in Path(lib).glob("appmanifest_*.acf"):
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if re.search(r'"installdir"\s+"' + re.escape(folder) + '"', txt, re.I):
                return int(re.search(r"appmanifest_(\d+)", f.name).group(1))
    except Exception:
        pass
    return None


def parse_loginusers(txt):
    users = re.findall(r'"(7656\d{13})"\s*\{(.*?)\}', txt, re.S)
    for sid, body in users:
        if re.search(r'"MostRecent"\s+"1"', body):
            return sid
    return users[0][0] if users else ""


def detect_steamid():
    if STEAM_ID:
        return STEAM_ID.strip()
    try:
        import winreg

        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        root = winreg.QueryValueEx(k, "SteamPath")[0]
        return parse_loginusers(Path(root, "config", "loginusers.vdf").read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return ""


def steam_achievements(appid, sid):
    qs = urllib.parse.urlencode({"appid": appid, "key": STEAM_KEY, "steamid": sid, "l": "brazilian"})
    url = "https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v0001/?" + qs
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise RuntimeError(
                "A Steam recusou o pedido (403): a chave STEAM_API_KEY está errada, ou o seu perfil / "
                "'Detalhes do jogo' está privado."
            )
        if e.code == 400:
            raise RuntimeError(
                "A Steam não devolveu conquistas deste jogo: ele pode não ter conquistas, ou o seu perfil / "
                "'Detalhes do jogo' está privado."
            )
        raise RuntimeError(f"Erro da Steam: {e.code}")
    ps = data.get("playerstats", {})
    if ps.get("success") is False:
        err = str(ps.get("error", "erro desconhecido"))
        if "public" in err.lower():
            err = "deixe 'Detalhes do jogo' como Público nas configurações de privacidade do seu perfil Steam."
        raise RuntimeError("Não consegui ler suas conquistas: " + err)
    return ps.get("achievements") or []


def norm_name(x):
    return re.sub(r"[^a-z0-9]", "", str(x).lower())


def sync_extra(done, pend, note):
    def nm(a):
        return a.get("name") or a.get("apiname") or "?"

    lines = "\n".join(f"- {nm(a)}: {a.get('description') or '(oculta)'}" for a in pend[:80])
    if len(pend) > 80:
        lines += f"\n(e mais {len(pend) - 80} conquistas)"
    txt = (
        "\n\nCONTEXTO IMPORTANTE (tem prioridade sobre as regras acima): o jogador JÁ jogou e já conquistou "
        f"{len(done)} de {len(done) + len(pend)} conquistas. Monte o roteiro SÓ do que falta, de 8 a 30 passos, "
        "na melhor ordem, sem repetir o que ele já fez. Em \"trofeus\" liste somente os que faltam, "
        "usando exatamente os nomes abaixo.\n"
        f"CONQUISTAS QUE FALTAM (nome: descrição):\n{lines}\n"
    )
    if done:
        txt += "JÁ CONQUISTADAS: " + ", ".join(nm(a) for a in done[:60]) + "\n"
    if note:
        txt += f"Observação do jogador: {note}\n"
    return txt


def merge_steam(raw, ach):
    """Troca a lista de troféus da IA pela lista real da Steam (feitas e pendentes)."""
    ai = {norm_name(t["nome"]): t for t in raw["trofeus"]}
    pend, done = [], []
    for a in ach:
        nome = a.get("name") or a.get("apiname") or "?"
        feito = bool(a.get("achieved"))
        t = ai.get(norm_name(nome))
        como = a.get("description") or ""
        if t and t["como"] and not feito:
            como = t["como"]
        item = {
            "nome": nome, "tipo": "", "como": como,
            "perdivel": bool(t and t["perdivel"]) and not feito, "feito": feito,
        }
        (done if feito else pend).append(item)
    raw["trofeus"] = pend + done
    raw["steam"] = {"done": len(done), "total": len(ach)}
    return raw


def btn(parent, text, cmd, fg=FG, bg=CARD, **kw):
    return tk.Button(
        parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=ACCENT, activeforeground=BG,
        relief="flat", bd=0, padx=8, pady=3, cursor="hand2", **kw
    )


# ======================= APP =======================
class App:
    def __init__(self):
        self.data = load_data()
        self.q = queue.Queue()
        self.game = ""
        self.manual = False
        self.guide = None
        self.busy = False
        self.msg = "Abra um jogo (Steam, Epic ou GOG) que eu detecto sozinho.\nOu digite o nome do jogo lá embaixo."
        self.compact = False
        self.click_through = False
        self.armed = False
        self.tab = "roteiro"
        self.step_vars, self.trophy_vars, self.step_cbs = [], [], {}

        r = self.root = tk.Tk()
        r.title("Platina AI")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", float(self.data.get("alpha", 0.92)))
        r.configure(bg=BG)
        r.geometry(f"{W}x{H}+{r.winfo_screenwidth() - W - 16}+16")

        self.build_ui()
        self.refresh_all()

        if not START_VISIBLE:
            r.withdraw()
        self.setup_hotkeys()
        r.after(100, self.pump)
        r.after(800, self.scan_loop)

    # ---------- fila (thread-safe) ----------
    def post(self, fn):
        self.q.put(fn)

    def pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    # ---------- interface ----------
    def build_ui(self):
        r = self.root
        self.f_norm = tkfont.Font(family="Segoe UI", size=10)
        self.f_bold = tkfont.Font(family="Segoe UI", size=11, weight="bold")
        self.f_small = tkfont.Font(family="Segoe UI", size=9)
        self.f_done = tkfont.Font(family="Segoe UI", size=10, overstrike=True)
        self.f_title = tkfont.Font(family="Segoe UI", size=13, weight="bold")

        head = tk.Frame(r, bg=CARD)
        head.pack(fill="x")
        self.title_lbl = tk.Label(head, text="🏆 Platina AI", bg=CARD, fg=GOLD, font=self.f_title, anchor="w")
        self.title_lbl.pack(side="left", padx=10, pady=6, fill="x", expand=True)
        for text, cmd in (("✕", self.quit), ("—", r.withdraw), ("◐", self.toggle_compact), ("⟳", self.regen)):
            btn(head, text, cmd).pack(side="right", padx=1, pady=4)
        for w in (head, self.title_lbl):
            w.bind("<ButtonPress-1>", self.drag_start)
            w.bind("<B1-Motion>", self.drag_move)

        self.meta = tk.Label(r, text="", bg=BG, fg=MUTED, font=self.f_small, anchor="w", justify="left", wraplength=W - 20)
        self.meta.pack(fill="x", padx=10, pady=(6, 0))

        prog = tk.Frame(r, bg=BG)
        prog.pack(fill="x", padx=10, pady=(4, 0))
        self.pbar = tk.Canvas(prog, height=10, bg=BG, highlightthickness=0)
        self.pbar.pack(fill="x")
        self.pbar.bind("<Configure>", lambda e: self.update_progress())
        self.prog_lbl = tk.Label(prog, text="", bg=BG, fg=MUTED, font=self.f_small, anchor="w")
        self.prog_lbl.pack(fill="x")

        self.now = tk.Frame(r, bg=CARD, padx=10, pady=8)
        self.now.pack(fill="x", padx=8, pady=(6, 4))
        self.now_phase = tk.Label(self.now, bg=CARD, fg=ACCENT, font=self.f_small, anchor="w")
        self.now_title = tk.Label(self.now, bg=CARD, fg=FG, font=self.f_bold, wraplength=WRAP, justify="left", anchor="w")
        self.now_detail = tk.Label(self.now, bg=CARD, fg=MUTED, font=self.f_norm, wraplength=WRAP, justify="left", anchor="w")
        self.now_btn = btn(self.now, "✔ Feito (F9)", self.mark_next, fg=BG, bg=GREEN)
        for w in (self.now_phase, self.now_title, self.now_detail):
            w.pack(fill="x", anchor="w")
        self.now_btn.pack(anchor="w", pady=(6, 0))

        # ----- parte principal (some no modo compacto) -----
        self.main = tk.Frame(r, bg=BG)
        self.main.pack(fill="both", expand=True)

        tabs = tk.Frame(self.main, bg=BG)
        tabs.pack(fill="x", padx=8)
        self.tab_btns = {}
        for key, label in (("roteiro", "📋 Roteiro"), ("trofeus", "🏆 Troféus"), ("dicas", "💡 Dicas")):
            b = btn(tabs, label, lambda k=key: self.set_tab(k))
            b.pack(side="left", padx=(0, 4), pady=2)
            self.tab_btns[key] = b

        body = tk.Frame(self.main, bg=BG)
        body.pack(fill="both", expand=True, padx=8, pady=4)
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        sb = tk.Scrollbar(body, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG)
        win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        wheel = lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units")
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

        foot = tk.Frame(self.main, bg=CARD, padx=8, pady=6)
        foot.pack(fill="x")
        row = tk.Frame(foot, bg=CARD)
        row.pack(fill="x")
        self.entry = tk.Entry(row, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=self.f_norm)
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", lambda e: self.use_manual())
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_force())
        btn(row, "Usar jogo", self.use_manual).pack(side="left", padx=(6, 0))

        row2 = tk.Frame(foot, bg=CARD)
        row2.pack(fill="x", pady=(6, 0))
        tk.Label(row2, text="Opacidade", bg=CARD, fg=MUTED, font=self.f_small).pack(side="left")
        sc = tk.Scale(
            row2, from_=35, to=100, orient="horizontal", showvalue=False, length=90, bg=CARD, fg=FG,
            troughcolor=BG, highlightthickness=0, bd=0, command=self.set_alpha,
        )
        sc.set(int(float(self.data.get("alpha", 0.92)) * 100))
        sc.pack(side="left", padx=6)
        btn(row2, "🌐 Navegador", self.open_browser).pack(side="left", padx=(0, 4))
        if keyboard and os.name == "nt":
            self.ct_btn = btn(row2, "👻 Click-through (F10)", self.toggle_click)
            self.ct_btn.pack(side="left")

        row3 = tk.Frame(foot, bg=CARD)
        row3.pack(fill="x", pady=(6, 0))
        btn(row3, "🔄 Sincronizar Steam", self.sync_steam).pack(side="left", padx=(0, 4))
        btn(row3, "📝 Meu progresso", self.edit_note).pack(side="left")

        self.set_tab("roteiro")

    # ---------- janela ----------
    def drag_start(self, e):
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def set_alpha(self, v):
        a = int(float(v)) / 100
        self.root.attributes("-alpha", a)
        self.data["alpha"] = a
        save_data(self.data)

    def toggle_compact(self):
        self.compact = not self.compact
        if self.compact:
            self.main.pack_forget()
            self.root.update_idletasks()
            self.root.geometry(f"{W}x{self.root.winfo_reqheight()}")
        else:
            self.main.pack(fill="both", expand=True)
            self.root.geometry(f"{W}x{H}")

    def toggle_visible(self):
        if self.root.state() == "withdrawn":
            self.pop_up()
        else:
            self.root.withdraw()

    def pop_up(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)

    def toggle_click(self):
        if os.name != "nt":
            return
        import ctypes

        self.click_through = not self.click_through
        u = ctypes.windll.user32
        hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        style = u.GetWindowLongW(hwnd, -20)
        style = (style | 0x80000 | 0x20) if self.click_through else (style & ~0x20)
        u.SetWindowLongW(hwnd, -20, style)
        if hasattr(self, "ct_btn"):
            self.ct_btn.config(fg=GOLD if self.click_through else FG)

    def quit(self):
        try:
            if keyboard:
                keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()

    def setup_hotkeys(self):
        if not keyboard:
            return
        try:
            for key, fn in (("f8", self.toggle_visible), ("f9", self.mark_next), ("f10", self.toggle_click)):
                keyboard.add_hotkey(key, lambda fn=fn: self.post(fn))
        except Exception:
            pass

    # ---------- detecção ----------
    def scan_loop(self):
        threading.Thread(target=self._scan_bg, daemon=True).start()
        self.root.after(SCAN_EVERY_SECONDS * 1000, self.scan_loop)

    def _scan_bg(self):
        try:
            games = detect_games()
        except Exception:
            return
        cur = self.game if (not self.manual and self.game in games) else ""
        g = cur or (games[0] if games else "")
        self.post(lambda: self.on_scan(g))

    def on_scan(self, g):
        if g and (g != self.game or self.manual):
            self.set_game(g, manual=False, popup=True)
        elif not g and self.game and not self.manual:
            self.game = ""
            self.guide = None
            self.msg = "Nenhum jogo detectado. Fico de olho para você."
            self.title_lbl.config(text="🏆 Platina AI")
            self.step_vars, self.trophy_vars = [], []
            self.refresh_all()

    def use_manual(self):
        g = self.entry.get().strip()
        if g:
            self.entry.delete(0, "end")
            self.set_game(g, manual=True, popup=False)

    # ---------- jogo / roteiro ----------
    def key(self):
        return self.game.lower()

    def set_game(self, game, manual, popup):
        self.game, self.manual = game, manual
        t = game if len(game) <= 26 else game[:25] + "…"
        self.title_lbl.config(text=f"🎮 {t}")
        cached = self.data["guides"].get(self.key())
        if cached:
            self.load_guide(cached)
        else:
            self.guide = None
            self.step_vars, self.trophy_vars = [], []
            self.msg = f"Ainda não tenho o roteiro de {game}."
            if HAS_KEY and AUTO_GENERATE:
                self.generate()
            else:
                if not HAS_KEY:
                    self.msg += (
                        f"\n\nPara gerar o roteiro com IA, defina a variável {KEY_HELP} "
                        "(veja o topo do arquivo). Enquanto isso, use o botão 🌐 Navegador."
                    )
                else:
                    self.msg += "\n\nClique em ⟳ para gerar."
                self.refresh_all()
        if popup:
            self.pop_up()

    def load_guide(self, guide):
        self.guide = guide
        prog = self.data["progress"].get(self.key(), {})
        self.step_vars = [tk.BooleanVar(value=bool(prog.get(f"s{i}"))) for i in range(len(guide["passos"]))]
        self.trophy_vars = [tk.BooleanVar(value=bool(prog.get(f"t{i}"))) for i in range(len(guide["trofeus"]))]
        self.refresh_all()

    def regen(self):
        if not self.game or self.busy:
            return
        if self.guide and not self.armed:
            self.armed = True
            self.msg_now = "Clique em ⟳ de novo para regenerar o roteiro (isso apaga o seu progresso)."
            self.update_now()
            self.root.after(4000, self.disarm)
            return
        self.armed = False
        self.generate()

    def disarm(self):
        self.armed = False
        self.msg_now = ""
        self.update_now()

    def generate(self):
        g = self.game
        if not g or self.busy:
            return
        if not HAS_KEY:
            self.msg = f"Defina a variável {KEY_HELP} para gerar roteiros com IA (veja o topo do arquivo)."
            self.refresh_all()
            return
        self.busy = True
        self.msg = f"⏳ Gerando o roteiro completo de {g}…\nIsso leva de 30 a 90 segundos e só acontece uma vez por jogo."
        self.guide = None
        self.step_vars, self.trophy_vars = [], []
        self.refresh_all()

        extra = self.note_extra()

        def work():
            try:
                guide = clean(ask_claude(g, extra))
                if not guide["passos"]:
                    raise RuntimeError("A IA não devolveu passos. Tente de novo.")
                self.data["guides"][g.lower()] = guide
                self.data["progress"][g.lower()] = {}
                save_data(self.data)
                self.post(lambda: self.after_gen(g, guide, None))
            except Exception as e:
                err = str(e)
                self.post(lambda: self.after_gen(g, None, err))

        threading.Thread(target=work, daemon=True).start()

    # ---------- progresso do jogador (Steam / observação) ----------
    def note_extra(self):
        n = self.data["notes"].get(self.key(), "").strip()
        if not n:
            return ""
        return (
            f'\n\nO jogador informou o progresso atual dele: "{n}". Adapte o roteiro: '
            "não repita o que ele já fez e comece pelo que falta."
        )

    def info(self, text):
        top = tk.Toplevel(self.root)
        top.title("Platina AI")
        top.configure(bg=CARD)
        top.attributes("-topmost", True)
        tk.Label(top, text=text, bg=CARD, fg=FG, font=self.f_norm, wraplength=380, justify="left").pack(padx=14, pady=(14, 8))
        btn(top, "OK", top.destroy, bg=BG).pack(pady=(0, 12))
        top.geometry(f"+{max(self.root.winfo_x() - 120, 20)}+{self.root.winfo_y() + 80}")

    def edit_note(self):
        if not self.game:
            self.info("Abra um jogo (ou digite o nome dele) primeiro.")
            return
        top = tk.Toplevel(self.root)
        top.title("Meu progresso")
        top.configure(bg=CARD)
        top.attributes("-topmost", True)
        top.geometry(f"400x300+{max(self.root.winfo_x() - 120, 20)}+{self.root.winfo_y() + 80}")
        tk.Label(
            top, text=f"O que você já fez em {self.game}?\n(ex.: zerei a história, nível 40, falta a DLC e os colecionáveis)",
            bg=CARD, fg=FG, font=self.f_norm, wraplength=370, justify="left",
        ).pack(padx=12, pady=(12, 6), anchor="w")
        txt = tk.Text(top, height=7, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=self.f_norm, wrap="word")
        txt.pack(fill="both", expand=True, padx=12)
        txt.insert("1.0", self.data["notes"].get(self.key(), ""))
        txt.focus_force()

        def save(regen):
            self.data["notes"][self.key()] = txt.get("1.0", "end").strip()
            save_data(self.data)
            top.destroy()
            if regen:
                self.generate()

        row = tk.Frame(top, bg=CARD)
        row.pack(fill="x", padx=12, pady=10)
        btn(row, "Salvar", lambda: save(False), bg=BG).pack(side="left")
        btn(row, "Salvar e gerar roteiro do que falta", lambda: save(True), fg=BG, bg=GREEN).pack(side="left", padx=6)

    def sync_steam(self):
        g = self.game
        if not g or self.busy:
            if not g:
                self.info("Abra um jogo da Steam (ou digite o nome dele) primeiro.")
            return
        if not STEAM_KEY:
            self.info(
                "Para ler as suas conquistas da Steam:\n\n"
                "1) Crie uma chave grátis em steamcommunity.com/dev/apikey (no campo de domínio escreva localhost). "
                "Contas limitadas da Steam podem não conseguir a chave.\n"
                "2) No PowerShell: setx STEAM_API_KEY \"sua-chave\"  e abra um novo terminal.\n"
                "3) Na Steam: Perfil > Editar perfil > Privacidade > 'Detalhes do jogo' = Público.\n\n"
                "Sem Steam? Use o botão 'Meu progresso' e descreva o que você já fez."
            )
            return
        if not HAS_KEY:
            self.info(
                f"Para montar o roteiro do que falta, preciso de uma chave de IA: defina {KEY_HELP} "
                "(veja o topo do arquivo).\n\nSe você já definiu, lembre que o setx só vale para terminais "
                "NOVOS: feche este programa, abra outro PowerShell e rode de novo."
            )
            return
        self.busy = True
        self.msg_now = "⏳ Lendo suas conquistas na Steam e montando o roteiro do que falta…"
        self.update_now()
        note = self.data["notes"].get(g.lower(), "").strip()

        def work():
            try:
                appid = self.data["appids"].get(g.lower()) or find_steam_appid(g)
                if not appid:
                    raise RuntimeError(
                        "Não achei o ID Steam deste jogo. Só consigo sincronizar jogos da Steam instalados "
                        "e detectados automaticamente (não os digitados à mão)."
                    )
                self.data["appids"][g.lower()] = appid
                sid = detect_steamid()
                if not sid:
                    raise RuntimeError("Não achei o seu SteamID. Defina a variável STEAM_ID com o seu SteamID64 (veja o topo do arquivo).")
                ach = steam_achievements(appid, sid)
                if not ach:
                    raise RuntimeError("Este jogo não tem conquistas na Steam.")
                done = [a for a in ach if a.get("achieved")]
                pend = [a for a in ach if not a.get("achieved")]
                if pend:
                    raw = clean(ask_claude(g, sync_extra(done, pend, note)))
                    if not raw["passos"]:
                        raise RuntimeError("A IA não devolveu passos. Tente de novo.")
                else:
                    raw = clean({
                        "resumo": "Você já tem todas as conquistas deste jogo! 🏆",
                        "passos": [{"fase": "Concluído", "titulo": "Nada a fazer: 100% das conquistas", "detalhe": ""}],
                    })
                guide = merge_steam(raw, ach)
                self.data["guides"][g.lower()] = guide
                self.data["progress"][g.lower()] = {f"t{i}": True for i, t in enumerate(guide["trofeus"]) if t.get("feito")}
                save_data(self.data)
                self.post(lambda: self.after_sync(g, guide, None))
            except Exception as e:
                err = str(e)
                self.post(lambda: self.after_sync(g, None, err))

        threading.Thread(target=work, daemon=True).start()

    def after_sync(self, g, guide, err):
        self.busy = False
        self.msg_now = ""
        if g != self.game:
            self.update_now()
            return
        if err:
            self.update_now()
            self.info(err)
        else:
            self.load_guide(guide)

    def after_gen(self, g, guide, err):
        self.busy = False
        if g != self.game:
            return
        if err:
            self.msg = "Não consegui gerar o roteiro.\n\n" + err
            self.refresh_all()
        else:
            self.load_guide(guide)

    # ---------- progresso ----------
    def save_progress(self):
        p = {}
        for i, v in enumerate(self.step_vars):
            if v.get():
                p[f"s{i}"] = True
        for i, v in enumerate(self.trophy_vars):
            if v.get():
                p[f"t{i}"] = True
        self.data["progress"][self.key()] = p
        save_data(self.data)

    def on_step(self, i):
        self.style_cb(self.step_cbs.get(("s", i)), self.step_vars[i].get())
        self.save_progress()
        self.update_progress()
        self.update_now()

    def on_trophy(self, i):
        self.style_cb(self.step_cbs.get(("t", i)), self.trophy_vars[i].get())
        self.save_progress()
        self.update_progress()

    def style_cb(self, cb, done):
        if cb is not None:
            cb.configure(fg=MUTED if done else FG, font=self.f_done if done else self.f_norm)

    def next_step(self):
        for i, v in enumerate(self.step_vars):
            if not v.get():
                return i
        return None

    def mark_next(self):
        i = self.next_step()
        if i is not None:
            self.step_vars[i].set(True)
            self.on_step(i)

    # ---------- desenho ----------
    def refresh_all(self):
        g = self.guide
        if g:
            bits = []
            if g.get("steam"):
                bits.append(f"Steam {g['steam']['done']}/{g['steam']['total']} conquistas")
            if g.get("dificuldade") not in (None, ""):
                bits.append(f"Dificuldade {g['dificuldade']}/10")
            if g.get("horas"):
                bits.append(g["horas"])
            if g.get("jogatinas"):
                bits.append(f"{g['jogatinas']} jogatina(s)")
            if g.get("online"):
                bits.append("🌐 online")
            if g.get("perdiveis"):
                bits.append("⚠ tem perdíveis")
            self.meta.config(text="  •  ".join(bits))
        else:
            ia = ("Gemini" if PROVIDER == "gemini" else "Claude") + " ✔" if HAS_KEY else "nenhuma (sem chave)"
            self.meta.config(text=f"IA ativa: {ia}   •   Steam: {'chave ok' if STEAM_KEY else 'sem chave'}")
        self.update_progress()
        self.update_now()
        self.render_tab()

    def update_progress(self):
        c = self.pbar
        c.delete("all")
        w = max(c.winfo_width(), 50)
        c.create_rectangle(0, 0, w, 10, fill=CARD, outline="")
        if self.guide and self.step_vars:
            ds, ts = sum(v.get() for v in self.step_vars), len(self.step_vars)
            dt, tt = sum(v.get() for v in self.trophy_vars), len(self.trophy_vars)
            c.create_rectangle(0, 0, int(w * ds / ts), 10, fill=GREEN, outline="")
            self.prog_lbl.config(text=f"Passos {ds}/{ts}   •   Troféus {dt}/{tt}")
        else:
            self.prog_lbl.config(text="")

    msg_now = ""

    def update_now(self):
        if self.msg_now:
            self.now_phase.config(text="")
            self.now_title.config(text=self.msg_now)
            self.now_detail.config(text="")
            self.now_btn.config(state="disabled")
            return
        if self.busy:
            self.now_phase.config(text="")
            self.now_title.config(text="⏳ Gerando o roteiro…")
            self.now_detail.config(text="")
            self.now_btn.config(state="disabled")
            return
        if not self.guide:
            self.now_phase.config(text="AGORA")
            self.now_title.config(text="Sem roteiro por enquanto")
            self.now_detail.config(text="")
            self.now_btn.config(state="disabled")
            return
        i = self.next_step()
        if i is None:
            self.now_phase.config(text="CONCLUÍDO")
            self.now_title.config(text="🏆 Todos os passos feitos! Platina garantida.")
            self.now_detail.config(text="")
            self.now_btn.config(state="disabled")
        else:
            s = self.guide["passos"][i]
            self.now_phase.config(text=f"AGORA  •  {s['fase'].upper()}  •  passo {i + 1}/{len(self.step_vars)}")
            self.now_title.config(text=tag_prefix(s["tags"]) + s["titulo"])
            self.now_detail.config(text=s["detalhe"])
            self.now_btn.config(state="normal")

    def set_tab(self, key):
        self.tab = key
        for k, b in self.tab_btns.items():
            b.config(bg=ACCENT if k == key else CARD, fg=BG if k == key else FG)
        self.render_tab()
        self.canvas.yview_moveto(0)

    def label(self, text, fg=FG, font=None, pady=(0, 0), padx=0):
        tk.Label(
            self.inner, text=text, bg=BG, fg=fg, font=font or self.f_norm, wraplength=WRAP - padx,
            justify="left", anchor="w",
        ).pack(anchor="w", padx=(padx, 0), pady=pady)

    def check_row(self, text, detail, var, cmd, tag, i):
        row = tk.Frame(self.inner, bg=BG)
        row.pack(fill="x", anchor="w", pady=2)
        cb = tk.Checkbutton(
            row, text=text, variable=var, command=cmd, bg=BG, fg=FG, activebackground=BG, activeforeground=FG,
            selectcolor=CARD, anchor="w", justify="left", wraplength=WRAP, font=self.f_norm, cursor="hand2",
        )
        cb.pack(fill="x", anchor="w")
        self.step_cbs[(tag, i)] = cb
        if detail:
            tk.Label(
                row, text=detail, bg=BG, fg=MUTED, font=self.f_small, wraplength=WRAP - 24,
                justify="left", anchor="w",
            ).pack(anchor="w", padx=(24, 0))
        self.style_cb(cb, var.get())

    def render_tab(self):
        for w in self.inner.winfo_children():
            w.destroy()
        self.step_cbs = {}
        g = self.guide
        if not g:
            self.label(self.msg, fg=MUTED, pady=(10, 0))
            return
        if self.tab == "roteiro":
            last = None
            for i, s in enumerate(g["passos"]):
                if s["fase"] != last:
                    last = s["fase"]
                    self.label(last.upper(), fg=GOLD, font=self.f_bold, pady=(10, 2))
                self.check_row(
                    tag_prefix(s["tags"]) + s["titulo"], s["detalhe"], self.step_vars[i],
                    lambda i=i: self.on_step(i), "s", i,
                )
        elif self.tab == "trofeus":
            if not g["trofeus"]:
                self.label("Sem lista de troféus neste roteiro.", fg=MUTED, pady=(10, 0))
            for i, t in enumerate(g["trofeus"]):
                name = f"{EMOJI.get(t['tipo'], '🏅')} {t['nome']}" + ("  ⚠ PERDÍVEL" if t["perdivel"] else "")
                self.check_row(name, t["como"], self.trophy_vars[i], lambda i=i: self.on_trophy(i), "t", i)
        else:
            if g["resumo"]:
                self.label("RESUMO", fg=GOLD, font=self.f_bold, pady=(6, 2))
                self.label(g["resumo"])
            perd = [t for t in g["trofeus"] if t["perdivel"]]
            if perd:
                self.label("⚠ TROFÉUS PERDÍVEIS", fg=RED, font=self.f_bold, pady=(12, 2))
                for t in perd:
                    self.label(f"• {t['nome']}: {t['como']}", padx=8)
            if g["dicas"]:
                self.label("💡 DICAS", fg=GOLD, font=self.f_bold, pady=(12, 2))
                for d in g["dicas"]:
                    self.label(f"• {d}", padx=8, pady=(0, 3))

    def open_browser(self):
        if not self.game:
            return
        q = urllib.parse.quote_plus(f"{self.game} platinum trophy guide")
        webbrowser.open(f"https://www.google.com/search?q={q}")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
