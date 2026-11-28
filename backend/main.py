from __future__ import annotations

import asyncio
import base64
import io
import os
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles

load_dotenv()

app = FastAPI(title="Allora Assistant API", version="0.1.0", description="Provider-backed API for the Allora assistant preview.")
origins = [item.strip() for item in os.getenv("ALLORA_ALLOWED_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",") if item.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "12")) * 1024 * 1024
TEXT_LIMIT = 45_000
SYSTEM_PROMPT = "You are Allora, a helpful AI assistant. Be clear, honest, and useful. Do not claim to have browsed or inspected files unless relevant source material is included. For financial or other high-impact topics, explain uncertainty and avoid pretending to make decisions for the user."


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=30_000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
    provider: Literal["default", "ollama", "openai", "anthropic", "gemini"] = "default"
    web_search: bool = False


class ImageRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2_000)
    size: Literal["1024x1024", "1536x1024", "1024x1536"] = "1024x1024"


def default_provider_name() -> str:
    selected = os.getenv("ALLORA_PROVIDER", "").strip().lower()
    if selected:
        return selected
    for provider, key in (("gemini", "GEMINI_API_KEY"), ("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY")):
        if os.getenv(key):
            return provider
    return "ollama"


def provider_name(requested: str) -> str:
    selected = default_provider_name() if requested == "default" else requested
    if selected == "ollama":
        return selected
    if selected == "openai" and os.getenv("OPENAI_API_KEY"):
        return selected
    if selected == "anthropic" and os.getenv("ANTHROPIC_API_KEY"):
        return selected
    if selected == "gemini" and os.getenv("GEMINI_API_KEY"):
        return selected
    if selected == "openai":
        raise HTTPException(status_code=503, detail="OpenAI is selected but OPENAI_API_KEY is not configured in backend/.env.")
    if selected == "anthropic":
        raise HTTPException(status_code=503, detail="Claude is selected but ANTHROPIC_API_KEY is not configured in backend/.env.")
    if selected == "gemini":
        raise HTTPException(status_code=503, detail="Gemini is selected but GEMINI_API_KEY is not configured in the backend environment.")
    raise HTTPException(status_code=400, detail="Unsupported provider.")


async def search_web(query: str) -> list[dict[str, str]]:
    try:
        from ddgs import DDGS
        return await asyncio.to_thread(lambda: [
            {"title": str(row.get("title", "")), "url": str(row.get("href", "")), "snippet": str(row.get("body", ""))}
            for row in DDGS().text(query, max_results=5)
        ])
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Web search is unavailable: {type(exc).__name__}. You can still chat without search.") from exc


async def call_ollama(messages: list[dict[str, str]]) -> str:
    url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
    payload = {"model": os.getenv("OLLAMA_MODEL", "llama3.2"), "stream": False, "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages]}
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            return response.json()["message"]["content"]
    except httpx.ConnectError as exc:
        raise HTTPException(status_code=503, detail="Could not reach Ollama. Install and start Ollama, then download the model listed in backend/.env.example.") from exc
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama request failed: {type(exc).__name__}.") from exc


async def call_openai(messages: list[dict[str, str]]) -> str:
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    payload = {"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages]}
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(base + "/chat/completions", headers={"Authorization": f"Bearer {os.getenv('OPENAI_API_KEY')}", "Content-Type": "application/json"}, json=payload)
            if response.is_error:
                raise HTTPException(status_code=502, detail=f"OpenAI-compatible provider returned HTTP {response.status_code}.")
            return response.json()["choices"][0]["message"]["content"]
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"OpenAI-compatible request failed: {type(exc).__name__}.") from exc


async def call_anthropic(messages: list[dict[str, str]]) -> str:
    payload = {"model": os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"), "max_tokens": 2048, "system": SYSTEM_PROMPT, "messages": messages}
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post("https://api.anthropic.com/v1/messages", headers={"x-api-key": os.getenv("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01", "content-type": "application/json"}, json=payload)
            if response.is_error:
                raise HTTPException(status_code=502, detail=f"Anthropic returned HTTP {response.status_code}.")
            parts = response.json().get("content", [])
            return "\n".join(part.get("text", "") for part in parts if part.get("type") == "text")
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Anthropic request failed: {type(exc).__name__}.") from exc


async def call_gemini(messages: list[dict[str, str]]) -> str:
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    contents = [
        {"role": "model" if item["role"] == "assistant" else "user", "parts": [{"text": item["content"]}]}
        for item in messages
    ]
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": 2048},
    }
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = None
            for attempt in range(3):
                response = await client.post(url, headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY", ""), "Content-Type": "application/json"}, json=payload)
                if response.status_code not in {500, 502, 503, 504} or attempt == 2:
                    break
                await asyncio.sleep(0.75 * (attempt + 1))
            if response.is_error:
                status = response.status_code
                if status == 429:
                    message = "Gemini's usage limit was reached. Please wait a bit or choose another provider."
                elif status in {500, 502, 503, 504}:
                    message = "Google Gemini is temporarily unavailable. Please try again shortly or choose another provider."
                elif status in {401, 403}:
                    message = "Check that the Gemini API key is valid and has access to this model."
                elif status == 404:
                    message = "The configured Gemini model was not found. Check GEMINI_MODEL in the backend settings."
                else:
                    message = "Check the Gemini model settings and API key permissions."
                raise HTTPException(status_code=502, detail=f"Gemini returned HTTP {status}. {message}")
            result = response.json()
            parts = result.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            answer = "\n".join(part.get("text", "") for part in parts if part.get("text"))
            if not answer:
                raise HTTPException(status_code=502, detail="Gemini returned no text. Try rephrasing your message.")
            return answer
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
        raise HTTPException(status_code=502, detail=f"Gemini request failed: {type(exc).__name__}.") from exc


@app.get("/api/health")
async def health():
    selected = default_provider_name()
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/") + "/api/tags"
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            ollama_available = (await client.get(ollama_url)).is_success
    except httpx.HTTPError:
        ollama_available = False
    providers = {
        "ollama": ollama_available,
        "openai": bool(os.getenv("OPENAI_API_KEY")),
        "anthropic": bool(os.getenv("ANTHROPIC_API_KEY")),
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
    }
    return {
        "status": "ok",
        "default_provider": selected,
        "providers": providers,
        "any_provider": any(providers.values()),
        "web_search": True,
        "image_generation": bool(os.getenv("OPENAI_API_KEY")),
    }


@app.post("/api/chat")
async def chat(body: ChatRequest):
    selected = provider_name(body.provider)
    turns = [{"role": item.role, "content": item.content} for item in body.messages]
    sources: list[dict[str, str]] = []
    if body.web_search:
        query = next((item.content for item in reversed(body.messages) if item.role == "user"), "")
        sources = await search_web(query)
        if sources:
            references = "\n\nLive web search results (cite the provided title and URL when useful):\n" + "\n".join(f"- {s['title']} â€” {s['snippet']} ({s['url']})" for s in sources)
            turns[-1]["content"] += references
    response = await {"ollama": call_ollama, "openai": call_openai, "anthropic": call_anthropic, "gemini": call_gemini}[selected](turns)
    return {"answer": response, "provider": selected, "sources": sources}


def extract_document(filename: str, content_type: str, data: bytes) -> str:
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix in {"txt", "md", "csv", "json", "py", "js", "ts", "tsx", "html", "css", "xml", "yaml", "yml", "log"}:
        return data.decode("utf-8", errors="replace")[:TEXT_LIMIT]
    if suffix == "pdf" or content_type == "application/pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            return "\n".join(page.extract_text() or "" for page in reader.pages)[:TEXT_LIMIT]
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Could not read this PDF. It may be scanned or password protected.") from exc
    if suffix == "docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(data))
            return "\n".join(p.text for p in doc.paragraphs)[:TEXT_LIMIT]
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Could not read this DOCX file.") from exc
    raise HTTPException(status_code=415, detail="Supported files: TXT, Markdown, CSV, JSON, common source code, PDF, and DOCX.")


@app.post("/api/files/extract")
async def extract_file(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File is larger than the configured {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
    if not data:
        raise HTTPException(status_code=400, detail="The selected file is empty.")
    text = extract_document(file.filename or "upload", file.content_type or "", data)
    return {"filename": file.filename, "characters": len(text), "text": text}


@app.post("/api/images/generate")
async def generate_image(body: ImageRequest):
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="Image generation is not configured. Add an eligible image provider key to backend/.env.")
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post("https://api.openai.com/v1/images/generations", headers={"Authorization": f"Bearer {key}"}, json={"model": os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2"), "prompt": body.prompt, "size": body.size, "n": 1})
            if response.is_error:
                raise HTTPException(status_code=502, detail=f"Image provider returned HTTP {response.status_code}.")
            result = response.json()["data"][0]
            if result.get("b64_json"):
                return {"image_data_url": "data:image/png;base64," + result["b64_json"], "revised_prompt": result.get("revised_prompt", "")}
            return {"image_url": result.get("url"), "revised_prompt": result.get("revised_prompt", "")}
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Image generation failed: {type(exc).__name__}.") from exc


# Serve the web client from the same host in deployments. Keep the static root
# separate from backend/ so secrets and Python sources can never be downloaded.
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True), name="frontend")


