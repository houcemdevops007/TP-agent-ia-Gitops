"""Réglages de l'agent : le .env (ou le Deployment) donne le départ, la page web change le reste sans redémarrer."""
import json
import os

BASE = os.environ.get("BASE_SQLITE", "/data/agent.db")
MOT_DE_PASSE = os.environ.get("AGENT_MOT_DE_PASSE", "")          # page web : utilisateur « equipe »
URL_PUBLIQUE = os.environ.get("URL_PUBLIQUE", "http://localhost:8090").rstrip("/")
SMTP_HOTE, SMTP_PORT = os.environ.get("SMTP_HOTE", ""), int(os.environ.get("SMTP_PORT", "1025"))
MAIL_A = os.environ.get("MAIL_A", "astreinte@lab.local")
VEILLE_S = int(os.environ.get("VEILLE_S", "20"))
LLM_TIMEOUT_S = int(os.environ.get("LLM_TIMEOUT_S", "300"))
ENQUETE_MAX_S = int(os.environ.get("ENQUETE_MAX_S", "600"))
MCP_URL = os.environ.get("MCP_URL", "http://mcp:8080/mcp")
RAG_DSN = os.environ.get("RAG_DSN", "")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://172.16.3.60:11434").rstrip("/")      # sert aussi aux embeddings du niveau 3
MODELE_EMBEDDING = os.environ.get("MODELE_EMBEDDING", "nomic-embed-text")
LLM_CLE = os.environ.get("LLM_CLE", "")                          # jamais affichée, jamais renvoyée par l'API

NIVEAUX = {1: "sans MCP", 2: "+ MCP", 3: "+ RAG"}
DEFAUTS = {
    "niveau": int(os.environ.get("NIVEAU", "1")),
    "llm_api": os.environ.get("LLM_API", "ollama"),              # ollama, ou openai (OpenAI, vLLM, OpenRouter…)
    "llm_url": os.environ.get("LLM_URL", "").rstrip("/") or OLLAMA_URL,
    "modele": os.environ.get("LLM_MODELE", "qwen2.5:7b"),
    "temperature": 0.1, "consignes": "", "tours": 8, "extraits": 3,
}


def reglages() -> dict:
    from . import store
    return {**DEFAUTS, **json.loads(store.lire_valeur("reglages") or "{}")}


def enregistrer(nouveaux: dict) -> dict:
    from . import store
    r = {**reglages(), **{k: v for k, v in nouveaux.items() if k in DEFAUTS}}
    store.ecrire_valeur("reglages", json.dumps(r, ensure_ascii=False))
    return r
