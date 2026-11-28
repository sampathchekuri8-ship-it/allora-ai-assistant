# Allora AI Workspace

Allora is a mobile-first assistant prototype with a small Python API. The interface includes email onboarding, six selectable workspaces, chat, provider selection, web search, document upload, and image generation controls. The API can also serve the web client from the same host for deployment.

## Run on Windows

1. Start `backend/start-backend.ps1` in PowerShell. The first run creates a virtual environment, copies `.env.example` to `.env`, and installs the API packages. It then starts the API at `http://127.0.0.1:8000`.
2. In a second PowerShell window, start `start-frontend.ps1`. Open `http://127.0.0.1:5500` in a browser.
3. To use a local model, install Ollama, download a model, and keep `ALLORA_PROVIDER=ollama` in `backend/.env`. Set `OLLAMA_MODEL` there to the model you downloaded.
4. Optional cloud providers: put your own provider key in `backend/.env`, set `ALLORA_PROVIDER` to `openai` or `anthropic`, and restart the API. Keys stay on the backend and are never put in browser code.

## API routes

- `GET /api/health` — backend and provider readiness.
- `POST /api/chat` — chat with Ollama, an OpenAI-compatible endpoint, or Claude; can include search results from `ddgs` when `web_search` is enabled.
- `POST /api/files/extract` — extracts text from plain text, Markdown, CSV, JSON, common code files, PDF, and DOCX. The selected content is added to the draft for the user to review before sending to a model.
- `POST /api/images/generate` — optional OpenAI image generation adapter.

API documentation is available at `http://127.0.0.1:8000/docs` while the backend is running.

## Hosting configuration

`render.yaml` describes a single Render web service that serves both the front end and API from one HTTPS origin. Connect the repository to Render to create the service. Before the hosted chat can answer, configure an available provider in the Render environment settings; Ollama on your own computer is not reachable by a cloud service. Hosted model and image calls may have provider costs. Add email authentication and a database before giving the public URL to other users.

Vercel can also detect the root `main.py` FastAPI entry point and root `requirements.txt`. The static client is mounted from `frontend/` and shares the same origin as the API.

## Enable hosted Gemini

The hosted app cannot connect to Ollama running on a user's laptop. To enable hosted chat without putting a key in the public source:

1. Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/app/apikey).
2. In Vercel, open the Allora project, then **Settings → Environment Variables**. Add `GEMINI_API_KEY` with the key value for Production (and Preview if needed).
3. Redeploy the project. When the key is present, Allora can use Gemini as the default hosted provider. The model is configurable with `GEMINI_MODEL` (default `gemini-3.8-flash`).

Google's Gemini free tier has rate limits and is not unlimited. Google states that free-tier content may be used to improve its products, so do not send passwords, bank details, or other sensitive information. See the [Gemini API pricing page](https://ai.google.dev/gemini-api/docs/pricing) for current limits and terms.

## Current limits

This is a local educational prototype, not a production service or native iOS/Android store application. Email onboarding is a device-local preview and does not create or verify accounts. Conversations are saved in local browser storage and are not synced across devices. There is no multi-user account database, streaming output, voice, code execution sandbox, generated document export, or deployed hosting yet.

The browser search adapter depends on a community search package and may be rate-limited or unavailable. Do not treat search snippets as comprehensive. File extraction supports the formats above; it does not OCR scans or accept arbitrary binary formats. Image generation needs a configured, eligible provider and may incur usage charges.

“Unlimited and free” cannot be promised for a hosted model, search service, image generation, or file processing. Ollama avoids per-request API fees by running a model on your own device, but uses local compute and storage and may be slower or less capable than hosted services. Before public deployment, add account authentication, per-user storage, usage budgets, abuse controls, privacy and deletion workflows, HTTPS, server-side limits, monitoring, and deployment secrets management.

No provider credentials are included. Do not commit a populated `.env` file or use this prototype for sensitive personal, banking, medical, or legal data.
