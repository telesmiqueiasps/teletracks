"""Testes da Fase 5: motoristas, dispositivos, entregas, alertas e Telegram."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.core.config import Configuracoes
from app.main import criar_app
from app.services.notificacoes import (
    enviar_telegram,
    registrar_alerta_bateria_baixa,
)
from app.services.verificador import verificar_dispositivos_sem_sinal


def _cfg_dev() -> Configuracoes:
    return Configuracoes(
        _env_file=None,
        auth_desabilitada=True,
        timezone="America/Fortaleza",
    )


def _factory_com_respostas(respostas: list[object]) -> tuple[MagicMock, AsyncMock]:
    sessao = AsyncMock()
    it = iter(respostas)

    async def execute_side_effect(*_args, **_kwargs):
        item = next(it)
        res = MagicMock()
        mapeamento = MagicMock()
        if isinstance(item, list):
            mapeamento.all.return_value = item
        elif isinstance(item, dict):
            mapeamento.one.return_value = item
            mapeamento.first.return_value = item
        else:
            mapeamento.first.return_value = item
            res.scalar_one_or_none.return_value = item
        res.mappings.return_value = mapeamento
        return res

    sessao.execute.side_effect = execute_side_effect
    ctx = AsyncMock()
    ctx.__aenter__.return_value = sessao
    ctx.__aexit__.return_value = False
    return MagicMock(return_value=ctx), sessao


def test_crud_motoristas_e_dispositivos() -> None:
    """Cria e lista motoristas e dispositivos vinculados."""
    mot_id = str(uuid4())
    mot = {"id": mot_id, "nome": "João Silva", "telefone": "83999990000", "ativo": True}
    factory_mot, sessao_mot = _factory_com_respostas([mot])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.motoristas.obter_session_factory", return_value=factory_mot),
    ):
        with TestClient(app) as client:
            resp = client.post(
                "/motoristas",
                json={"nome": "João Silva", "telefone": "83999990000"},
            )
    assert resp.status_code == 201
    assert resp.json()["nome"] == "João Silva"
    sessao_mot.commit.assert_awaited_once()

    disp = {
        "id": str(uuid4()),
        "identificador": "cel-joao",
        "motorista_id": mot_id,
        "ultimo_fix": None,
        "ultimo_recebimento": None,
        "bateria": None,
    }
    factory_disp, sessao_disp = _factory_com_respostas([disp])
    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch(
            "app.routers.dispositivos.obter_session_factory",
            return_value=factory_disp,
        ),
    ):
        with TestClient(app) as client:
            resp_d = client.post(
                "/dispositivos",
                json={"identificador": "cel-joao", "motorista_id": mot_id},
            )
    assert resp_d.status_code == 201
    assert resp_d.json()["identificador"] == "cel-joao"
    sessao_disp.commit.assert_awaited_once()


def test_entregas_e_alertas_rotas() -> None:
    """Lista entregas com linha do tempo e marca alerta como lido."""
    entrega = {
        "id": str(uuid4()),
        "cliente_id": str(uuid4()),
        "cliente_nome": "Mercado Central",
        "cliente_endereco": "Rua 1",
        "motorista_id": str(uuid4()),
        "motorista_nome": "João Silva",
        "data": date(2026, 12, 21),
        "nota": "NF 123",
        "ordem": 1,
        "status": "concluida",
        "chegada": datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        "saida": datetime(2026, 12, 21, 12, 5, tzinfo=timezone.utc),
        "duracao_seg": 300,
    }
    factory_ent, _ = _factory_com_respostas([[entrega]])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.entregas.obter_config", return_value=_cfg_dev()),
        patch("app.routers.entregas.obter_session_factory", return_value=factory_ent),
    ):
        with TestClient(app) as client:
            resp = client.get("/entregas?data=2026-12-21")
    assert resp.status_code == 200
    assert resp.json()["entregas"][0]["duracao_seg"] == 300

    alerta_atualizado = {
        "id": 7,
        "tipo": "chegada",
        "mensagem": "Chegada em Mercado Central: João Silva.",
        "ocorrido_em": datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        "criado_em": datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        "lido": True,
    }
    factory_al, sessao_al = _factory_com_respostas([alerta_atualizado])
    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.alertas.obter_session_factory", return_value=factory_al),
    ):
        with TestClient(app) as client:
            resp_a = client.patch("/alertas/7", json={"lido": True})
    assert resp_a.status_code == 200
    assert resp_a.json()["lido"] is True
    sessao_al.commit.assert_awaited_once()


def test_bateria_baixa_nao_repete_enquanto_continuar_baixa() -> None:
    """Bateria < 15% gera alerta uma vez e não repete na leitura seguinte ainda baixa."""
    agora = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    sessao = AsyncMock()
    res_vazio = MagicMock()
    res_vazio.scalar_one_or_none.return_value = None
    sessao.execute.side_effect = [res_vazio, MagicMock()]

    # Caiu de 20% para 12% -> gera alerta
    msg1 = asyncio.run(
        registrar_alerta_bateria_baixa(
            sessao=sessao,
            dispositivo_id=str(uuid4()),
            rotulo_aparelho="João",
            bateria_atual=12,
            bateria_anterior=20,
            ocorrido_em=agora,
        )
    )
    assert msg1 is not None and "12%" in msg1

    # Continua baixa (10%, anterior era 12%) -> não repete
    msg2 = asyncio.run(
        registrar_alerta_bateria_baixa(
            sessao=sessao,
            dispositivo_id=str(uuid4()),
            rotulo_aparelho="João",
            bateria_atual=10,
            bateria_anterior=12,
            ocorrido_em=agora,
        )
    )
    assert msg2 is None


def test_telegram_falha_nao_derruba_aplicacao() -> None:
    """Erro de rede no Telegram retorna False sem lançar exceção."""
    cfg_sem = Configuracoes(_env_file=None, telegram_bot_token="", telegram_chat_id="")
    with patch("app.services.notificacoes.obter_config", return_value=cfg_sem):
        assert asyncio.run(enviar_telegram("teste")) is False

    cfg_com = Configuracoes(
        _env_file=None, telegram_bot_token="bot123", telegram_chat_id="999"
    )
    with (
        patch("app.services.notificacoes.obter_config", return_value=cfg_com),
        patch(
            "httpx.AsyncClient.post",
            new=AsyncMock(side_effect=httpx.ConnectError("sem internet")),
        ),
    ):
        assert asyncio.run(enviar_telegram("teste")) is False


def test_verificar_dispositivos_sem_sinal_gera_alerta() -> None:
    """Verificador detecta dispositivo sem sinal >= 15 min com entrega pendente."""
    agora = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    sessao = AsyncMock()

    res_disps = MagicMock()
    map_disps = MagicMock()
    map_disps.all.return_value = [
        {
            "dispositivo_id": str(uuid4()),
            "rotulo": "Carlos",
            "ultimo_recebimento": datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc),
        }
    ]
    res_disps.mappings.return_value = map_disps

    res_sem_dup = MagicMock()
    res_sem_dup.scalar_one_or_none.return_value = None

    sessao.execute.side_effect = [res_disps, res_sem_dup, MagicMock()]

    with patch(
        "app.services.verificador.despachar_mensagens_telegram",
        new=AsyncMock(),
    ):
        qtd = asyncio.run(
            verificar_dispositivos_sem_sinal(sessao=sessao, agora=agora)
        )

    assert qtd == 1
    sessao.commit.assert_awaited_once()


def test_telas_fase5_existem_e_escapam_html() -> None:
    """Confere presença de motoristas.html, entregas.html e escape de HTML."""
    raiz = Path(__file__).resolve().parents[2]
    for nome in ("motoristas", "entregas"):
        assert (raiz / "frontend" / f"{nome}.html").is_file()
        js = (raiz / "frontend" / "assets" / "js" / f"{nome}.js").read_text(
            encoding="utf-8"
        )
        assert "escaparHtml" in js
