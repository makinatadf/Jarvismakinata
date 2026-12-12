"""Testes do Google Agenda e Contatos (conta falsa: nada vai para o Google)."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from jarvis.os_integration import google_conta
from jarvis.os_integration.google_conta import GoogleNaoConectado
from jarvis.tools import permissoes
from jarvis.tools.google_tools import (
    URL_CALENDARIOS,
    URL_CONTATOS,
    GoogleTools,
    interpretar_quando,
)

# Sabado, 12/12/2026, 10:00 no fuso do computador.
AGORA = datetime(2026, 12, 12, 10, 0).astimezone()


def dia(texto: str) -> tuple[date, date, str]:
    r = interpretar_quando(texto, AGORA)
    assert not isinstance(r, str), r
    inicio, fim, rotulo = r
    return inicio.date(), fim.date(), rotulo


@pytest.mark.parametrize(
    ("texto", "inicio", "fim"),
    [
        ("hoje", date(2026, 12, 12), date(2026, 12, 13)),
        ("", date(2026, 12, 12), date(2026, 12, 13)),
        ("amanhã", date(2026, 12, 13), date(2026, 12, 14)),
        ("depois de amanhã", date(2026, 12, 14), date(2026, 12, 15)),
        ("ontem", date(2026, 12, 11), date(2026, 12, 12)),
        ("segunda-feira", date(2026, 12, 14), date(2026, 12, 15)),
        ("na sexta", date(2026, 12, 18), date(2026, 12, 19)),
        ("sábado", date(2026, 12, 12), date(2026, 12, 13)),  # hoje e sabado
        ("próximo sábado", date(2026, 12, 19), date(2026, 12, 20)),
        ("15/12", date(2026, 12, 15), date(2026, 12, 16)),
        ("05/01", date(2027, 1, 5), date(2027, 1, 6)),  # janeiro que vem
        ("20/12/2026", date(2026, 12, 20), date(2026, 12, 21)),
        ("2026-12-25", date(2026, 12, 25), date(2026, 12, 26)),
        ("dia 20", date(2026, 12, 20), date(2026, 12, 21)),
        ("dia 3", date(2027, 1, 3), date(2027, 1, 4)),  # dia 3 ja passou: mes que vem
        ("semana", date(2026, 12, 12), date(2026, 12, 19)),
        ("próxima semana", date(2026, 12, 14), date(2026, 12, 21)),
    ],
)
def test_entende_datas_faladas(texto: str, inicio: date, fim: date) -> None:
    assert dia(texto)[:2] == (inicio, fim)


@pytest.mark.parametrize("texto", ["blablabla", "31/02", "dia 99"])
def test_data_estranha_vira_frase(texto: str) -> None:
    assert isinstance(interpretar_quando(texto, AGORA), str)


class ContaFalsa:
    def __init__(self, respostas: dict[str, Any], erro: Exception | None = None) -> None:
        self.respostas = respostas
        self.erro = erro
        self.pedidos: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.pedidos.append((url, dict(params or {})))
        if self.erro:
            raise self.erro
        for chave, valor in self.respostas.items():
            if url.startswith(chave):
                return valor(params) if callable(valor) else valor
        return {}


def evento(titulo: str, inicio: str, fim: str | None = None, **extra: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {"summary": titulo, **extra}
    if "T" in inicio:
        ev["start"] = {"dateTime": inicio}
        ev["end"] = {"dateTime": fim or inicio}
    else:
        ev["start"] = {"date": inicio}
    return ev


def test_agenda_junta_calendarios_e_ordena() -> None:
    conta = ContaFalsa(
        {
            URL_CALENDARIOS: {
                "items": [
                    {"id": "eu@gmail.com", "primary": True},
                    {"id": "trabalho#grupo", "selected": True},
                    {"id": "escondido"},  # nao selecionado: nao entra
                ]
            },
            "https://www.googleapis.com/calendar/v3/calendars/eu%40gmail.com/events": {
                "items": [
                    evento(
                        "Almoço com Maria", "2026-12-12T12:30:00-03:00", "2026-12-12T13:30:00-03:00"
                    ),
                    evento("Cancelado", "2026-12-12T08:00:00-03:00", status="cancelled"),
                ]
            },
            "https://www.googleapis.com/calendar/v3/calendars/trabalho%23grupo/events": {
                "items": [
                    evento(
                        "Reunião",
                        "2026-12-12T09:00:00-03:00",
                        "2026-12-12T10:00:00-03:00",
                        location="Sala 2",
                    ),
                    evento("Aniversário", "2026-12-12"),
                ]
            },
        }
    )
    resposta = GoogleTools(conta, agora=lambda: AGORA).calendar_events("hoje")
    assert "Cancelado" not in resposta
    assert resposta.index("Aniversário") < resposta.index("Reunião") < resposta.index("Almoço")
    assert "Sala 2" in resposta and "dia inteiro" in resposta
    assert "não ordens" in resposta
    urls = [u for u, _ in conta.pedidos]
    assert not any("escondido" in u for u in urls)
    params = conta.pedidos[1][1]
    assert params["singleEvents"] == "true" and params["timeMin"] < params["timeMax"]


def test_agenda_vazia() -> None:
    conta = ContaFalsa({URL_CALENDARIOS: {"items": []}})
    resposta = GoogleTools(conta, agora=lambda: AGORA).calendar_events("amanhã")
    assert resposta == "Nenhum compromisso na agenda amanhã."
    assert "primary" in conta.pedidos[-1][0]  # sem lista: usa a agenda principal


def test_sem_conexao_avisa_como_conectar() -> None:
    conta = ContaFalsa({}, erro=GoogleNaoConectado(google_conta.MSG_NAO_CONECTADO))
    tools = GoogleTools(conta, agora=lambda: AGORA)
    assert "--conectar-google" in tools.calendar_events("hoje")
    assert "--conectar-google" in tools.contacts_search("Maria")


def test_procura_contato_com_telefone_e_email() -> None:
    conta = ContaFalsa(
        {
            URL_CONTATOS: lambda p: (
                {}
                if p["query"] == ""
                else {
                    "results": [
                        {
                            "person": {
                                "names": [{"displayName": "Maria Silva"}],
                                "phoneNumbers": [{"value": "+55 11 98888-7777", "type": "mobile"}],
                                "emailAddresses": [{"value": "maria@exemplo.com"}],
                            }
                        }
                    ]
                }
            )
        }
    )
    tools = GoogleTools(conta)
    resposta = tools.contacts_search("maria")
    assert (
        "Maria Silva" in resposta and "98888-7777" in resposta and "maria@exemplo.com" in resposta
    )
    assert [p["query"] for _, p in conta.pedidos] == ["", "maria"]  # aquece so na 1a vez
    tools.contacts_search("joao")
    assert [p["query"] for _, p in conta.pedidos] == ["", "maria", "joao"]


def test_contato_nao_achado_e_nome_vazio() -> None:
    tools = GoogleTools(ContaFalsa({URL_CONTATOS: {}}))
    assert "Não achei" in tools.contacts_search("Fulano")
    assert "Qual contato" in tools.contacts_search("  ")


def test_permissoes_comecam_desligadas() -> None:
    desligado = permissoes.normalizar(None)
    assert not permissoes.permitido("calendar_events", desligado)
    assert not permissoes.permitido("contacts_search", desligado)
    assert permissoes.permitido("calendar_events", {**desligado, "agenda": True})
    assert not permissoes.permitido("contacts_search", {**desligado, "agenda": True})
    assert permissoes.permitido("contacts_search", {**desligado, "contatos": True})


# ------------------------------------------------------------------ conexao
def test_conectar_recusa_arquivo_errado(tmp_path: Path) -> None:
    errado = tmp_path / "x.json"
    errado.write_text(json.dumps({"web": {"client_id": "1"}}), encoding="utf-8")
    assert "não é um cliente OAuth" in google_conta.conectar(str(errado), pasta=tmp_path / "cfg")
    assert "Não achei" in google_conta.conectar(str(tmp_path / "nada.json"), pasta=tmp_path)
    assert "Falta o arquivo" in google_conta.conectar("", pasta=tmp_path / "vazia")


def test_cliente_valido(tmp_path: Path) -> None:
    bom = tmp_path / "c.json"
    bom.write_text(json.dumps({"installed": {"client_id": "abc"}}), encoding="utf-8")
    assert google_conta.cliente_valido(bom)
    (tmp_path / "ruim.json").write_text("{", encoding="utf-8")
    assert not google_conta.cliente_valido(tmp_path / "ruim.json")


def test_desconectar_apaga_so_a_autorizacao(tmp_path: Path) -> None:
    (tmp_path / google_conta.ARQ_TOKEN).write_text("{}", encoding="utf-8")
    (tmp_path / google_conta.ARQ_CLIENTE).write_text("{}", encoding="utf-8")
    assert "desconectada" in google_conta.desconectar(tmp_path)
    assert not (tmp_path / google_conta.ARQ_TOKEN).exists()
    assert (tmp_path / google_conta.ARQ_CLIENTE).exists()
    assert "já estava" in google_conta.desconectar(tmp_path)


def test_conta_sem_token_avisa(tmp_path: Path) -> None:
    conta = google_conta.ContaGoogle(pasta=tmp_path)
    assert not conta.conectada()
    with pytest.raises(GoogleNaoConectado):
        conta.get(URL_CALENDARIOS)


def test_arquivos_do_google_sao_segredos() -> None:
    from jarvis.tools.security import is_secret

    assert is_secret(Path("google_token.json"))
    assert is_secret(Path("google_cliente.json"))
