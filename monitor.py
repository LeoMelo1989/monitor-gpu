import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
import requests

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
PRECO_MAXIMO = 2200.00
ARQUIVO_VISTOS = "vistos.txt"

BUSCAS = [
    "RTX 3060",
    "RX 6750 XT",
    "Arc B580",
]

REGRAS_MODELO = [
    {"nome": "RTX 3060 12GB", "incluir": ["3060", "12gb"], "excluir": ["8gb", "ti", "notebook", "pc gamer"]},
    {"nome": "RX 6750 XT", "incluir": ["6750"], "excluir": ["notebook", "pc gamer"]},
    {"nome": "Intel Arc B580", "incluir": ["b580"], "excluir": ["notebook", "pc gamer"]},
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
            if 700.0 <= valor <= 10000.0:
                precos_validos.append(valor)
        except ValueError:
            continue
    return min(precos_validos) if precos_validos else None


def identificar_modelo(titulo: str) -> str | None:
    t = titulo.lower()
    for regra in REGRAS_MODELO:
        if all(p in t for p in regra["incluir"]) and not any(e in t for e in regra["excluir"]):
            return regra["nome"]
    return None


def enviar_discord(modelo: str, titulo: str, preco_str: str, link: str) -> None:
    if not DISCORD_WEBHOOK_URL:
        return
    payload = {
        "content": (
            f"🚨 **Alerta de GPU 12GB ({modelo})**\n"
            f"📌 **Oferta:** {titulo}\n"
            f"💰 **Preço detectado:** {preco_str}\n"
            f"🔗 {link}"
        )
    }
    resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=15)
    resp.raise_for_status()


def buscar_feeds() -> list[dict]:
    ofertas = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; GPUMonitorBot/1.0)"}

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

        modelo = identificar_modelo(oferta["titulo"])
        if not modelo:
            continue

        preco = extrair_preco(oferta["texto"])
        if preco is None or preco <= PRECO_MAXIMO:
            preco_str = f"R$ {preco:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if preco else "Verificar no link"
            enviar_discord(modelo, oferta["titulo"], preco_str, link)
            novos_vistos.add(link)
            time.sleep(1)

    if novos_vistos != vistos:
        salvar_vistos(novos_vistos)


if __name__ == "__main__":
    main()
