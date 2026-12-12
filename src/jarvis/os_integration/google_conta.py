"""Conexao com a conta Google do senhor (Agenda e Contatos, SO LEITURA).

Como funciona:
1. Uma vez, o senhor cria um "app" gratis no Google Cloud e baixa o arquivo do cliente OAuth
   (passo a passo em ``docs/google-agenda-contatos.md``).
2. Roda ``jarvis --conectar-google CAMINHO_DO_ARQUIVO.json``: o navegador abre a tela de
   login do Google, o senhor autoriza e o Jarvis guarda a autorizacao.
3. Depois disso a autorizacao se renova sozinha. Para cortar o acesso:
   ``jarvis --desconectar-google`` (ou em myaccount.google.com > Seguranca > Apps).

Os dois arquivos (cliente e autorizacao) ficam na pasta de configuracoes do Jarvis
(``%APPDATA%\\Jarvis``), que nenhuma acao de arquivo do Jarvis consegue ler.
Permissoes pedidas ao Google: so LER a agenda e os contatos. Nada e criado nem apagado.
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ESCOPOS: tuple[str, ...] = (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/contacts.readonly",
)
ARQ_CLIENTE = "google_cliente.json"
ARQ_TOKEN = "google_token.json"
TEMPO_LIMITE_S = 15

MSG_NAO_CONECTADO = (
    "A conta Google ainda não está conectada. No PowerShell, rode: jarvis --conectar-google "
    "(o passo a passo está em docs/google-agenda-contatos.md)."
)
MSG_RECONECTAR = (
    "A autorização do Google expirou ou foi cortada. Rode de novo: jarvis --conectar-google"
)


class GoogleNaoConectado(RuntimeError):
    """Sem autorizacao valida (a frase vai direto para o senhor)."""


def _pasta() -> Path:
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario()


def cliente_valido(caminho: Path) -> bool:
    """True se o arquivo parece um cliente OAuth do tipo "App para computador"."""
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    instalado = dados.get("installed") if isinstance(dados, dict) else None
    return isinstance(instalado, dict) and bool(instalado.get("client_id"))


def conectar(arquivo_cliente: str = "", pasta: Path | None = None) -> str:
    """Abre o login do Google no navegador e guarda a autorizacao. Devolve a frase final.

    Args:
        arquivo_cliente: o .json baixado do Google Cloud. Vazio = usa o que ja foi guardado.
        pasta: pasta das configuracoes (testes); None usa a do Jarvis.
    """
    from google_auth_oauthlib.flow import InstalledAppFlow

    destino = pasta or _pasta()
    destino.mkdir(parents=True, exist_ok=True)
    cliente = destino / ARQ_CLIENTE
    if arquivo_cliente:
        origem = Path(arquivo_cliente.strip().strip('"')).expanduser()
        if not origem.is_file():
            return f"Não achei o arquivo: {origem}"
        if not cliente_valido(origem):
            return (
                "Esse arquivo não é um cliente OAuth do tipo 'App para computador'. "
                "Veja o passo a passo em docs/google-agenda-contatos.md."
            )
        shutil.copyfile(origem, cliente)
    elif not cliente.is_file():
        return (
            "Falta o arquivo do Google Cloud. Rode: jarvis --conectar-google "
            '"C:\\caminho\\do\\client_secret.json"'
        )
    fluxo = InstalledAppFlow.from_client_secrets_file(str(cliente), list(ESCOPOS))
    credenciais = fluxo.run_local_server(
        port=0,
        open_browser=True,
        prompt="consent",
        authorization_prompt_message="Abrindo o navegador para você entrar na conta Google...",
        success_message="Pronto! Pode fechar esta aba e voltar para o Jarvis.",
    )
    (destino / ARQ_TOKEN).write_text(credenciais.to_json(), encoding="utf-8")
    logger.info("conta google conectada (escopos: %s)", ", ".join(ESCOPOS))
    return "Conta Google conectada. O Jarvis já pode ler sua agenda e seus contatos."


def desconectar(pasta: Path | None = None) -> str:
    """Apaga a autorizacao guardada (o arquivo do cliente fica, para reconectar depois)."""
    token = (pasta or _pasta()) / ARQ_TOKEN
    if not token.exists():
        return "A conta Google já estava desconectada."
    token.unlink()
    logger.info("conta google desconectada")
    return (
        "Conta Google desconectada neste computador. Para cortar de vez, remova o app em "
        "myaccount.google.com > Segurança > Apps de terceiros."
    )


class ContaGoogle:
    """Faz pedidos GET autenticados as APIs do Google (Agenda e Contatos)."""

    def __init__(self, pasta: Path | None = None) -> None:
        self._pasta = pasta
        self._sessao: Any = None
        self._trava = threading.Lock()

    def _arquivo_token(self) -> Path:
        return (self._pasta or _pasta()) / ARQ_TOKEN

    def conectada(self) -> bool:
        """True se existe uma autorizacao guardada."""
        return self._arquivo_token().is_file()

    def _abrir_sessao(self) -> Any:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import AuthorizedSession, Request
        from google.oauth2.credentials import Credentials

        arquivo = self._arquivo_token()
        if not arquivo.is_file():
            raise GoogleNaoConectado(MSG_NAO_CONECTADO)
        try:
            credenciais = Credentials.from_authorized_user_file(str(arquivo), list(ESCOPOS))
        except (OSError, ValueError) as erro:
            raise GoogleNaoConectado(MSG_RECONECTAR) from erro
        if not credenciais.valid:
            if not credenciais.refresh_token:
                raise GoogleNaoConectado(MSG_RECONECTAR)
            try:
                credenciais.refresh(Request())
            except RefreshError as erro:
                raise GoogleNaoConectado(MSG_RECONECTAR) from erro
            arquivo.write_text(credenciais.to_json(), encoding="utf-8")
        return AuthorizedSession(credenciais)

    def get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET autenticado; devolve o JSON. Autorizacao invalida vira ``GoogleNaoConectado``."""
        with self._trava:
            if self._sessao is None:
                self._sessao = self._abrir_sessao()
            sessao = self._sessao
        resposta = sessao.get(url, params=params or {}, timeout=TEMPO_LIMITE_S)
        if resposta.status_code in (401, 403):
            with self._trava:
                self._sessao = None
            corpo = resposta.text[:300]
            logger.warning("google %s: %s", resposta.status_code, corpo)
            if "SERVICE_DISABLED" in corpo or "has not been used" in corpo:
                raise GoogleNaoConectado(
                    "A API do Google não está ativada no seu projeto do Google Cloud. Veja o "
                    "passo 2 em docs/google-agenda-contatos.md."
                )
            raise GoogleNaoConectado(MSG_RECONECTAR)
        resposta.raise_for_status()
        dados = resposta.json()
        return dados if isinstance(dados, dict) else {}
