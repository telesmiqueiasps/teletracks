"""Testes das rotas de autenticação (/auth/login, /auth/refresh, /auth/me) e tela de login."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import obter_config
from app.main import app
from app.routers.auth import UsuarioResposta

RAIZ = Path(__file__).resolve().parents[2]


def test_login_sucesso_com_supabase_e_usuario_cadastrado(monkeypatch) -> None:
    """POST /auth/login retorna tokens e dados do usuário quando válido."""
    monkeypatch.setenv("AUTH_DESABILITADA", "false")
    monkeypatch.setenv("SUPABASE_URL", "https://teste.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "chave-anon-teste")
    obter_config.cache_clear()

    resposta_supabase = {
        "access_token": "jwt-acesso-123",
        "refresh_token": "refresh-456",
        "expires_in": 3600,
        "user": {"id": "11111111-1111-1111-1111-111111111111"},
    }
    usuario_painel = UsuarioResposta(
        id="11111111-1111-1111-1111-111111111111",
        nome="Maria Operadora",
        papel="admin",
        auth_desabilitada=False,
    )

    with (
        patch(
            "app.routers.auth._chamar_supabase_token",
            new=AsyncMock(return_value=resposta_supabase),
        ),
        patch(
            "app.routers.auth._buscar_usuario_painel",
            new=AsyncMock(return_value=usuario_painel),
        ),
    ):
        client = TestClient(app)
        resp = client.post(
            "/auth/login",
            json={"email": "maria@empresa.com", "senha": "senha-correta"},
        )

    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["access_token"] == "jwt-acesso-123"
    assert corpo["refresh_token"] == "refresh-456"
    assert corpo["usuario"]["nome"] == "Maria Operadora"
    assert corpo["usuario"]["papel"] == "admin"


def test_login_credenciais_invalidas_retorna_401(monkeypatch) -> None:
    """POST /auth/login retorna 401 quando o Supabase rejeita e-mail/senha."""
    monkeypatch.setenv("AUTH_DESABILITADA", "false")
    monkeypatch.setenv("SUPABASE_URL", "https://teste.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "chave-anon-teste")
    obter_config.cache_clear()

    class _RespFake:
        status_code = 400

        def json(self) -> dict:
            return {"error": "invalid_grant"}

    class _ClientFake:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            return _RespFake()

    with patch("app.routers.auth.httpx.AsyncClient", return_value=_ClientFake()):
        client = TestClient(app)
        resp = client.post(
            "/auth/login",
            json={"email": "maria@empresa.com", "senha": "errada"},
        )

    assert resp.status_code == 401
    assert "inválidos" in resp.json()["detail"].lower()


def test_refresh_renova_sessao(monkeypatch) -> None:
    """POST /auth/refresh devolve novo access_token."""
    monkeypatch.setenv("AUTH_DESABILITADA", "false")
    monkeypatch.setenv("SUPABASE_URL", "https://teste.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "chave-anon-teste")
    obter_config.cache_clear()

    resposta_supabase = {
        "access_token": "jwt-novo-789",
        "refresh_token": "refresh-novo-000",
        "expires_in": 3600,
        "user": {"id": "11111111-1111-1111-1111-111111111111"},
    }
    usuario_painel = UsuarioResposta(
        id="11111111-1111-1111-1111-111111111111",
        nome="Maria Operadora",
        papel="operador",
        auth_desabilitada=False,
    )

    with (
        patch(
            "app.routers.auth._chamar_supabase_token",
            new=AsyncMock(return_value=resposta_supabase),
        ),
        patch(
            "app.routers.auth._buscar_usuario_painel",
            new=AsyncMock(return_value=usuario_painel),
        ),
    ):
        client = TestClient(app)
        resp = client.post("/auth/refresh", json={"refresh_token": "refresh-antigo"})

    assert resp.status_code == 200
    assert resp.json()["access_token"] == "jwt-novo-789"


def test_auth_me_exige_token_quando_habilitada(monkeypatch) -> None:
    """GET /auth/me retorna 401 sem token quando AUTH_DESABILITADA=false."""
    monkeypatch.setenv("AUTH_DESABILITADA", "false")
    obter_config.cache_clear()

    client = TestClient(app)
    resp = client.get("/auth/me")
    assert resp.status_code == 401


def test_auth_me_modo_dev(monkeypatch) -> None:
    """GET /auth/me retorna usuário dev quando AUTH_DESABILITADA=true."""
    monkeypatch.setenv("AUTH_DESABILITADA", "true")
    obter_config.cache_clear()

    client = TestClient(app)
    resp = client.get("/auth/me")
    assert resp.status_code == 200
    assert resp.json()["auth_desabilitada"] is True


def test_arquivos_tela_login_existem() -> None:
    """Tela de login (HTML, CSS e JS) deve existir e usar /auth/login."""
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    css = (RAIZ / "frontend" / "assets" / "css" / "login.css").read_text(encoding="utf-8")
    js = (RAIZ / "frontend" / "assets" / "js" / "login.js").read_text(encoding="utf-8")

    assert 'id="form-login"' in html
    assert "assets/js/login.js" in html
    assert "--nav" in css
    assert "/auth/login" in js
    assert "textContent" in js
