"""Controle da tela: clicar em botoes, digitar texto e apertar teclas nos programas abertos.

Regras (valem para TODAS as acoes daqui):
1. Permissao "Controlar mouse e teclado" (desligada por padrao) — conferida no registro.
2. TRAVA DO CANTO: mouse encostado num canto da tela = o Jarvis para e nao faz nada.
3. Programas proibidos: terminal, PowerShell, Prompt, Regedit, Gerenciador de Tarefas e a
   janela do proprio Jarvis. Nada de clicar nem digitar neles.
4. Clique "arriscado" (Enviar, Excluir, Comprar, Pagar...) so com o clique do senhor em "Sim".
5. Nunca digita em campo de senha.
6. Uma acao de tela por vez; tudo fica no log (o texto digitado nao vai para o log).

Como acha onde clicar: primeiro pelo NOME do botao (UI Automation do Windows, rapido e
certeiro); se nao achar, tira um print e pergunta ao Gemini onde esta (``Visao``).
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from typing import ClassVar, Protocol

from jarvis.os_integration import windows
from jarvis.os_integration.tela import Elemento, Janela, Print, limpar_alvo, normalizar_texto
from jarvis.tools.visao import PontoVisto, Visao

logger = logging.getLogger(__name__)

CONFIRM_TITLE = "Jarvis - confirmacao manual"
MAX_ALVO = 120
MAX_TEXTO = 2000
MAX_REPETICOES = 20
TRAVA_ESPERA_S = 2.0

# Executaveis onde o Jarvis nunca clica nem digita.
PROCESSOS_PROIBIDOS = frozenset(
    {
        "cmd.exe",
        "powershell.exe",
        "powershell_ise.exe",
        "pwsh.exe",
        "windowsterminal.exe",
        "wt.exe",
        "openconsole.exe",
        "conhost.exe",
        "wsl.exe",
        "bash.exe",
        "mintty.exe",
        "regedit.exe",
        "mmc.exe",
        "taskmgr.exe",
        "consent.exe",
        "credentialuibroker.exe",
        "lockapp.exe",
    }
)

# Clique nestas palavras abre a janela Sim/Nao antes.
_ARRISCADAS = (
    "enviar",
    "envia",
    "send",
    "excluir",
    "apagar",
    "deletar",
    "delete",
    "remover",
    "remove",
    "comprar",
    "compra",
    "buy",
    "pagar",
    "pagamento",
    "pay",
    "confirmar",
    "confirm",
    "transferir",
    "transferencia",
    "transfer",
    "pix",
    "finalizar",
    "concluir",
    "publicar",
    "publish",
    "postar",
    "post",
    "desinstalar",
    "uninstall",
    "formatar",
    "format",
    "assinar",
    "subscribe",
    "sair",
    "logout",
    "sign out",
    "desconectar",
    "encerrar",
    "redefinir",
    "reset",
    "esvaziar",
)
_RE_ARRISCADA = re.compile(r"\b(?:" + "|".join(re.escape(p) for p in _ARRISCADAS) + r")\b")

# Teclas aceitas em press_keys (nomes em ingles e alguns em portugues).
TECLAS: dict[str, int] = {
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "espaco": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "esquerda": 0x25,
    "up": 0x26,
    "cima": 0x26,
    "right": 0x27,
    "direita": 0x27,
    "down": 0x28,
    "baixo": 0x28,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
    **{chr(c): ord(chr(c).upper()) for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
}
MODIFICADORES: dict[str, int] = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12}
# Combinacoes recusadas mesmo com permissao (atalhos de sistema e apagar sem Lixeira).
COMBOS_PROIBIDOS = (
    frozenset({0x11, 0x12, 0x2E}),  # Ctrl+Alt+Del
    frozenset({0x11, 0x10, 0x1B}),  # Ctrl+Shift+Esc (Gerenciador de Tarefas)
    frozenset({0x10, 0x2E}),  # Shift+Del (apaga sem Lixeira)
)

MSG_CANTO = (
    "Parei: o mouse está encostado no canto da tela (trava de segurança). Tire o mouse do "
    "canto e peça de novo."
)
MSG_OCUPADO = "Ainda estou terminando outra ação na tela. Peça de novo em um instante."
MSG_SEM_JANELA = "Não achei nenhuma janela aberta para mexer."
MSG_INDISPONIVEL = "O controle da tela só funciona no Windows, com o Jarvis instalado completo."


class BackendTela(Protocol):
    """O que as ferramentas precisam da tela (a classe real e ``TelaWindows``)."""

    def disponivel(self) -> bool: ...
    def janela_alvo(self) -> Janela | None: ...
    def janela_em(self, x: int, y: int) -> Janela | None: ...
    def e_do_jarvis(self, janela: Janela) -> bool: ...
    def janelas_com_titulo(self, trecho: str) -> list[Janela]: ...
    def ativar(self, janela: Janela) -> bool: ...
    def abrir_url(self, url: str) -> None: ...
    def procurar(self, janela: Janela, alvo: str) -> list[Elemento]: ...
    def campo_focado_e_senha(self) -> bool: ...
    def print_tela(self) -> Print: ...
    def ponto_da_fracao(self, fx: float, fy: float) -> tuple[int, int]: ...
    def cursor_no_canto(self) -> bool: ...
    def clicar(self, x: int, y: int, tipo: str = "simples") -> None: ...
    def digitar(self, texto: str, quebra_com_shift: bool = False) -> None: ...
    def teclas(self, codigos: list[int], vezes: int = 1) -> None: ...


def e_arriscado(*textos: str) -> bool:
    """True se algum texto tem palavra de acao arriscada (enviar, excluir, pagar...)."""
    return any(_RE_ARRISCADA.search(normalizar_texto(t)) for t in textos if t)


def interpretar_teclas(combo: str) -> list[int] | str:
    """Converte "ctrl+s" em codigos de tecla, ou devolve a frase de recusa."""
    partes = [p.strip() for p in re.split(r"\s*\+\s*", normalizar_texto(combo)) if p.strip()]
    partes = [p.replace(" ", "") for p in partes]
    if not partes or len(partes) > 4:
        return "Não entendi as teclas. Use, por exemplo: ctrl+s, enter, alt+tab."
    if any(p in {"win", "windows", "super", "meta", "cmd"} for p in partes):
        return "Não uso a tecla Windows (ela abre coisas do sistema)."
    *mods, principal = partes
    codigos: list[int] = []
    for mod in mods:
        if mod not in MODIFICADORES:
            return f"Tecla '{mod}' não pode ser combinada. Use ctrl, shift ou alt antes do +."
        codigos.append(MODIFICADORES[mod])
    if principal in MODIFICADORES:
        return "Falta a tecla principal (ex.: ctrl+s)."
    if principal not in TECLAS:
        return f"Não conheço a tecla '{principal}'."
    codigos.append(TECLAS[principal])
    if any(proibido <= set(codigos) for proibido in COMBOS_PROIBIDOS):
        return "Essa combinação de teclas é bloqueada por segurança."
    return codigos


def escolher_elemento(achados: list[Elemento]) -> Elemento | None:
    """Melhor candidato: nome exato > clicavel > o primeiro encontrado."""
    if not achados:
        return None
    return sorted(achados, key=lambda e: (not e.exato, not e.clicavel))[0]


class ControleTela:
    """Regras comuns (trava, janela proibida, confirmacao) usadas pela tela e pelo WhatsApp."""

    def __init__(
        self,
        backend: BackendTela,
        visao: Visao,
        confirm: Callable[[str, str], bool] | None = None,
        confirm_timeout_s: float | None = None,
    ) -> None:
        self.backend = backend
        self.visao = visao
        self._confirm = confirm
        self._confirm_timeout_s = confirm_timeout_s
        self.trava = threading.Lock()

    def confirmar(self, mensagem: str) -> bool:
        """Janela Sim/Nao: so o clique do senhor autoriza."""
        if self._confirm is not None:
            return self._confirm(CONFIRM_TITLE, mensagem)
        return windows.confirm_dialog(CONFIRM_TITLE, mensagem, timeout_s=self._confirm_timeout_s)

    def recusa_janela(self, janela: Janela | None) -> str | None:
        """Frase de recusa se a janela e proibida (ou do proprio Jarvis); None se pode."""
        if janela is None:
            return MSG_SEM_JANELA
        if self.backend.e_do_jarvis(janela):
            return "Essa é a minha própria janela; não clico nem digito nela."
        if janela.processo in PROCESSOS_PROIBIDOS:
            return (
                "Por segurança não mexo em terminal, PowerShell, Regedit nem Gerenciador de "
                "Tarefas."
            )
        return None

    def localizar(self, janela: Janela, alvo: str) -> tuple[int, int, str] | None:
        """(x, y, nome do que achou): primeiro pelo nome, depois olhando a tela."""
        elemento = escolher_elemento(self.backend.procurar(janela, alvo))
        if elemento is not None:
            logger.info("tela: achei pelo nome %r (%s)", elemento.nome, elemento.tipo)
            return elemento.x, elemento.y, elemento.nome
        ponto: PontoVisto | None = self.visao.localizar(self.backend.print_tela(), alvo)
        if ponto is None:
            return None
        x, y = self.backend.ponto_da_fracao(ponto.fx, ponto.fy)
        return x, y, ponto.descricao or alvo


class ScreenTools:
    """Acoes de tela expostas a IA (lista fechada em ``TOOL_NAMES``)."""

    TOOL_NAMES: ClassVar[tuple[str, ...]] = ("click_on_screen", "type_text", "press_keys")

    def __init__(self, controle: ControleTela) -> None:
        self._c = controle
        self._b = controle.backend

    def _com_trava(self, acao: Callable[[], str]) -> str:
        if not self._b.disponivel():
            return MSG_INDISPONIVEL
        if not self._c.trava.acquire(timeout=TRAVA_ESPERA_S):
            return MSG_OCUPADO
        try:
            if self._b.cursor_no_canto():
                logger.info("tela: trava do canto acionada")
                return MSG_CANTO
            return acao()
        finally:
            self._c.trava.release()

    def click_on_screen(self, alvo: str, tipo: str = "simples") -> str:
        """Clica num botao, link, menu, aba, icone ou campo do programa que esta aberto na
        frente. Use o texto que aparece na tela (ex.: "Salvar", "Arquivo", "Novo e-mail") ou
        uma descricao curta ("icone de lupa", "primeiro video da lista"). Cliques em Enviar,
        Excluir, Comprar, Pagar e parecidos abrem uma janela: avise o senhor para confirmar.

        Args:
            alvo: o que clicar, do jeito que aparece na tela.
            tipo: "simples" (padrao), "duplo" (abrir) ou "direito" (menu de contexto).
        """
        alvo = (alvo or "").strip()[:MAX_ALVO]
        tipo = tipo if tipo in {"simples", "duplo", "direito"} else "simples"
        if not limpar_alvo(alvo):
            return "Diga em que devo clicar."

        def clicar() -> str:
            janela = self._b.janela_alvo()
            recusa = self._c.recusa_janela(janela)
            if recusa or janela is None:
                return recusa or MSG_SEM_JANELA
            achado = self._c.localizar(janela, alvo)
            if achado is None:
                return f"Não encontrei '{alvo}' na tela."
            x, y, nome = achado
            no_ponto = self._b.janela_em(x, y)
            recusa = self._c.recusa_janela(no_ponto)
            if recusa:
                return recusa
            onde = (no_ponto or janela).titulo[:60]
            if e_arriscado(alvo, nome) and not self._c.confirmar(
                f"Clicar em '{nome}'?\n\nJanela: {onde}"
            ):
                logger.info("tela: clique recusado na janela de confirmacao: %r", nome)
                return f"O senhor NÃO autorizou o clique em '{nome}'. Não cliquei."
            if self._b.cursor_no_canto():
                return MSG_CANTO
            self._b.clicar(x, y, tipo)
            logger.info("tela: clique %s em %r (%s) em (%d, %d)", tipo, nome, onde, x, y)
            return f"Cliquei em '{nome}' ({onde})."

        return self._com_trava(clicar)

    def type_text(self, texto: str) -> str:
        """Digita um texto no campo que esta com o cursor, no programa da frente (como se
        fosse o teclado). Para escrever num campo especifico, clique nele antes com
        click_on_screen. Nunca digita em campo de senha.

        Args:
            texto: o que digitar (quebra de linha vira Enter).
        """
        texto = texto or ""
        if not texto.strip():
            return "Diga o que devo digitar."
        if len(texto) > MAX_TEXTO:
            return f"Texto grande demais para digitar (máximo {MAX_TEXTO} caracteres)."

        def digitar() -> str:
            janela = self._b.janela_alvo()
            recusa = self._c.recusa_janela(janela)
            if recusa or janela is None:
                return recusa or MSG_SEM_JANELA
            if not self._b.ativar(janela):
                return "Não consegui trazer a janela para a frente. Clique nela e peça de novo."
            if self._b.campo_focado_e_senha():
                return "Isso é um campo de senha: senha quem digita é o senhor."
            self._b.digitar(texto)
            logger.info("tela: digitei %d caracteres em %r", len(texto), janela.titulo[:60])
            return f"Digitei o texto em '{janela.titulo[:60]}'."

        return self._com_trava(digitar)

    def press_keys(self, teclas: str, vezes: int = 1) -> str:
        """Aperta uma tecla ou atalho no programa da frente, como "enter", "esc", "tab",
        "ctrl+s" (salvar), "ctrl+c", "ctrl+v", "alt+tab", "down" (seta para baixo), "f5".

        Args:
            teclas: tecla ou combinacao com + (ctrl, shift, alt + tecla).
            vezes: quantas vezes apertar (1 a 20).
        """
        codigos = interpretar_teclas(teclas or "")
        if isinstance(codigos, str):
            return codigos
        repeticoes = vezes if isinstance(vezes, int) and not isinstance(vezes, bool) else 1
        repeticoes = min(max(repeticoes, 1), MAX_REPETICOES)

        def apertar() -> str:
            janela = self._b.janela_alvo()
            recusa = self._c.recusa_janela(janela)
            if recusa or janela is None:
                return recusa or MSG_SEM_JANELA
            if not self._b.ativar(janela):
                return "Não consegui trazer a janela para a frente. Clique nela e peça de novo."
            self._b.teclas(codigos, repeticoes)
            logger.info("tela: teclas %r x%d em %r", teclas, repeticoes, janela.titulo[:60])
            vez = "" if repeticoes == 1 else f" {repeticoes} vezes"
            return f"Apertei {teclas}{vez} em '{janela.titulo[:60]}'."

        return self._com_trava(apertar)
