"""Serviço de registro de alertas no painel e envio opcional ao Telegram."""

from __future__ import annotations

import logging
from datetime import datetime

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import obter_config

logger = logging.getLogger(__name__)

LIMITE_BATERIA_BAIXA = 15

SQL_INSERIR_ALERTA_VISITA = text(
    """
    insert into alertas (tipo, dispositivo_id, visita_id, mensagem, ocorrido_em)
    values (
      :tipo,
      cast(:dispositivo_id as uuid),
      cast(:visita_id as uuid),
      :mensagem,
      cast(:ocorrido_em as timestamptz)
    )
    on conflict (tipo, visita_id) do nothing
    returning id
    """
)

SQL_EXISTE_ALERTA_ATIVO_CONDICAO = text(
    """
    select id
    from alertas
    where tipo = :tipo
      and dispositivo_id = cast(:dispositivo_id as uuid)
      and lido = false
    order by criado_em desc
    limit 1
    """
)

SQL_EXISTE_ALERTA_SEM_SINAL_DESDE = text(
    """
    select id
    from alertas
    where tipo = 'sem_sinal'
      and dispositivo_id = cast(:dispositivo_id as uuid)
      and ocorrido_em >= cast(:desde as timestamptz)
    limit 1
    """
)

SQL_INSERIR_ALERTA_CONDICAO = text(
    """
    insert into alertas (tipo, dispositivo_id, visita_id, mensagem, ocorrido_em)
    values (
      :tipo,
      cast(:dispositivo_id as uuid),
      null,
      :mensagem,
      cast(:ocorrido_em as timestamptz)
    )
    returning id
    """
)


async def enviar_telegram(mensagem: str) -> bool:
    """Envia notificação ao Telegram se configurado; nunca lança exceção."""
    config = obter_config()
    if not config.telegram_bot_token or not config.telegram_chat_id:
        return False

    url = (
        f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
    )
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                url,
                json={
                    "chat_id": config.telegram_chat_id,
                    "text": mensagem,
                },
            )
        if resp.status_code != 200:
            logger.warning(
                "Falha ao enviar mensagem ao Telegram: HTTP %d",
                resp.status_code,
            )
            return False
        return True
    except Exception:
        logger.warning("Erro ao comunicar com o Telegram.", exc_info=True)
        return False


async def despachar_mensagens_telegram(mensagens: list[str]) -> None:
    """Envia uma lista de alertas ao Telegram sem propagar falhas."""
    for msg in mensagens:
        await enviar_telegram(msg)


async def registrar_alerta_visita(
    sessao: AsyncSession,
    tipo: str,
    dispositivo_id: str,
    visita_id: str,
    mensagem: str,
    ocorrido_em: datetime,
) -> bool:
    """Grava alerta de chegada/saída sem duplicar para a mesma visita."""
    res = await sessao.execute(
        SQL_INSERIR_ALERTA_VISITA,
        {
            "tipo": tipo,
            "dispositivo_id": dispositivo_id,
            "visita_id": visita_id,
            "mensagem": mensagem,
            "ocorrido_em": ocorrido_em,
        },
    )
    return res.scalar_one_or_none() is not None


async def registrar_alerta_bateria_baixa(
    sessao: AsyncSession,
    dispositivo_id: str,
    rotulo_aparelho: str,
    bateria_atual: int,
    bateria_anterior: int | None,
    ocorrido_em: datetime,
) -> str | None:
    """Registra alerta de bateria < 15% sem repetir enquanto continuar baixa."""
    if bateria_atual >= LIMITE_BATERIA_BAIXA:
        return None
    # Se já estava abaixo de 15% na leitura anterior, não repete o alerta
    if bateria_anterior is not None and bateria_anterior < LIMITE_BATERIA_BAIXA:
        return None

    res_existente = await sessao.execute(
        SQL_EXISTE_ALERTA_ATIVO_CONDICAO,
        {"tipo": "bateria_baixa", "dispositivo_id": dispositivo_id},
    )
    if res_existente.scalar_one_or_none() is not None:
        return None

    mensagem = f"Bateria baixa ({bateria_atual}%) em {rotulo_aparelho}."
    await sessao.execute(
        SQL_INSERIR_ALERTA_CONDICAO,
        {
            "tipo": "bateria_baixa",
            "dispositivo_id": dispositivo_id,
            "mensagem": mensagem,
            "ocorrido_em": ocorrido_em,
        },
    )
    return mensagem


async def registrar_alerta_sem_sinal(
    sessao: AsyncSession,
    dispositivo_id: str,
    rotulo_aparelho: str,
    ultimo_recebimento: datetime | None,
    ocorrido_em: datetime,
) -> str | None:
    """Registra alerta de sem sinal (>= 15 min) sem repetir enquanto não voltar."""
    if ultimo_recebimento is not None:
        res_dup = await sessao.execute(
            SQL_EXISTE_ALERTA_SEM_SINAL_DESDE,
            {
                "dispositivo_id": dispositivo_id,
                "desde": ultimo_recebimento,
            },
        )
        if res_dup.scalar_one_or_none() is not None:
            return None
    else:
        res_dup = await sessao.execute(
            SQL_EXISTE_ALERTA_ATIVO_CONDICAO,
            {"tipo": "sem_sinal", "dispositivo_id": dispositivo_id},
        )
        if res_dup.scalar_one_or_none() is not None:
            return None

    mensagem = f"Sem sinal há mais de 15 min: {rotulo_aparelho}."
    await sessao.execute(
        SQL_INSERIR_ALERTA_CONDICAO,
        {
            "tipo": "sem_sinal",
            "dispositivo_id": dispositivo_id,
            "mensagem": mensagem,
            "ocorrido_em": ocorrido_em,
        },
    )
    return mensagem


async def registrar_alerta_desvio_rota(
    sessao: AsyncSession,
    dispositivo_id: str,
    rotulo_aparelho: str,
    cliente_nome: str,
    distancia_m: float,
    ocorrido_em: datetime,
) -> str:
    """Registra alerta de desvio de rota no painel e retorna a mensagem para o Telegram."""
    dist_arred = int(round(distancia_m))
    mensagem = (
        f"Desvio de rota: {rotulo_aparelho} saiu da rota para "
        f"{cliente_nome} ({dist_arred} m fora do trajeto)."
    )
    await sessao.execute(
        SQL_INSERIR_ALERTA_CONDICAO,
        {
            "tipo": "desvio_rota",
            "dispositivo_id": dispositivo_id,
            "mensagem": mensagem,
            "ocorrido_em": ocorrido_em,
        },
    )
    return mensagem
