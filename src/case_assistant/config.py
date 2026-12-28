"""Settings. Everything that differs between environments comes from environment variables (see .env.example)."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.getenv("CASE_DATA_DIR", str(ROOT / "data")))
DATABASE = Path(os.getenv("CASE_DATABASE", str(ROOT / "local" / "cases.db")))
EMBEDDING_DIR = Path(os.getenv("EMBEDDING_DIR", str(ROOT / "local" / "embedding")))
KNOWLEDGE = ROOT / "knowledge"
# PostgreSQL with pgvector. Empty: the vectors are compared in memory, with the same result
KNOWLEDGE_DATABASE_URL = os.getenv("KNOWLEDGE_DATABASE_URL", "")
AS_OF = date(2024, 12, 31)      # the date of the simulated extract

# openai, claude, local or offline. The default is OpenAI, or the free offline template if there is no OpenAI key.
PROVIDER = os.getenv("LLM_PROVIDER") or ("openai" if os.getenv("OPENAI_API_KEY") else "offline")
MODELS = {"openai": os.getenv("OPENAI_MODEL", "gpt-6.1-terra"),
          "claude": os.getenv("CLAUDE_MODEL", "claude-opus-5-6"),
          "local": os.getenv("LOCAL_MODEL", ""),
          "offline": "offline-template"}
# Asked when the first provider fails. Empty: no other provider ever receives the evidence
FALLBACK = os.getenv("LLM_FALLBACK", "")
# A model on your own server with the Chat Completions interface, such as Ollama or vLLM
LOCAL_URL = os.getenv("LOCAL_URL", "http://localhost:11434/v1")
# US dollars per million tokens (input, output), from the providers' price lists on 27 December 2026
PRICES = {"gpt-6.1-terra": (1.00, 5.00), "gpt-6-luna": (0.10, 0.50), "gpt-6.2-sol": (2.00, 10.00),
          "claude-opus-5-6": (4.00, 20.00), "claude-sonnet-5-6": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50),
          "offline-template": (0.0, 0.0), MODELS["local"]: (0.0, 0.0)}
DAILY_LIMIT_USD = float(os.getenv("DAILY_LIMIT_USD", "1.00"))
MAX_OUTPUT_TOKENS = 8000
MAX_AGENT_TURNS = 5              # how often the model may be called for one question; the last turn has no tools
# Signs the tokens of the API, at least 32 characters. Empty: a random one, so everybody signs in again after a restart
JWT_SECRET = os.getenv("JWT_SECRET", "")
