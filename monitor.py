import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
import requests

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
ARQUIVO_VISTOS = "vistos.txt"

# Termos pesquisados nos agregadores (Pelando e Reddit r/hardwarebrasil)
BUSCAS = [
    "Ryzen 5 7600",
    "B650",
    "DDR5 6000",
]

# Regras e teto de preço individual por componente
REGRAS_PRODUTOS = [
    {
        "nome": "Processador AMD Ryzen 5 7600 / 7600X",
        "preco_maximo": 1350.00,
        "incluir_todos": ["7600"],
        "incluir_algum": ["ryzen", "amd", "am5"],
        "excluir": ["pc gamer", "computador", "notebook", "rx 7600", "rtx", "placa de video"],
    },
    {
        "nome": "Placa-mãe AM5 B650",
        "preco_maximo": 950.00,
        "incluir_todos": ["b650"],
        "incluir_algum": ["placa", "asus", "msi", "gigabyte", "asrock", "am5", "ddr5"],
        "excluir": ["pc gamer", "computador", "notebook", "processador"],
    },
    {
        "nome": "Memória RAM DDR5 6000 MHz",
        "preco_maximo": 1500.00,
        "incluir_todos": ["ddr5", "6000"],
        "incluir_algum": ["memoria", "memória", "ram", "gb", "corsair", "kingston", "xpg", "adata", "crucial", "lexar", "team"],
        "excluir": ["notebook", "sodimm", "so-dimm", "pc gamer", "placa"],
    },
]


def carregar_vistos() -> set[str]:
    if not os.path.exists(ARQUIVO_VISTOS):
        return set()
    with open(ARQUIVO_VISTOS, "r", encoding="utf-8") as f:
        return {linha.strip() for linha in f if linha.strip()}


def salvar_vistos(vistos: set[str]) -> None:
    with open(ARQUIVO_VISTOS, "w", encoding="utf-8") as f:
        for item in sorted(vistos):
            f.write(f"{item}\n")


def extrair_preco(texto: str) -> float | None:
    matches = re.findall(r"R\$\s*(\d{1,2}\.?\d{3}(?:,\d{2})?|\d{3,4}(?:,\d{2})?)", texto, flags=re.IGNORECASE)
    precos_validos = []
    for m in matches:
        limpo = m.replace(".", "").replace(",", ".")
        try:
            valor = float(limpo)
            # Faixa plausível para peças individuais (evita confundir com parcelas)
            if 350.0 <= valor <= 8000.0:
                precos_validos.append(valor)
        except ValueError:
            continue
    return min(precos_validos) if precos_validos else None


def identificar_produto(titulo: str) -> dict | None:
    t = titulo.lower()
    for regra in REGRAS_PRODUTOS:
        tem_todos = all(p in t for p in regra["incluir_todos"])
        tem_algum = any(p in t for p in regra["incluir_algum"])
        sem_excluidos = not any(e in t for e in regra["excluir"])
        if tem_todos and tem_algum and sem_excluidos:
            return regra
    return None


def enviar_discord(categoria: str, titulo: str, preco_str: str, teto: float, link: str) -> None:
    if not DISCORD_WEBHOOK_URL:
        return
    teto_str = f"R$ {teto:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    payload = {
        "content": (
            f"🚨 **Alerta Kit AM5 — {categoria}**\n"
            f"📌 **Oferta:** {titulo}\n"
            f"💰 **Preço detectado:** {preco_str} *(teto: {teto_str})*\n"
            f"🔗 {link}"
        )
    }
    resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=15)
    resp.raise_for_status()


def buscar_feeds() -> list[dict]:
    ofertas = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AM5MonitorBot/1.0)"}

    for termo in BUSCAS:
        q = urllib.parse.quote(termo)
        urls_rss = [
            f"https://www.pelando.com.br/rss/busca?q={q}",
            f"https://www.reddit.com/r/hardwarebrasil/search.rss?q={q}&restrict_sr=1&sort=new",
        ]

        for rss_url in urls_rss:
            try:
                r = requests.get(rss_url, headers=headers, timeout=15)
                if r.status_code != 200:
                    continue
                root = ET.fromstring(r.content)

                itens = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
                for item in itens:
                    titulo_el = item.find("title") or item.find("{http://www.w3.org/2005/Atom}title")
                    link_el = item.find("link") or item.find("{http://www.w3.org/2005/Atom}link")
                    desc_el = item.find("description") or item.find("{http://www.w3.org/2005/Atom}content")

                    titulo = titulo_el.text.strip() if titulo_el is not None and titulo_el.text else ""
                    if link_el is not None:
                        link = link_el.attrib.get("href") or (link_el.text.strip() if link_el.text else "")
                    else:
                        link = ""
                    descricao = desc_el.text if desc_el is not None and desc_el.text else ""

                    if titulo and link:
                        ofertas.append({"titulo": titulo, "link": link, "texto": f"{titulo} {descricao}"})
            except Exception as e:
                print(f"Erro ao ler {rss_url}: {e}")
            time.sleep(1)

    return ofertas


def main() -> None:
    if not DISCORD_WEBHOOK_URL:
        raise RuntimeError("Configure DISCORD_WEBHOOK_URL nos Secrets do GitHub.")

    vistos = carregar_vistos()
    novos_vistos = set(vistos)
    ofertas = buscar_feeds()

    for oferta in ofertas:
        link = oferta["link"]
        if link in vistos:
            continue

        regra = identificar_produto(oferta["titulo"])
        if not regra:
            continue

        preco = extrair_preco(oferta["texto"])
        teto = regra["preco_maximo"]

        if preco is None or preco <= teto:
            preco_str = f"R$ {preco:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if preco else "Verificar no link"
            enviar_discord(regra["nome"], oferta["titulo"], preco_str, teto, link)
            novos_vistos.add(link)
            time.sleep(1)

    if novos_vistos != vistos:
        salvar_vistos(novos_vistos)


if __name__ == "__main__":
    enviar_discord("Teste de Conexão", "Monitor AM5 ativo no GitHub!", "R$ 0,00", 0.0, "https://github.com/LeoMelo1989/monitor-gpu")
    main()
