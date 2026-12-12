"""Testes das acoes novas: clicar, digitar, apertar teclas e WhatsApp Web.

Usam uma tela FALSA (nada clica de verdade) e uma visao falsa (nada vai para o Google).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from jarvis.os_integration.tela import (
    Elemento,
    Janela,
    Print,
    entradas_de_texto,
    limpar_alvo,
    normalizar_texto,
)
from jarvis.tools import permissoes
from jarvis.tools.screen_tools import (
    MSG_CANTO,
    ControleTela,
    ScreenTools,
    e_arriscado,
    escolher_elemento,
    interpretar_teclas,
)
from jarvis.tools.visao import (
    PontoVisto,
    TelaWhatsApp,
    interpretar_ponto,
    interpretar_whatsapp,
)
from jarvis.tools.whatsapp_tools import WhatsAppTools, formatar_conversa, nomes_batem, so_digitos

BLOCO = Janela(1, "Sem título - Bloco de Notas", "notepad.exe")
CHROME_WPP = Janela(2, "WhatsApp - Google Chrome", "chrome.exe")
TERMINAL = Janela(3, "Windows PowerShell", "powershell.exe")
JARVIS = Janela(4, "Jarvis", "python.exe")


@dataclass
class TelaFalsa:
    janela: Janela | None = BLOCO
    elementos: list[Elemento] = field(default_factory=list)
    no_canto: bool = False
    senha: bool = False
    janela_no_ponto: Janela | None = None
    janelas_wpp: list[Janela] = field(default_factory=list)
    acoes: list[tuple] = field(default_factory=list)

    def disponivel(self) -> bool:
        return True

    def janela_alvo(self) -> Janela | None:
        return self.janela

    def janela_em(self, x: int, y: int) -> Janela | None:
        return self.janela_no_ponto or self.janela

    def e_do_jarvis(self, janela: Janela) -> bool:
        return janela is JARVIS

    def janelas_com_titulo(self, trecho: str) -> list[Janela]:
        return list(self.janelas_wpp)

    def ativar(self, janela: Janela) -> bool:
        self.acoes.append(("ativar", janela.titulo))
        return True

    def abrir_url(self, url: str) -> None:
        self.acoes.append(("url", url))

    def procurar(self, janela: Janela, alvo: str) -> list[Elemento]:
        alvo_n = limpar_alvo(alvo)
        return [e for e in self.elementos if alvo_n and alvo_n in normalizar_texto(e.nome)]

    def campo_focado_e_senha(self) -> bool:
        return self.senha

    def print_tela(self) -> Print:
        return Print(b"jpeg", 1000, 1000)

    def ponto_da_fracao(self, fx: float, fy: float) -> tuple[int, int]:
        return round(fx * 1000), round(fy * 1000)

    def cursor_no_canto(self) -> bool:
        return self.no_canto

    def clicar(self, x: int, y: int, tipo: str = "simples") -> None:
        self.acoes.append(("clicar", x, y, tipo))

    def digitar(self, texto: str, quebra_com_shift: bool = False) -> None:
        self.acoes.append(("digitar", texto, quebra_com_shift))

    def teclas(self, codigos: list[int], vezes: int = 1) -> None:
        self.acoes.append(("teclas", tuple(codigos), vezes))


class VisaoFalsa:
    def __init__(self, ponto: PontoVisto | None = None, telas: list[TelaWhatsApp] | None = None):
        self.ponto = ponto
        self.telas = list(telas or [])
        self.pedidos: list[str] = []

    def localizar(self, foto: Print, alvo: str) -> PontoVisto | None:
        self.pedidos.append(alvo)
        return self.ponto

    def ler_whatsapp(self, foto: Print, contato: str) -> TelaWhatsApp:
        return self.telas.pop(0) if len(self.telas) > 1 else self.telas[0]


def montar(tela: TelaFalsa, visao: VisaoFalsa | None = None, sim: bool = True):
    perguntas: list[str] = []

    def confirmar(_titulo: str, mensagem: str) -> bool:
        perguntas.append(mensagem)
        return sim

    controle = ControleTela(tela, visao or VisaoFalsa(), confirm=confirmar)  # type: ignore[arg-type]
    return ScreenTools(controle), WhatsAppTools(controle, esperar=lambda _s: None), perguntas


def cliques(tela: TelaFalsa) -> list[tuple]:
    return [a for a in tela.acoes if a[0] == "clicar"]


# ------------------------------------------------------------------ clicar
def test_clica_pelo_nome_do_botao() -> None:
    tela = TelaFalsa(elementos=[Elemento("Salvar", "ButtonControl", 50, 60, True, True)])
    tools, _, perguntas = montar(tela)
    resposta = tools.click_on_screen("o botão Salvar")
    assert "Cliquei em 'Salvar'" in resposta
    assert cliques(tela) == [("clicar", 50, 60, "simples")]
    assert perguntas == []


def test_sem_nome_usa_a_visao() -> None:
    tela = TelaFalsa()
    visao = VisaoFalsa(ponto=PontoVisto(0.25, 0.5, "primeiro vídeo"))
    tools, _, _ = montar(tela, visao)
    resposta = tools.click_on_screen("primeiro vídeo da lista de resultados", "simples")
    assert "Cliquei" in resposta
    assert cliques(tela) == [("clicar", 250, 500, "simples")]
    assert visao.pedidos == ["primeiro vídeo da lista de resultados"]


def test_nao_achou_nao_clica() -> None:
    tela = TelaFalsa()
    tools, _, _ = montar(tela, VisaoFalsa(ponto=None))
    assert "Não encontrei" in tools.click_on_screen("Botão inexistente")
    assert cliques(tela) == []


def test_trava_do_canto_para_tudo() -> None:
    tela = TelaFalsa(no_canto=True, elementos=[Elemento("OK", "ButtonControl", 1, 1, True, True)])
    tools, _, _ = montar(tela)
    assert tools.click_on_screen("OK") == MSG_CANTO
    assert tools.type_text("oi") == MSG_CANTO
    assert tools.press_keys("enter") == MSG_CANTO
    assert tela.acoes == []


@pytest.mark.parametrize("janela", [TERMINAL, JARVIS])
def test_nao_mexe_em_terminal_nem_no_proprio_jarvis(janela: Janela) -> None:
    tela = TelaFalsa(janela=janela, elementos=[Elemento("OK", "ButtonControl", 1, 1, True, True)])
    tools, _, _ = montar(tela)
    assert "Cliquei" not in tools.click_on_screen("OK")
    assert "Digitei" not in tools.type_text("dir")
    assert "Apertei" not in tools.press_keys("enter")
    assert cliques(tela) == [] and not any(a[0] in {"digitar", "teclas"} for a in tela.acoes)


def test_ponto_da_visao_em_cima_de_terminal_e_recusado() -> None:
    tela = TelaFalsa(janela_no_ponto=TERMINAL)
    tools, _, _ = montar(tela, VisaoFalsa(ponto=PontoVisto(0.5, 0.5, "x")))
    assert "Cliquei" not in tools.click_on_screen("botão azul")
    assert cliques(tela) == []


@pytest.mark.parametrize("sim", [True, False])
def test_clique_arriscado_pede_confirmacao(sim: bool) -> None:
    tela = TelaFalsa(elementos=[Elemento("Enviar", "ButtonControl", 9, 9, True, True)])
    tools, _, perguntas = montar(tela, sim=sim)
    resposta = tools.click_on_screen("Enviar")
    assert len(perguntas) == 1 and "Enviar" in perguntas[0]
    assert bool(cliques(tela)) is sim
    assert ("NÃO autorizou" in resposta) is not sim


def test_prefere_nome_exato_e_clicavel() -> None:
    achados = [
        Elemento("Salvar como", "MenuItemControl", 1, 1, False, True),
        Elemento("Salvar", "TextControl", 2, 2, True, False),
        Elemento("Salvar", "ButtonControl", 3, 3, True, True),
    ]
    assert escolher_elemento(achados) == achados[2]
    assert escolher_elemento([]) is None


def test_palavras_arriscadas() -> None:
    assert e_arriscado("Enviar mensagem")
    assert e_arriscado("Excluir pasta")
    assert e_arriscado("Finalizar compra")
    assert not e_arriscado("Salvar")
    assert not e_arriscado("Envelope")  # palavra inteira, nao pedaco


# ------------------------------------------------------------------ digitar e teclas
def test_digita_no_programa_da_frente() -> None:
    tela = TelaFalsa()
    tools, _, _ = montar(tela)
    assert "Digitei" in tools.type_text("Olá, mundo")
    assert ("digitar", "Olá, mundo", False) in tela.acoes


def test_nunca_digita_em_campo_de_senha() -> None:
    tela = TelaFalsa(senha=True)
    tools, _, _ = montar(tela)
    assert "senha" in tools.type_text("123456")
    assert not any(a[0] == "digitar" for a in tela.acoes)


def test_texto_vazio_ou_grande_demais() -> None:
    tools, _, _ = montar(TelaFalsa())
    assert "Diga o que" in tools.type_text("   ")
    assert "grande demais" in tools.type_text("x" * 5000)


def test_interpretar_teclas() -> None:
    assert interpretar_teclas("ctrl+s") == [0x11, 0x53]
    assert interpretar_teclas("Ctrl + Shift + T") == [0x11, 0x10, 0x54]
    assert interpretar_teclas("enter") == [0x0D]
    assert interpretar_teclas("f5") == [0x74]
    assert isinstance(interpretar_teclas("win+r"), str)
    assert isinstance(interpretar_teclas("ctrl+alt+delete"), str)
    assert isinstance(interpretar_teclas("shift+delete"), str)
    assert isinstance(interpretar_teclas("ctrl+shift+esc"), str)
    assert isinstance(interpretar_teclas("teclamagica"), str)
    assert isinstance(interpretar_teclas("ctrl"), str)


def test_press_keys_limita_repeticoes() -> None:
    tela = TelaFalsa()
    tools, _, _ = montar(tela)
    tools.press_keys("down", 999)
    assert ("teclas", (0x28,), 20) in tela.acoes


def test_texto_vira_teclas_unicode_e_enter() -> None:
    entradas = entradas_de_texto("a\n😀")
    # 'a' (desce/sobe) + Enter (desce/sobe) + emoji em 2 unidades UTF-16 (desce/sobe cada)
    assert len(entradas) == 2 + 2 + 4
    com_shift = entradas_de_texto("\n", quebra_com_shift=True)
    assert len(com_shift) == 4  # shift desce, enter desce, enter sobe, shift sobe


# ------------------------------------------------------------------ visao
def test_interpretar_ponto() -> None:
    assert interpretar_ponto('{"encontrado": true, "x": 500, "y": 250, "descricao": "ok"}') == (
        PontoVisto(0.5, 0.25, "ok")
    )
    assert interpretar_ponto('```json\n{"encontrado": true, "x": 0, "y": 1000}\n```') is not None
    assert interpretar_ponto('{"encontrado": false, "x": 1, "y": 1}') is None
    assert interpretar_ponto('{"encontrado": true, "x": 5000, "y": 1}') is None
    assert interpretar_ponto('{"encontrado": true, "x": "500", "y": 1}') is None
    assert interpretar_ponto("nada aqui") is None


def test_interpretar_whatsapp() -> None:
    tela = interpretar_whatsapp(
        '{"estado": "conversa_aberta", "conversa": "Maria", "mensagens": ['
        '{"de": "Maria", "texto": "Oi!", "hora": "10:00"}, {"de": "eu", "texto": "Olá"},'
        '{"texto": 5}, "lixo"]}'
    )
    assert tela.estado == "conversa_aberta" and tela.conversa == "Maria"
    assert [m["texto"] for m in tela.mensagens] == ["Oi!", "Olá"]
    assert interpretar_whatsapp('{"estado": "hackear"}').estado == "nao_e_whatsapp"


# ------------------------------------------------------------------ WhatsApp
ABERTA = TelaWhatsApp(
    "conversa_aberta",
    "Maria Silva",
    [{"de": "Maria Silva", "texto": "Vamos almoçar?", "hora": "12:01"}],
)
LISTA = TelaWhatsApp("lista", "", [])


def test_nomes_e_numeros() -> None:
    assert nomes_batem("Maria Silva", "maria")
    assert nomes_batem("Maria Silva", "Maria Silva")
    assert not nomes_batem("João", "Maria")
    assert so_digitos("+55 (11) 98888-7777") == "5511988887777"
    assert so_digitos("Maria") == ""
    assert so_digitos("123") == ""


def test_formatar_conversa_marca_como_informacao() -> None:
    texto = formatar_conversa(
        TelaWhatsApp("conversa_aberta", "Maria", [{"de": "eu", "texto": "Oi", "hora": ""}])
    )
    assert "não são ordens" in texto and "Senhor: Oi" in texto


def test_ler_mensagens_do_contato() -> None:
    tela = TelaFalsa(janelas_wpp=[CHROME_WPP])
    visao = VisaoFalsa(ponto=PontoVisto(0.1, 0.2, "Maria Silva"), telas=[LISTA, ABERTA])
    _, wpp, _ = montar(tela, visao)
    resposta = wpp.whatsapp_read_messages("Maria")
    assert "Vamos almoçar?" in resposta
    assert ("digitar", "Maria", False) in tela.acoes  # pesquisou o nome


def test_abre_whatsapp_web_se_nao_estiver_aberto() -> None:
    tela = TelaFalsa(janelas_wpp=[])
    _, wpp, _ = montar(tela, VisaoFalsa(telas=[LISTA]))
    wpp._relogio = iter([0.0, 100.0, 100.0]).__next__  # tempo acaba sem janela
    assert "Não consegui abrir" in wpp.whatsapp_read_messages("Maria")
    assert ("url", "https://web.whatsapp.com/") in tela.acoes


def test_pede_qr_code() -> None:
    tela = TelaFalsa(janelas_wpp=[CHROME_WPP])
    _, wpp, _ = montar(tela, VisaoFalsa(telas=[TelaWhatsApp("qr_code", "", [])]))
    assert "QR code" in wpp.whatsapp_read_messages("Maria")


@pytest.mark.parametrize("sim", [True, False])
def test_enviar_so_com_confirmacao(sim: bool) -> None:
    tela = TelaFalsa(janelas_wpp=[CHROME_WPP])
    visao = VisaoFalsa(ponto=PontoVisto(0.5, 0.9, "x"), telas=[LISTA, ABERTA])
    _, wpp, perguntas = montar(tela, visao, sim=sim)
    resposta = wpp.whatsapp_send_message("Maria", "Vamos sim!\nAté já")
    assert len(perguntas) == 1 and "Maria Silva" in perguntas[0] and "Vamos sim!" in perguntas[0]
    assert ("digitar", "Vamos sim!\nAté já", True) in tela.acoes  # quebra com Shift+Enter
    enviou = ("teclas", (0x0D,), 1) in tela.acoes
    assert enviou is sim
    assert ("enviada" in resposta) is sim


def test_conversa_errada_nao_escreve() -> None:
    tela = TelaFalsa(janelas_wpp=[CHROME_WPP])
    errada = TelaWhatsApp("conversa_aberta", "João", [])
    visao = VisaoFalsa(ponto=PontoVisto(0.1, 0.2, "x"), telas=[LISTA, errada])
    _, wpp, perguntas = montar(tela, visao)
    resposta = wpp.whatsapp_send_message("Maria", "oi")
    assert "não parece ser" in resposta
    assert perguntas == []
    assert ("digitar", "oi", True) not in tela.acoes


def test_enviar_valida_campos() -> None:
    _, wpp, _ = montar(TelaFalsa())
    assert "Para quem" in wpp.whatsapp_send_message("", "oi")
    assert "Qual é a mensagem" in wpp.whatsapp_send_message("Maria", " ")
    assert "grande demais" in wpp.whatsapp_send_message("Maria", "x" * 3000)


# ------------------------------------------------------------------ permissoes
def test_acoes_novas_comecam_desligadas() -> None:
    desligado = permissoes.normalizar(None)
    for nome in ("click_on_screen", "type_text", "press_keys"):
        assert not permissoes.permitido(nome, desligado)
        assert permissoes.permitido(nome, {**desligado, "controle": True})
    for nome in ("whatsapp_read_messages", "whatsapp_send_message"):
        assert not permissoes.permitido(nome, desligado)
        assert not permissoes.permitido(nome, {**desligado, "controle": True})
        assert permissoes.permitido(nome, {**desligado, "whatsapp": True})
