import re
from urllib.parse import unquote
from bs4 import BeautifulSoup
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
import httpx
import edge_tts

app = FastAPI(title="Stark API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; StarkBot/1.0)"}


async def clima_agora(cidade: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=HEADERS) as client:
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": cidade, "count": 1, "language": "pt", "format": "json"},
            )
            geo.raise_for_status()
            results = geo.json().get("results")
            if not results:
                return {"erro": f"Cidade '{cidade}' não encontrada."}

            loc = results[0]
            w = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": loc["latitude"],
                    "longitude": loc["longitude"],
                    "current": "temperature_2m,apparent_temperature,relative_humidity_2m",
                    "timezone": "auto",
                },
            )
            w.raise_for_status()
            cur = w.json().get("current", {})
            return {
                "local": f"{loc['name']}, {loc['country']}",
                "temperatura_c": cur.get("temperature_2m"),
                "sensacao_c": cur.get("apparent_temperature"),
                "umidade_pct": cur.get("relative_humidity_2m"),
            }
    except Exception as e:
        return {"erro": f"Falha ao consultar clima: {str(e)}"}


async def buscar_na_web(pergunta: str) -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=HEADERS, follow_redirects=True) as client:
            r = await client.get("https://html.duckduckgo.com/html/", params={"q": pergunta})
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")
            itens = []
            for card in soup.select(".result")[:3]:
                a = card.select_one(".result__a")
                snip = card.select_one(".result__snippet")
                if not a:
                    continue
                href = a.get("href", "")
                m = re.search(r"uddg=([^&]+)", href)
                url = unquote(m.group(1)) if m else href
                trecho = ""
                if url.startswith("http"):
                    try:
                        pg = await client.get(url, timeout=6.0)
                        pg_soup = BeautifulSoup(pg.text, "html.parser")
                        for tag in pg_soup(["script", "style", "nav", "footer"]):
                            tag.decompose()
                        trecho = " ".join(pg_soup.get_text(" ", strip=True).split())[:300]
                    except Exception:
                        trecho = ""
                itens.append({
                    "titulo": a.get_text(" ", strip=True),
                    "url": url,
                    "trecho_pagina": trecho or (snip.get_text(" ", strip=True) if snip else ""),
                })
            return itens
    except Exception:
        return []


@app.get("/")
async def status():
    return {"status": "online", "sistema": "J.A.R.V.I.S. / Stark API"}


@app.get("/consultar")
async def consultar(q: str = Query(..., min_length=2)):
    ql = q.strip().lower()

    if any(p in ql for p in ("clima", "tempo", "temperatura")):
        m = re.search(r"(?:clima|tempo|temperatura)(?:\s+(?:em|de|do|da))?\s+(.+)", ql)
        cidade = m.group(1).strip(" ?!.,") if m else "Belém"
        for lixo in ("jarvis", "agora", "hoje", "por favor"):
            cidade = re.sub(rf"\b{lixo}\b", "", cidade).strip(" ?!.,")
        if not cidade:
            cidade = "Belém"

        dados = await clima_agora(cidade)
        if "erro" in dados:
            return {"tipo": "clima", "resposta": dados["erro"], "dados": dados}
        return {
            "tipo": "clima",
            "resposta": f"{dados['local']}: {dados['temperatura_c']}°C",
            "dados": dados,
        }

    if "maior país do mundo" in ql or "maior pais do mundo" in ql:
        return {
            "tipo": "geografia",
            "resposta": "A Rússia é o maior país do mundo (~17,1 milhões de km²).",
            "fontes": [],
        }

    fontes = await buscar_na_web(q)
    if fontes and fontes[0].get("trecho_pagina"):
        return {"tipo": "web", "resposta": fontes[0]["trecho_pagina"], "fontes": fontes}

    return {
        "tipo": "web",
        "resposta": "Não encontrei resultados na web no momento.",
        "fontes": [],
    }


@app.get("/falar")
async def falar(texto: str = Query(..., min_length=1)):
    try:
        comunicador = edge_tts.Communicate(texto, "pt-BR-AntonioNeural")
        audio = b""
        async for chunk in comunicador.stream():
            if chunk["type"] == "audio":
                audio += chunk["data"]
        return Response(content=audio, media_type="audio/mpeg")
    except Exception as e:
        return Response(content=f"Erro ao gerar áudio: {e}", status_code=500)
