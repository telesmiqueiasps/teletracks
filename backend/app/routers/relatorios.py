"""Rotas de relatórios de permanência (JSON para tela e exportação CSV)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import text

from app.core.auth import UsuarioAtual, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/relatorios", tags=["relatorios"])

SQL_RELATORIO_PERMANENCIA = text(
    """
    select
      v.id::text as visita_id,
      c.id::text as cliente_id,
      c.nome as cliente_nome,
      m.id::text as motorista_id,
      coalesce(m.nome, d.identificador) as motorista_nome,
      d.identificador as dispositivo_identificador,
      v.estado,
      v.chegada,
      v.saida,
      v.duracao_seg
    from visitas v
    join clientes c on c.id = v.cliente_id
    join dispositivos d on d.id = v.dispositivo_id
    left join motoristas m on m.id = v.motorista_id
    where v.estado in ('confirmada', 'encerrada')
      and v.chegada >= cast(:inicio_utc as timestamptz)
      and v.chegada < cast(:fim_utc as timestamptz)
      and (cast(:cliente_id as uuid) is null or v.cliente_id = cast(:cliente_id as uuid))
      and (cast(:motorista_id as uuid) is null or v.motorista_id = cast(:motorista_id as uuid))
    order by v.chegada desc
    """
)


def _intervalo_utc(
    inicio: date | None, fim: date | None, timezone_nome: str
) -> tuple[date, date, datetime, datetime]:
    """Converte datas locais (inclusive) para intervalo [inicio_utc, fim_utc)."""
    tz = ZoneInfo(timezone_nome)
    hoje = datetime.now(timezone.utc).astimezone(tz).date()
    data_fim = fim or hoje
    data_inicio = inicio or (data_fim - timedelta(days=6))

    inicio_utc = datetime.combine(data_inicio, time.min, tzinfo=tz).astimezone(
        timezone.utc
    )
    fim_utc = datetime.combine(
        data_fim + timedelta(days=1), time.min, tzinfo=tz
    ).astimezone(timezone.utc)
    return data_inicio, data_fim, inicio_utc, fim_utc


def _formatar_data_hora_local(dt: datetime | None, timezone_nome: str) -> str:
    if dt is None:
        return ""
    return dt.astimezone(ZoneInfo(timezone_nome)).strftime("%d/%m/%Y %H:%M:%S")


async def _consultar_permanencia(
    inicio: date | None,
    fim: date | None,
    cliente_id: UUID | None,
    motorista_id: UUID | None,
) -> tuple[date, date, str, list[dict[str, Any]]]:
    config = obter_config()
    data_inicio, data_fim, inicio_utc, fim_utc = _intervalo_utc(
        inicio, fim, config.timezone
    )

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_RELATORIO_PERMANENCIA,
            {
                "inicio_utc": inicio_utc,
                "fim_utc": fim_utc,
                "cliente_id": str(cliente_id) if cliente_id else None,
                "motorista_id": str(motorista_id) if motorista_id else None,
            },
        )
        linhas = [dict(row) for row in res.mappings().all()]

    return data_inicio, data_fim, config.timezone, linhas


@router.get("/permanencia")
async def relatorio_permanencia_json(
    inicio: date | None = Query(default=None),
    fim: date | None = Query(default=None),
    cliente_id: UUID | None = Query(default=None),
    motorista_id: UUID | None = Query(default=None),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Retorna visitas e resumo de permanência em JSON para exibição no painel."""
    data_inicio, data_fim, tz_nome, linhas = await _consultar_permanencia(
        inicio, fim, cliente_id, motorista_id
    )

    itens = []
    total_duracao_seg = 0
    qtd_encerradas = 0
    for row in linhas:
        dur = row["duracao_seg"]
        if dur is not None:
            total_duracao_seg += int(dur)
            qtd_encerradas += 1
        itens.append(
            {
                "visita_id": row["visita_id"],
                "cliente_id": row["cliente_id"],
                "cliente_nome": row["cliente_nome"],
                "motorista_id": row["motorista_id"],
                "motorista_nome": row["motorista_nome"],
                "dispositivo_identificador": row["dispositivo_identificador"],
                "estado": row["estado"],
                "chegada": row["chegada"].isoformat() if row["chegada"] else None,
                "saida": row["saida"].isoformat() if row["saida"] else None,
                "duracao_seg": dur,
            }
        )

    media_seg = (
        round(total_duracao_seg / qtd_encerradas) if qtd_encerradas > 0 else 0
    )

    return {
        "inicio": data_inicio.isoformat(),
        "fim": data_fim.isoformat(),
        "timezone": tz_nome,
        "resumo": {
            "total_visitas": len(itens),
            "visitas_encerradas": qtd_encerradas,
            "tempo_total_seg": total_duracao_seg,
            "tempo_medio_seg": media_seg,
        },
        "itens": itens,
    }


@router.get("/permanencia.csv")
async def relatorio_permanencia_csv(
    inicio: date | None = Query(default=None),
    fim: date | None = Query(default=None),
    cliente_id: UUID | None = Query(default=None),
    motorista_id: UUID | None = Query(default=None),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> Response:
    """Exporta o relatório de permanência por cliente e motorista em formato CSV."""
    data_inicio, data_fim, tz_nome, linhas = await _consultar_permanencia(
        inicio, fim, cliente_id, motorista_id
    )

    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    escritor.writerow(
        [
            "Cliente",
            "Motorista",
            "Aparelho",
            "Chegada",
            "Saida",
            "Duracao (min)",
            "Estado",
        ]
    )

    for row in linhas:
        dur_min = (
            f"{row['duracao_seg'] / 60:.1f}"
            if row["duracao_seg"] is not None
            else ""
        )
        escritor.writerow(
            [
                row["cliente_nome"],
                row["motorista_nome"],
                row["dispositivo_identificador"],
                _formatar_data_hora_local(row["chegada"], tz_nome),
                _formatar_data_hora_local(row["saida"], tz_nome),
                dur_min,
                row["estado"],
            ]
        )

    conteudo_bytes = buffer.getvalue().encode("utf-8-sig")
    nome_arquivo = f"permanencia_{data_inicio.isoformat()}_{data_fim.isoformat()}.csv"

    return Response(
        content=conteudo_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"'
        },
    )
