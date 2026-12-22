"""Tarefa periódica (a cada 1 minuto) para confirmar visitas paradas e alertar sem sinal."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import obter_config
from app.core.db import obter_session_factory
from app.services.deteccao import (
    SQL_ATUALIZAR_STATUS_ENTREGA,
    _buscar_entrega_para_visita,
)
from app.services.geofence import EstadoVisita, avaliar_confirmacao_por_tempo
from app.services.notificacoes import (
    despachar_mensagens_telegram,
    registrar_alerta_sem_sinal,
    registrar_alerta_visita,
)

logger = logging.getLogger(__name__)

INTERVALO_VERIFICADOR_SEG = 60
MINUTOS_SEM_SINAL = 15

SQL_CANDIDATAS_DENTRO_DO_RAIO = text(
    """
    select
      v.id::text as visita_id,
      v.dispositivo_id::text as dispositivo_id,
      v.motorista_id::text as motorista_id,
      coalesce(m.nome, d.identificador) as rotulo,
      v.cliente_id::text as cliente_id,
      c.nome as cliente_nome,
      v.entrega_id::text as entrega_id,
      v.chegada
    from visitas v
    join dispositivos d on d.id = v.dispositivo_id
    join clientes c on c.id = v.cliente_id
    left join motoristas m on m.id = v.motorista_id
    where v.estado = 'candidata'
      and v.saida is null
      and c.ativo = true
      and d.ultima_posicao is not null
      and ST_DWithin(d.ultima_posicao, c.local, c.raio_m)
    """
)

SQL_CONFIRMAR_VISITA = text(
    """
    update visitas
    set
      estado = 'confirmada',
      entrega_id = coalesce(cast(:entrega_id as uuid), entrega_id)
    where id = cast(:visita_id as uuid)
      and estado = 'candidata'
    """
)

SQL_DISPOSITIVOS_SEM_SINAL_COM_ENTREGA = text(
    """
    select distinct
      d.id::text as dispositivo_id,
      coalesce(m.nome, d.identificador) as rotulo,
      d.ultimo_recebimento
    from dispositivos d
    join motoristas m on m.id = d.motorista_id
    join entregas e on e.motorista_id = m.id
    where e.data = :data_local
      and e.status = 'pendente'
      and (
        d.ultimo_recebimento is null
        or d.ultimo_recebimento <= cast(:limite_sem_sinal as timestamptz)
      )
    """
)

SQL_APAGAR_POSICOES_ANTIGAS = text(
    """
    delete from posicoes
    where fix_time < cast(:limite_retencao as timestamptz)
    """
)


async def verificar_candidatas_pendentes(
    sessao: AsyncSession,
    min_permanencia_seg: int,
    timezone_nome: str = "America/Fortaleza",
    agora: datetime | None = None,
) -> int:
    """Confirma candidatas paradas no raio e gera alerta de chegada."""
    agora_utc = agora or datetime.now(timezone.utc)
    res = await sessao.execute(SQL_CANDIDATAS_DENTRO_DO_RAIO)
    linhas = res.mappings().all()

    confirmadas = 0
    mensagens_telegram: list[str] = []

    for row in linhas:
        estado_atual = EstadoVisita(
            cliente_id=str(row["cliente_id"]),
            estado="candidata",
            chegada=row["chegada"],
        )
        resultado = avaliar_confirmacao_por_tempo(
            estado_atual=estado_atual,
            agora=agora_utc,
            min_permanencia_seg=min_permanencia_seg,
        )
        if resultado.estado is None or resultado.estado.estado != "confirmada":
            continue

        entrega_id = str(row["entrega_id"]) if row["entrega_id"] else None
        if entrega_id is None:
            entrega_id = await _buscar_entrega_para_visita(
                sessao=sessao,
                motorista_id=(
                    str(row["motorista_id"]) if row["motorista_id"] else None
                ),
                cliente_id=str(row["cliente_id"]),
                chegada=row["chegada"],
                timezone_nome=timezone_nome,
            )

        await sessao.execute(
            SQL_CONFIRMAR_VISITA,
            {"visita_id": str(row["visita_id"]), "entrega_id": entrega_id},
        )
        if entrega_id is not None:
            await sessao.execute(
                SQL_ATUALIZAR_STATUS_ENTREGA,
                {"entrega_id": entrega_id, "status": "no_local"},
            )

        rotulo = str(row.get("rotulo") or row["dispositivo_id"])
        cliente_nome = str(row.get("cliente_nome") or row["cliente_id"])
        msg = f"Chegada em {cliente_nome}: {rotulo}."
        criado = await registrar_alerta_visita(
            sessao=sessao,
            tipo="chegada",
            dispositivo_id=str(row["dispositivo_id"]),
            visita_id=str(row["visita_id"]),
            mensagem=msg,
            ocorrido_em=row["chegada"],
        )
        if criado:
            mensagens_telegram.append(msg)

        confirmadas += 1
        logger.info(
            "Visita confirmada pelo verificador periódico | visita=%s cliente=%s",
            row["visita_id"],
            row["cliente_id"],
        )

    if confirmadas > 0:
        await sessao.commit()
        if mensagens_telegram:
            await despachar_mensagens_telegram(mensagens_telegram)
    return confirmadas


async def verificar_dispositivos_sem_sinal(
    sessao: AsyncSession,
    timezone_nome: str = "America/Fortaleza",
    agora: datetime | None = None,
) -> int:
    """Gera alerta 'sem_sinal' para aparelhos com entrega pendente hoje sem sinal >= 15 min."""
    agora_utc = agora or datetime.now(timezone.utc)
    data_local = agora_utc.astimezone(ZoneInfo(timezone_nome)).date()
    limite = agora_utc - timedelta(minutes=MINUTOS_SEM_SINAL)

    res = await sessao.execute(
        SQL_DISPOSITIVOS_SEM_SINAL_COM_ENTREGA,
        {"data_local": data_local, "limite_sem_sinal": limite},
    )
    linhas = res.mappings().all()

    mensagens_telegram: list[str] = []
    for row in linhas:
        msg = await registrar_alerta_sem_sinal(
            sessao=sessao,
            dispositivo_id=str(row["dispositivo_id"]),
            rotulo_aparelho=str(row["rotulo"]),
            ultimo_recebimento=row["ultimo_recebimento"],
            ocorrido_em=agora_utc,
        )
        if msg:
            mensagens_telegram.append(msg)

    if mensagens_telegram:
        await sessao.commit()
        await despachar_mensagens_telegram(mensagens_telegram)
    return len(mensagens_telegram)


async def limpar_posicoes_antigas(
    sessao: AsyncSession,
    retencao_dias: int,
    agora: datetime | None = None,
) -> int:
    """Remove posições mais antigas que RETENCAO_DIAS conforme regra de LGPD."""
    agora_utc = agora or datetime.now(timezone.utc)
    limite = agora_utc - timedelta(days=retencao_dias)

    res = await sessao.execute(
        SQL_APAGAR_POSICOES_ANTIGAS, {"limite_retencao": limite}
    )
    removidas = int(res.rowcount or 0)
    await sessao.commit()

    if removidas > 0:
        logger.info(
            "Retenção LGPD: %d posições anteriores a %s removidas.",
            removidas,
            limite.isoformat(),
        )
    return removidas


async def loop_verificador(parar_evento: asyncio.Event) -> None:
    """Executa verificações periódicas a cada 1 minuto e limpeza LGPD 1x por dia."""
    config = obter_config()
    if not config.database_url:
        logger.info("Verificador periódico inativo: DATABASE_URL não configurada.")
        return

    ultima_limpeza: date | None = None
    tz = ZoneInfo(config.timezone)

    logger.info(
        "Verificador periódico iniciado (intervalo=%ds, retencao=%d dias).",
        INTERVALO_VERIFICADOR_SEG,
        config.retencao_dias,
    )
    while not parar_evento.is_set():
        try:
            await asyncio.wait_for(
                parar_evento.wait(), timeout=INTERVALO_VERIFICADOR_SEG
            )
            break
        except asyncio.TimeoutError:
            pass

        try:
            session_factory = obter_session_factory()
            async with session_factory() as sessao:
                await verificar_candidatas_pendentes(
                    sessao=sessao,
                    min_permanencia_seg=config.min_permanencia_seg,
                    timezone_nome=config.timezone,
                )
                await verificar_dispositivos_sem_sinal(
                    sessao=sessao,
                    timezone_nome=config.timezone,
                )
                hoje_local = datetime.now(timezone.utc).astimezone(tz).date()
                if ultima_limpeza != hoje_local:
                    await limpar_posicoes_antigas(
                        sessao=sessao,
                        retencao_dias=config.retencao_dias,
                    )
                    ultima_limpeza = hoje_local
        except Exception:
            logger.exception("Erro na execução do verificador periódico.")
