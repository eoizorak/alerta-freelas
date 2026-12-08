"""Alerta de projetos do 99Freelas no Discord.

Lê só a lista PÚBLICA de projetos (sem login, respeitando o robots.txt),
filtra pelos critérios do config.json e avisa num canal do Discord via webhook.

Dois avisos por projeto:
  1. quando o projeto é publicado (ainda exclusivo do Premium por 24h)
  2. quando ele libera para contas gratuitas

Nunca envia proposta: só avisa. A proposta sai manualmente.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BASE = "https://www.99freelas.com.br"
RAIZ = Path(__file__).parent
ARQ_CONFIG = RAIZ / "config.json"
ARQ_ESTADO = RAIZ / "state" / "seen.json"
FUSO = ZoneInfo("America/Sao_Paulo")
HEADERS = {
    "User-Agent": "alerta-freelas/1.0 (uso pessoal; le so a lista publica)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}
PAUSA_ENTRE_PAGINAS = 2.0  # segundos, pra não pesar no site
DIAS_GUARDAR_ESTADO = 10


# ---------------------------------------------------------------- coleta

def baixar_pagina(categoria: str, pagina: int) -> str:
    params = {"categoria": categoria}
    if pagina > 1:
        params["page"] = str(pagina)
    r = requests.get(f"{BASE}/projects", params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


def _int(txt: str | None) -> int | None:
    if not txt:
        return None
    m = re.search(r"\d+", txt)
    return int(m.group()) if m else None


def extrair_projetos(html: str) -> list[dict]:
    """Transforma o HTML da lista em dicionários. Ignora item que não der pra ler."""
    sopa = BeautifulSoup(html, "html.parser")
    projetos = []
    for li in sopa.select("li.result-item"):
        try:
            pid = li.get("data-id")
            link = li.select_one("h1.title a")
            if not pid or not link:
                continue
            info = li.select_one("p.information")
            info_txt = info.get_text(" ", strip=True) if info else ""
            partes = [p.strip() for p in info_txt.split("|")]

            publicado_ms = None
            b = li.select_one("b.datetime[cp-datetime]")
            if b:
                publicado_ms = int(b["cp-datetime"])

            m_prop = re.search(r"Propostas:\s*(\d+)", info_txt)
            m_int = re.search(r"Interessados:\s*(\d+)", info_txt)
            desc = li.select_one("div.description")

            projetos.append({
                "id": pid,
                "titulo": link.get_text(" ", strip=True),
                "url": BASE + link["href"].split("?")[0],
                "subcategoria": partes[0] if partes else "",
                "nivel": partes[1] if len(partes) > 1 else "",
                "propostas": int(m_prop.group(1)) if m_prop else None,
                "interessados": int(m_int.group(1)) if m_int else None,
                "publicado_ms": publicado_ms,
                "descricao": desc.get_text(" ", strip=True) if desc else "",
            })
        except Exception as e:  # um item quebrado não derruba o resto
            print(f"[aviso] item ignorado: {e}", file=sys.stderr)
    return projetos


# ---------------------------------------------------------------- filtro

def _norm(txt: str) -> str:
    return txt.lower()


def combina(projeto: dict, cfg: dict) -> tuple[bool, str]:
    texto = _norm(f"{projeto['titulo']} {projeto['subcategoria']} {projeto['descricao']}")
    for palavra in cfg["palavras_bloqueadas"]:
        if re.search(rf"(?<![a-z0-9]){re.escape(palavra.lower())}(?![a-z0-9])", texto):
            return False, f"bloqueado por '{palavra}'"
    # palavra precisa começar uma palavra no texto ("api" pega "apis", mas não "rapido")
    achadas = [p for p in cfg["palavras_chave"]
               if re.search(rf"(?<![a-z0-9à-ú]){re.escape(p.lower())}", texto)]
    if not achadas:
        return False, "sem palavra-chave"
    return True, ", ".join(achadas[:5])


# ---------------------------------------------------------------- discord

def fmt_hora(ms: int | None) -> str:
    if not ms:
        return "?"
    return datetime.fromtimestamp(ms / 1000, FUSO).strftime("%d/%m %H:%M")


def enviar_discord(webhook: str, projeto: dict, tipo: str, libera_ms: int | None, motivo: str) -> None:
    if tipo == "liberou":
        titulo_msg = "🟢 LIBEROU AGORA, já dá pra mandar proposta"
        cor = 0x2ECC71
    else:
        titulo_msg = f"🆕 Projeto novo, libera às {fmt_hora(libera_ms)}"
        cor = 0x5865F2

    desc = projeto["descricao"]
    if len(desc) > 600:
        desc = desc[:600].rsplit(" ", 1)[0] + "…"

    embed = {
        "title": projeto["titulo"][:250],
        "url": projeto["url"],
        "description": desc or "(sem descrição)",
        "color": cor,
        "fields": [
            {"name": "Propostas", "value": str(projeto["propostas"] if projeto["propostas"] is not None else "?"), "inline": True},
            {"name": "Interessados", "value": str(projeto["interessados"] if projeto["interessados"] is not None else "?"), "inline": True},
            {"name": "Nível", "value": projeto["nivel"] or "?", "inline": True},
            {"name": "Subcategoria", "value": projeto["subcategoria"] or "?", "inline": True},
            {"name": "Publicado", "value": fmt_hora(projeto["publicado_ms"]), "inline": True},
            {"name": "Combinou com", "value": motivo[:200], "inline": True},
        ],
        "footer": {"text": "99Freelas • só aviso, a proposta é manual"},
    }
    r = requests.post(webhook, json={"content": titulo_msg, "embeds": [embed]}, timeout=30)
    if r.status_code == 429:  # rate limit do Discord: espera e tenta de novo uma vez
        time.sleep(float(r.json().get("retry_after", 2)))
        r = requests.post(webhook, json={"content": titulo_msg, "embeds": [embed]}, timeout=30)
    r.raise_for_status()
    time.sleep(1)


# ---------------------------------------------------------------- estado

def carregar_estado() -> dict:
    try:
        return json.loads(ARQ_ESTADO.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def salvar_estado(estado: dict) -> None:
    limite = (datetime.now(timezone.utc) - timedelta(days=DIAS_GUARDAR_ESTADO)).timestamp() * 1000
    estado = {k: v for k, v in estado.items() if v.get("publicado_ms", 0) >= limite}
    ARQ_ESTADO.parent.mkdir(exist_ok=True)
    ARQ_ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


# ---------------------------------------------------------------- principal

def main() -> int:
    cfg = json.loads(ARQ_CONFIG.read_text(encoding="utf-8"))
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    simular = not webhook or "--simular" in sys.argv
    if simular:
        print("[modo simulação] sem DISCORD_WEBHOOK_URL: só imprime, não envia nada")

    estado = carregar_estado()
    primeira_execucao = not estado
    agora_ms = int(time.time() * 1000)
    h_excl = cfg["horas_exclusivo"] * 3600 * 1000
    janela = cfg["janela_liberado_horas"] * 3600 * 1000

    vistos: dict[str, dict] = {}
    for cat in cfg["categorias"]:
        for pagina in range(1, cfg["paginas_por_categoria"] + 1):
            try:
                html = baixar_pagina(cat, pagina)
            except requests.RequestException as e:
                print(f"[erro] {cat} p{pagina}: {e}", file=sys.stderr)
                break
            itens = extrair_projetos(html)
            print(f"{cat} p{pagina}: {len(itens)} projetos")
            if not itens:
                break
            for p in itens:
                vistos[p["id"]] = p
            time.sleep(PAUSA_ENTRE_PAGINAS)

    if not vistos:
        print("[erro] nenhum projeto lido: o layout do site pode ter mudado", file=sys.stderr)
        return 1

    enviados = 0
    for pid, p in vistos.items():
        if not p["publicado_ms"]:
            continue
        reg = estado.setdefault(pid, {"publicado_ms": p["publicado_ms"], "titulo": p["titulo"][:80]})
        libera_ms = p["publicado_ms"] + h_excl
        ok, motivo = combina(p, cfg)
        if not ok:
            reg["filtrado"] = motivo
            continue
        if p["propostas"] is not None and p["propostas"] > cfg["max_propostas"]:
            reg["filtrado"] = f"{p['propostas']} propostas"
            continue

        tipo = None
        if agora_ms >= libera_ms:
            if not reg.get("avisou_liberou") and agora_ms - libera_ms <= janela:
                tipo = "liberou"
        elif cfg["avisar_quando_publicar"] and not reg.get("avisou_novo"):
            tipo = "novo"

        if not tipo:
            continue
        # Na primeira execução só marca o que já existe como visto, pra não inundar o canal.
        if primeira_execucao and tipo == "novo":
            reg["avisou_novo"] = True
            continue

        print(f"-> {tipo}: {p['titulo']} ({p['propostas']} propostas) [{motivo}]")
        if not simular:
            try:
                enviar_discord(webhook, p, tipo, libera_ms, motivo)
            except requests.RequestException as e:
                print(f"[erro] Discord: {e}", file=sys.stderr)
                continue
        reg["avisou_liberou" if tipo == "liberou" else "avisou_novo"] = True
        enviados += 1

    if simular:
        print("[modo simulação] estado não foi salvo")
    else:
        salvar_estado(estado)
    print(f"ok: {len(vistos)} projetos lidos, {enviados} avisos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
