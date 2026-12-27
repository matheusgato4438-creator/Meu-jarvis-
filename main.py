import asyncio
import re
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
import httpx
import edge_tts
from google import genai
from google.genai import types

app = FastAPI(title="Stark API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; StarkBot/1.0)"}
client_ia = genai.Client()

INSTRUCAO_JARVIS = (
    "Você é o J.A.R.V.I.S., um assistente de IA inteligente, objetivo e refinado. "
    "Responda diretamente à pergunta em português do Brasil de forma clara, útil e concisa, "
    "sem começar com saudações repetitivas (como 'Às ordens' ou 'Pois não') e sem usar "
    "formatação excessiva que atrapalhe a leitura em voz alta."
)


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


async def responder_com_ia(pergunta: str) -> str:
    modelos = ["gemini-3.8-flash", "gemini-2.5-flash"]

    for modelo in modelos:
        for _ in range(2):
            try:
                resposta = await client_ia.aio.models.generate_content(
                    model=modelo,
                    contents=pergunta,
                    config=types.GenerateContentConfig(
                        system_instruction=INSTRUCAO_JARVIS,
                        temperature=0.6,
                        max_output_tokens=1500,
                    ),
                )
                texto = (resposta.text or "").strip()
                if texto:
                    return texto
            except Exception as e:
                msg = str(e)
                if "503" in msg or "UNAVAILABLE" in msg:
                    await asyncio.sleep(1.5)
                    continue
                break

    return "Os servidores do modelo estão com excesso de procura neste momento, Senhor Stark. Tente novamente em alguns segundos."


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
        if "erro" not in dados:
            return {
                "tipo": "clima",
                "resposta": f"Em {dados['local']}, estão {dados['temperatura_c']}°C, Senhor Stark.",
                "dados": dados,
            }

    try:
        texto_ia = await responder_com_ia(q)
        return {"tipo": "ia", "resposta": texto_ia}
    except Exception as e:
        return {"tipo": "erro", "resposta": f"Falha na IA: {str(e)}"}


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
