"""Simulador de rotas no formato A do Traccar Client para testes locais.

Envia uma sequência de posições simulando:
1. Aproximação até o endereço de destino;
2. Permanência parado no local (por padrão, 4 minutos simulados);
3. Saída do local.

Com `--sem-internet`, acumula os pontos da parada/início da saída em fila local
e reenvia tudo quando a conexão "volta", simulando o offline buffering do app.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

METROS_POR_GRAU_LAT = 111_320.0


@dataclass(frozen=True, slots=True)
class PontoSimulado:
    """Um ponto da rota simulada pronto para envio no formato A."""

    fase: str
    params: dict[str, str]


def _carregar_token_env() -> str:
    """Tenta ler INGEST_TOKEN do ambiente ou de backend/.env."""
    token = os.getenv("INGEST_TOKEN", "").strip()
    if token:
        return token

    env_path = Path(__file__).resolve().parents[1] / "backend" / ".env"
    if env_path.is_file():
        for linha in env_path.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha.startswith("INGEST_TOKEN="):
                return linha.split("=", 1)[1].strip()
    return ""


def gerar_rota(
    device_id: str,
    lat_destino: float,
    lon_destino: float,
    inicio: datetime | None = None,
    passo_seg: int = 30,
) -> list[PontoSimulado]:
    """Gera uma rota completa (aproximar -> parar -> sair) no formato A."""
    agora = (inicio or datetime.now(timezone.utc)).astimezone(timezone.utc)
    pontos: list[PontoSimulado] = []
    indice = 0

    def adicionar(
        fase: str,
        deslocamento_m: float,
        velocidade_nos: float,
        direcao: float,
        precisao_m: float = 10.0,
        bateria: int = 85,
    ) -> None:
        nonlocal indice
        ts = int((agora + timedelta(seconds=indice * passo_seg)).timestamp())
        lat = lat_destino + (deslocamento_m / METROS_POR_GRAU_LAT)
        pontos.append(
            PontoSimulado(
                fase=fase,
                params={
                    "id": device_id,
                    "lat": f"{lat:.6f}",
                    "lon": f"{lon_destino:.6f}",
                    "timestamp": str(ts),
                    "speed": f"{velocidade_nos:.2f}",
                    "bearing": f"{direcao:.1f}",
                    "accuracy": f"{precisao_m:.1f}",
                    "batt": str(bateria),
                },
            )
        )
        indice += 1

    # 1. Aproximação (600m -> 100m, ~36 km/h ≈ 19.44 nós)
    for dist_m in (600, 450, 300, 180, 90):
        adicionar("aproximando", dist_m, velocidade_nos=19.44, direcao=180.0, bateria=88)

    # 2. Parado no local (8 pontos x 30s = 240s = 4 minutos)
    for passo in range(8):
        ruido_m = (passo % 3) * 1.5
        adicionar("parado", ruido_m, velocidade_nos=0.0, direcao=180.0, bateria=86)

    # 3. Saída (100m -> 600m no sentido oposto)
    for dist_m in (-100, -220, -350, -480, -620):
        adicionar("saindo", dist_m, velocidade_nos=19.44, direcao=180.0, bateria=84)

    return pontos


def enviar_ponto(client: httpx.Client, endpoint: str, ponto: PontoSimulado) -> int:
    """Envia um ponto via POST application/x-www-form-urlencoded."""
    resposta = client.post(endpoint, data=ponto.params, timeout=10.0)
    print(
        f"[{ponto.fase:11s}] ts={ponto.params['timestamp']} "
        f"lat={ponto.params['lat']} lon={ponto.params['lon']} "
        f"-> HTTP {resposta.status_code} {resposta.text}"
    )
    return resposta.status_code


def executar_simulacao(
    url_base: str,
    token: str,
    device_id: str,
    lat: float,
    lon: float,
    intervalo_real_seg: float,
    sem_internet: bool,
) -> None:
    """Executa a simulação de envio contra a API."""
    endpoint = f"{url_base.rstrip('/')}/ingest/{token}"
    rota = gerar_rota(device_id=device_id, lat_destino=lat, lon_destino=lon)
    fila_offline: list[PontoSimulado] = []

    print(
        f"Iniciando simulação | aparelho={device_id} | pontos={len(rota)} | "
        f"sem_internet={sem_internet}"
    )

    with httpx.Client() as client:
        for i, ponto in enumerate(rota):
            # Simula queda de internet durante a parada e início da saída
            if sem_internet and 6 <= i <= 14:
                fila_offline.append(ponto)
                print(
                    f"[OFFLINE    ] retido na fila ({len(fila_offline)}): "
                    f"fase={ponto.fase} ts={ponto.params['timestamp']}"
                )
            else:
                if fila_offline:
                    print(
                        f"\n--- Conexão restabelecida! Reenviando {len(fila_offline)} "
                        f"pontos atrasados ---"
                    )
                    for retido in fila_offline:
                        enviar_ponto(client, endpoint, retido)
                    fila_offline.clear()
                    print("--- Fila offline esvaziada ---\n")

                enviar_ponto(client, endpoint, ponto)

            if intervalo_real_seg > 0:
                time.sleep(intervalo_real_seg)

        # Garante envio caso a rota termine com itens na fila
        for retido in fila_offline:
            enviar_ponto(client, endpoint, retido)

    print("Simulação concluída.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Simulador de rotas GPS no formato A do Traccar Client."
    )
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
        help="URL base da API (padrão: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--token",
        default=_carregar_token_env(),
        help="Token de ingestão (padrão: lê INGEST_TOKEN do ambiente ou backend/.env)",
    )
    parser.add_argument(
        "--device-id",
        default="simulador-01",
        help="Identificador do aparelho cadastrado em dispositivos.identificador",
    )
    parser.add_argument(
        "--lat",
        type=float,
        default=-6.76,
        help="Latitude do endereço de destino (padrão: -6.76)",
    )
    parser.add_argument(
        "--lon",
        type=float,
        default=-38.23,
        help="Longitude do endereço de destino (padrão: -38.23)",
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=0.2,
        help="Intervalo real em segundos entre envios (padrão: 0.2)",
    )
    parser.add_argument(
        "--sem-internet",
        action="store_true",
        help="Simula perda temporária de internet com reenvio posterior da fila",
    )

    args = parser.parse_args()
    if not args.token:
        print(
            "Erro: informe --token ou configure INGEST_TOKEN em backend/.env.",
            file=sys.stderr,
        )
        return 1

    executar_simulacao(
        url_base=args.url,
        token=args.token,
        device_id=args.device_id,
        lat=args.lat,
        lon=args.lon,
        intervalo_real_seg=args.intervalo,
        sem_internet=args.sem_internet,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
