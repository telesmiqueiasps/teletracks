"""Configuração de logs da aplicação com mascaramento de segredos."""

import logging

from app.core.config import obter_config


class FiltroMascararToken(logging.Filter):
    """Substitui o token de ingestão por '***' antes de emitir o log."""

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._token:
            return True

        if isinstance(record.msg, str) and self._token in record.msg:
            record.msg = record.msg.replace(self._token, "***")

        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    chave: (
                        valor.replace(self._token, "***")
                        if isinstance(valor, str)
                        else valor
                    )
                    for chave, valor in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    arg.replace(self._token, "***")
                    if isinstance(arg, str)
                    else arg
                    for arg in record.args
                )

        return True


def configurar_logs() -> None:
    """Inicializa os logs da aplicação e mascara o token no acesso do Uvicorn."""
    config = obter_config()
    nivel = logging.DEBUG if config.debug else logging.INFO

    logging.basicConfig(
        level=nivel,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    filtro = FiltroMascararToken(config.ingest_token)
    for nome_logger in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(nome_logger)
        logger.addFilter(filtro)
