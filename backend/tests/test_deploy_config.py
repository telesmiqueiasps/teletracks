"""Testes de validação dos arquivos de deploy da Fase 7."""

import re
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _chaves_env_example() -> set[str]:
    """Lê os nomes das variáveis declaradas em backend/.env.example."""
    conteudo = (RAIZ / "backend" / ".env.example").read_text(encoding="utf-8")
    chaves: set[str] = set()
    for linha in conteudo.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chaves.add(linha.split("=", 1)[0].strip())
    return chaves


def test_netlify_toml_valido_e_publica_frontend() -> None:
    """netlify.toml deve ser TOML válido, publicar frontend e definir headers de segurança."""
    caminho = RAIZ / "netlify.toml"
    assert caminho.is_file()

    dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    assert dados["build"]["publish"] == "frontend"

    headers_globais = [h for h in dados.get("headers", []) if h.get("for") == "/*"]
    assert headers_globais, "Esperado bloco [[headers]] para /*"
    valores = headers_globais[0]["values"]
    assert valores.get("X-Content-Type-Options") == "nosniff"
    assert valores.get("X-Frame-Options") == "DENY"


def test_render_yaml_configuracao_obrigatoria_e_sem_segredos() -> None:
    """render.yaml deve seguir a especificação (backend, 1 instância, /health, sync: false para segredos)."""
    caminho = RAIZ / "render.yaml"
    assert caminho.is_file()
    conteudo = caminho.read_text(encoding="utf-8")

    assert "rootDir: backend" in conteudo
    assert "buildCommand: pip install -r requirements.txt" in conteudo
    assert "startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT" in conteudo
    assert "healthCheckPath: /health" in conteudo
    assert "numInstances: 1" in conteudo
    assert "plan: free" not in conteudo

    chaves_render = set(re.findall(r"^\s*-\s*key:\s*([A-Z0-9_]+)\s*$", conteudo, re.MULTILINE))
    faltando = _chaves_env_example() - chaves_render
    assert not faltando, f"Variáveis do .env.example ausentes no render.yaml: {faltando}"

    chaves_sensiveis = [
        "DATABASE_URL",
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "INGEST_TOKEN",
        "CORS_ORIGINS",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ]
    for chave in chaves_sensiveis:
        padrao = rf"-\s*key:\s*{chave}\s*\n\s*sync:\s*false\b"
        assert re.search(padrao, conteudo), f"{chave} deve usar sync: false no render.yaml"


def test_readme_existe_e_documenta_deploy_e_celular() -> None:
    """README.md deve existir na raiz e cobrir execução local, deploy e Traccar Client."""
    caminho = RAIZ / "README.md"
    assert caminho.is_file()
    conteudo = caminho.read_text(encoding="utf-8")

    for trecho in ("render.yaml", "netlify.toml", "Traccar Client", "RAIO_PADRAO_M", "LGPD"):
        assert trecho in conteudo
