"""Parser de posições enviadas pelo Traccar Client nos formatos A e B."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl

FATOR_NOS_PARA_KMH = 1.852
FATOR_MS_PARA_KMH = 3.6


class ErroParsePosicao(ValueError):
    """Erro lançado quando o payload recebido não pode ser interpretado."""


@dataclass(frozen=True, slots=True)
class PosicaoRecebida:
    """Representação normalizada de uma posição GPS pronta para persistência."""

    identificador: str
    fix_time: datetime
    latitude: float
    longitude: float
    precisao_m: float | None = None
    velocidade_kmh: float | None = None
    direcao: float | None = None
    bateria: int | None = None


def _converter_float(valor: Any, nome_campo: str, obrigatorio: bool = False) -> float | None:
    """Converte um valor para float finito, validando obrigatoriedade."""
    if valor is None or valor == "":
        if obrigatorio:
            raise ErroParsePosicao(f"Campo obrigatório ausente: {nome_campo}")
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError) as exc:
        raise ErroParsePosicao(f"Valor numérico inválido em '{nome_campo}': {valor!r}") from exc
    if not math.isfinite(numero):
        raise ErroParsePosicao(f"Valor não finito em '{nome_campo}': {valor!r}")
    return numero


def _converter_timestamp(valor: Any) -> datetime:
    """Converte timestamp Unix (segundos ou milissegundos) ou ISO 8601 para UTC."""
    if valor is None or valor == "":
        raise ErroParsePosicao("Campo obrigatório ausente: timestamp")

    # Tenta interpretar como número Unix (s ou ms)
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        numero = float(valor)
        if not math.isfinite(numero):
            raise ErroParsePosicao(f"Timestamp numérico inválido: {valor!r}")
        if abs(numero) > 1e11:
            numero /= 1000.0
        try:
            return datetime.fromtimestamp(numero, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ErroParsePosicao(f"Timestamp Unix fora do intervalo: {valor!r}") from exc

    texto = str(valor).strip()
    if not texto:
        raise ErroParsePosicao("Campo obrigatório ausente: timestamp")

    try:
        numero = float(texto)
    except ValueError:
        numero = None

    if numero is not None:
        if not math.isfinite(numero):
            raise ErroParsePosicao(f"Timestamp numérico inválido: {valor!r}")
        if abs(numero) > 1e11:
            numero /= 1000.0
        try:
            return datetime.fromtimestamp(numero, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ErroParsePosicao(f"Timestamp Unix fora do intervalo: {valor!r}") from exc

    # Tenta interpretar como ISO 8601
    iso = texto[:-1] + "+00:00" if texto.endswith(("Z", "z")) else texto
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise ErroParsePosicao(f"Timestamp ISO 8601 inválido: {valor!r}") from exc

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _validar_coordenadas(lat: float, lon: float) -> None:
    """Garante que latitude e longitude estão dentro dos limites geográficos."""
    if not (-90.0 <= lat <= 90.0):
        raise ErroParsePosicao(f"Latitude fora do intervalo [-90, 90]: {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise ErroParsePosicao(f"Longitude fora do intervalo [-180, 180]: {lon}")


def _normalizar_bateria_percentual(valor: Any) -> int | None:
    """Normaliza bateria enviada em porcentagem (0..100) no formato A."""
    numero = _converter_float(valor, "batt", obrigatorio=False)
    if numero is None or numero < 0:
        return None
    return min(100, round(numero))


def _normalizar_bateria_fracao(valor: Any) -> int | None:
    """Normaliza bateria enviada como fração (0..1) no formato B."""
    numero = _converter_float(valor, "battery.level", obrigatorio=False)
    if numero is None or numero < 0:
        return None
    if numero <= 1.0:
        return round(numero * 100)
    return min(100, round(numero))


def parse_formato_a(parametros: dict[str, Any]) -> list[PosicaoRecebida]:
    """Interpreta payload no formato A (query string ou form-urlencoded).

    No formato A:
    - `speed` vem em nós (convertido para km/h multiplicando por 1,852);
    - `batt` vem em porcentagem (0 a 100).
    """
    identificador = parametros.get("id") or parametros.get("deviceid")
    if identificador is None or not str(identificador).strip():
        raise ErroParsePosicao("Identificador do aparelho ausente (id ou deviceid).")
    identificador_limpo = str(identificador).strip()

    lat = _converter_float(parametros.get("lat"), "lat", obrigatorio=True)
    lon = _converter_float(parametros.get("lon"), "lon", obrigatorio=True)
    assert lat is not None and lon is not None
    _validar_coordenadas(lat, lon)

    fix_time = _converter_timestamp(parametros.get("timestamp"))

    velocidade_nos = _converter_float(parametros.get("speed"), "speed", obrigatorio=False)
    velocidade_kmh = (
        round(velocidade_nos * FATOR_NOS_PARA_KMH, 3)
        if velocidade_nos is not None and velocidade_nos >= 0
        else None
    )

    valor_direcao = parametros.get("bearing")
    if valor_direcao is None or valor_direcao == "":
        valor_direcao = parametros.get("heading")
    direcao = _converter_float(valor_direcao, "bearing", obrigatorio=False)
    if direcao is not None and direcao < 0:
        direcao = None

    precisao_m = _converter_float(parametros.get("accuracy"), "accuracy", obrigatorio=False)
    if precisao_m is not None and precisao_m < 0:
        precisao_m = None

    bateria = _normalizar_bateria_percentual(parametros.get("batt"))

    return [
        PosicaoRecebida(
            identificador=identificador_limpo,
            fix_time=fix_time,
            latitude=lat,
            longitude=lon,
            precisao_m=precisao_m,
            velocidade_kmh=velocidade_kmh,
            direcao=direcao,
            bateria=bateria,
        )
    ]


def _parse_item_location_b(identificador: str, item: Any) -> PosicaoRecebida:
    """Interpreta um único objeto `location` do formato B (JSON)."""
    if not isinstance(item, dict):
        raise ErroParsePosicao("Item de 'location' deve ser um objeto JSON.")

    coords = item.get("coords")
    if not isinstance(coords, dict):
        raise ErroParsePosicao("Objeto 'coords' ausente ou inválido em 'location'.")

    lat = _converter_float(coords.get("latitude"), "coords.latitude", obrigatorio=True)
    lon = _converter_float(coords.get("longitude"), "coords.longitude", obrigatorio=True)
    assert lat is not None and lon is not None
    _validar_coordenadas(lat, lon)

    fix_time = _converter_timestamp(item.get("timestamp"))

    velocidade_ms = _converter_float(coords.get("speed"), "coords.speed", obrigatorio=False)
    velocidade_kmh = (
        round(velocidade_ms * FATOR_MS_PARA_KMH, 3)
        if velocidade_ms is not None and velocidade_ms >= 0
        else None
    )

    direcao = _converter_float(coords.get("heading"), "coords.heading", obrigatorio=False)
    if direcao is not None and direcao < 0:
        direcao = None

    precisao_m = _converter_float(coords.get("accuracy"), "coords.accuracy", obrigatorio=False)
    if precisao_m is not None and precisao_m < 0:
        precisao_m = None

    bloco_bateria = item.get("battery")
    nivel_bateria = (
        bloco_bateria.get("level") if isinstance(bloco_bateria, dict) else None
    )
    bateria = _normalizar_bateria_fracao(nivel_bateria)

    return PosicaoRecebida(
        identificador=identificador,
        fix_time=fix_time,
        latitude=lat,
        longitude=lon,
        precisao_m=precisao_m,
        velocidade_kmh=velocidade_kmh,
        direcao=direcao,
        bateria=bateria,
    )


def parse_formato_b(payload: Any) -> list[PosicaoRecebida]:
    """Interpreta payload no formato B (JSON de versões antigas do app).

    No formato B:
    - `speed` vem em m/s (convertido para km/h multiplicando por 3,6);
    - `battery.level` vem de 0 a 1 (convertido para porcentagem 0..100);
    - `location` pode ser um objeto único ou uma lista de objetos.
    """
    if not isinstance(payload, dict):
        raise ErroParsePosicao("Corpo JSON deve ser um objeto.")

    identificador = payload.get("device_id") or payload.get("id") or payload.get("deviceid")
    if identificador is None or not str(identificador).strip():
        raise ErroParsePosicao("Identificador do aparelho ausente (device_id).")
    identificador_limpo = str(identificador).strip()

    locations = payload.get("location")
    if locations is None:
        raise ErroParsePosicao("Campo obrigatório ausente: location")

    if isinstance(locations, list):
        if not locations:
            raise ErroParsePosicao("Lista 'location' está vazia.")
        posicoes = [_parse_item_location_b(identificador_limpo, item) for item in locations]
    else:
        posicoes = [_parse_item_location_b(identificador_limpo, locations)]

    # Garante processamento em ordem cronológica de fix_time
    posicoes.sort(key=lambda pos: pos.fix_time)
    return posicoes


def parse_form_urlencoded(corpo_bruto: bytes) -> dict[str, str]:
    """Decodifica um corpo application/x-www-form-urlencoded em dicionário."""
    try:
        texto = corpo_bruto.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ErroParsePosicao("Corpo da requisição não está em UTF-8 válido.") from exc
    return dict(parse_qsl(texto, keep_blank_values=False))
