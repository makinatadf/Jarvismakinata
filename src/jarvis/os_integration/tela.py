"""Controle da tela no Windows: achar janelas e botoes, tirar print, clicar e digitar.

Este modulo so EXECUTA: nao decide nada. As regras (permissao, confirmacao, programas
proibidos, trava do canto da tela) ficam em ``tools/screen_tools.py`` e
``tools/whatsapp_tools.py``, que recebem esta classe e podem trocar por uma falsa nos testes.

Pecas usadas:
- ``uiautomation`` (UI Automation do Windows): le o nome dos botoes, menus e campos.
- ``Pillow`` (ImageGrab): tira o print da tela.
- ``ctypes`` + ``SendInput``: move o mouse, clica e digita como se fosse o teclado.
"""

from __future__ import annotations

import ctypes
import io
import logging
import os
import re
import time
import unicodedata
from ctypes import wintypes
from dataclasses import dataclass

from jarvis.os_integration.windows import IS_WINDOWS

logger = logging.getLogger(__name__)

# Tipos de controle que normalmente sao clicaveis (ganham preferencia na busca por nome).
CLICAVEIS = frozenset(
    {
        "ButtonControl",
        "SplitButtonControl",
        "MenuItemControl",
        "HyperlinkControl",
        "TabItemControl",
        "ListItemControl",
        "TreeItemControl",
        "CheckBoxControl",
        "RadioButtonControl",
        "ComboBoxControl",
        "EditControl",
    }
)
# Janelas do proprio Windows que nao sao "programas" (area de trabalho e barra de tarefas).
_CLASSES_IGNORADAS = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})
# Palavras que a IA costuma colocar antes do nome do botao ("o botao Salvar").
_PREFIXOS = re.compile(
    r"^(?:(?:o|a|os|as|no|na|em|botao|botoes|aba|menu|link|icone|opcao|item|campo|tecla)\s+)+"
)

TEMPO_BUSCA_S = 4.0
MAX_NOS_BUSCA = 5000
LARGURA_MAX_PRINT = 1920
MARGEM_CANTO_PX = 4


@dataclass(frozen=True)
class Janela:
    """Janela de um programa aberto."""

    hwnd: int
    titulo: str
    processo: str  # executavel em minusculas, ex.: "notepad.exe"


@dataclass(frozen=True)
class Elemento:
    """Botao, menu ou campo achado pelo nome (coordenadas em pixels da tela)."""

    nome: str
    tipo: str
    x: int
    y: int
    exato: bool
    clicavel: bool


@dataclass(frozen=True)
class Print:
    """Print da tela inteira (JPEG), pronto para mandar para a IA."""

    imagem: bytes
    largura: int
    altura: int


def normalizar_texto(texto: str) -> str:
    """Texto para comparar nomes: sem acento, minusculo, sem '&' de atalho e sem pontuacao."""
    sem_acento = unicodedata.normalize("NFKD", str(texto))
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    limpo = re.sub(r"[&\"'“”‘’…:.!?()\[\]]", " ", sem_acento.casefold())
    return re.sub(r"\s+", " ", limpo).strip()


def limpar_alvo(alvo: str) -> str:
    """Nome normalizado sem as palavras de enfeite ("o botao", "a aba"...)."""
    return _PREFIXOS.sub("", normalizar_texto(alvo)).strip()


# ---------------------------------------------------------------- SendInput (ctypes)
_ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    )


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    )


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = (("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD))


class _UNIAO(ctypes.Union):
    _fields_ = (("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT))


class _INPUT(ctypes.Structure):
    _fields_ = (("type", wintypes.DWORD), ("u", _UNIAO))


_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_MOUSE_LEFT = (0x0002, 0x0004)
_MOUSE_RIGHT = (0x0008, 0x0010)

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_RETURN = 0x0D
VK_TAB = 0x09
# Teclas que precisam do bit "extended" para funcionar direito.
_TECLAS_ESTENDIDAS = frozenset({0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E})


def _tecla(vk: int, solta: bool = False) -> _INPUT:
    flags = _KEYEVENTF_KEYUP if solta else 0
    if vk in _TECLAS_ESTENDIDAS:
        flags |= _KEYEVENTF_EXTENDEDKEY
    entrada = _INPUT(type=_INPUT_KEYBOARD)
    entrada.u.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
    return entrada


def _caractere(unidade: int, solta: bool = False) -> _INPUT:
    flags = _KEYEVENTF_UNICODE | (_KEYEVENTF_KEYUP if solta else 0)
    entrada = _INPUT(type=_INPUT_KEYBOARD)
    entrada.u.ki = _KEYBDINPUT(wVk=0, wScan=unidade, dwFlags=flags, time=0, dwExtraInfo=0)
    return entrada


def _mouse(flags: int) -> _INPUT:
    entrada = _INPUT(type=_INPUT_MOUSE)
    entrada.u.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
    return entrada


def entradas_de_texto(texto: str, quebra_com_shift: bool = False) -> list[_INPUT]:
    """Converte texto em teclas (Unicode). Quebra de linha vira Enter (ou Shift+Enter)."""
    entradas: list[_INPUT] = []
    for ch in texto:
        if ch == "\r":
            continue
        if ch == "\n":
            if quebra_com_shift:
                entradas.append(_tecla(VK_SHIFT))
            entradas += [_tecla(VK_RETURN), _tecla(VK_RETURN, solta=True)]
            if quebra_com_shift:
                entradas.append(_tecla(VK_SHIFT, solta=True))
            continue
        if ch == "\t":
            entradas += [_tecla(VK_TAB), _tecla(VK_TAB, solta=True)]
            continue
        dados = ch.encode("utf-16-le")
        for i in range(0, len(dados), 2):
            unidade = int.from_bytes(dados[i : i + 2], "little")
            entradas += [_caractere(unidade), _caractere(unidade, solta=True)]
    return entradas


class TelaIndisponivel(RuntimeError):
    """O controle da tela so funciona no Windows (ou faltou instalar uma biblioteca)."""


class TelaWindows:
    """Implementacao real (Windows). Cada metodo e curto e nao decide nada."""

    def __init__(self) -> None:
        self._api_pronta = False

    # ------------------------------------------------------------ preparacao
    def _api(self) -> tuple[object, object]:
        if not IS_WINDOWS:
            raise TelaIndisponivel("O controle da tela só funciona no Windows.")
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        if not self._api_pronta:
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.WindowFromPoint.argtypes = (wintypes.POINT,)
            user32.WindowFromPoint.restype = wintypes.HWND
            user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
            user32.GetAncestor.restype = wintypes.HWND
            user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int)
            user32.SendInput.restype = wintypes.UINT
            user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
            user32.GetWindowLongW.restype = ctypes.c_long
            kernel32.OpenProcess.restype = wintypes.HANDLE
            # Pixels reais em telas com zoom (125%, 150%): o print e o clique usam a mesma escala.
            try:
                user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:  # noqa: BLE001 - Windows antigo ou ja configurado
                pass
            self._api_pronta = True
        return user32, kernel32

    @staticmethod
    def disponivel() -> bool:
        """True se da para controlar a tela (Windows + bibliotecas instaladas)."""
        if not IS_WINDOWS:
            return False
        try:
            import uiautomation  # noqa: F401
            from PIL import ImageGrab  # noqa: F401
        except ImportError:
            return False
        return True

    # ------------------------------------------------------------ janelas
    def _processo(self, hwnd: int) -> tuple[int, str]:
        user32, kernel32 = self._api()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return pid.value, ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            tamanho = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(tamanho)):
                return pid.value, os.path.basename(buf.value).lower()
            return pid.value, ""
        finally:
            kernel32.CloseHandle(handle)

    def _titulo(self, hwnd: int) -> str:
        user32, _ = self._api()
        tamanho = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        buf = ctypes.create_unicode_buffer(tamanho + 1)
        user32.GetWindowTextW(wintypes.HWND(hwnd), buf, tamanho + 1)
        return buf.value

    def _classe(self, hwnd: int) -> str:
        user32, _ = self._api()
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
        return buf.value

    def _escondida(self, hwnd: int) -> bool:
        """Janelas "fantasma" de apps da Loja ficam visiveis mas escondidas (cloaked)."""
        valor = ctypes.c_int(0)
        try:
            dwm = ctypes.WinDLL("dwmapi")  # type: ignore[attr-defined]
            dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(valor), 4)
        except Exception:  # noqa: BLE001
            return False
        return valor.value != 0

    def _janela_valida(self, hwnd: int) -> bool:
        user32, _ = self._api()
        h = wintypes.HWND(hwnd)
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return False
        if user32.GetWindowTextLengthW(h) <= 0:
            return False
        if user32.GetWindowLongW(h, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return False
        if self._classe(hwnd) in _CLASSES_IGNORADAS or self._escondida(hwnd):
            return False
        pid, _ = self._processo(hwnd)
        return pid != os.getpid()

    def _janela(self, hwnd: int) -> Janela:
        return Janela(int(hwnd), self._titulo(hwnd), self._processo(hwnd)[1])

    def _todas(self) -> list[int]:
        user32, _ = self._api()
        hwnds: list[int] = []
        prototipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def guardar(hwnd: int, _param: int) -> bool:
            hwnds.append(int(hwnd or 0))
            return True

        user32.EnumWindows(prototipo(guardar), 0)  # ordem: da janela da frente para tras
        return [h for h in hwnds if h]

    def janela_alvo(self) -> Janela | None:
        """Janela onde o senhor esta trabalhando (a da frente, pulando a do proprio Jarvis)."""
        user32, _ = self._api()
        frente = user32.GetForegroundWindow()
        if frente and self._janela_valida(int(frente)):
            return self._janela(int(frente))
        for hwnd in self._todas():
            if self._janela_valida(hwnd):
                return self._janela(hwnd)
        return None

    def janela_em(self, x: int, y: int) -> Janela | None:
        """Janela (de nivel mais alto) que esta no ponto (x, y) da tela."""
        user32, _ = self._api()
        hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
        if not hwnd:
            return None
        raiz = user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
        return self._janela(int(raiz))

    def e_do_jarvis(self, janela: Janela) -> bool:
        """True se a janela pertence ao proprio Jarvis."""
        return self._processo(janela.hwnd)[0] == os.getpid()

    def janelas_com_titulo(self, trecho: str) -> list[Janela]:
        """Janelas abertas cujo titulo contem ``trecho`` (sem acento, sem maiusculas)."""
        alvo = normalizar_texto(trecho)
        return [
            self._janela(h)
            for h in self._todas()
            if self._janela_valida(h) and alvo in normalizar_texto(self._titulo(h))
        ]

    def ativar(self, janela: Janela) -> bool:
        """Traz a janela para a frente. True se ela ficou na frente."""
        user32, _ = self._api()
        h = wintypes.HWND(janela.hwnd)
        if user32.GetForegroundWindow() == janela.hwnd:
            return True
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)  # SW_RESTORE
        # Truque conhecido: um "Alt" solto libera o Windows para trocar a janela da frente.
        self._enviar([_tecla(VK_MENU), _tecla(VK_MENU, solta=True)])
        user32.SetForegroundWindow(h)
        time.sleep(0.25)
        return user32.GetForegroundWindow() == janela.hwnd

    def abrir_url(self, url: str) -> None:
        """Abre o endereco no navegador padrao."""
        if not IS_WINDOWS:
            raise TelaIndisponivel("Só funciona no Windows.")
        os.startfile(url)  # type: ignore[attr-defined]

    # ------------------------------------------------------------ busca por nome
    def procurar(self, janela: Janela, alvo: str) -> list[Elemento]:
        """Botoes, menus e campos da janela com esse nome (exato ou contendo o texto)."""
        import uiautomation as auto

        alvo_n = limpar_alvo(alvo)
        if not alvo_n:
            return []
        achados: list[Elemento] = []
        with auto.UIAutomationInitializerInThread():
            raiz = auto.ControlFromHandle(janela.hwnd)
            if raiz is None:
                return []
            fim = time.monotonic() + TEMPO_BUSCA_S
            for contagem, (ctrl, _nivel) in enumerate(
                auto.WalkControl(raiz, includeTop=False, maxDepth=40)
            ):
                if contagem >= MAX_NOS_BUSCA or time.monotonic() > fim:
                    break
                try:
                    nome = ctrl.Name or ""
                    if not nome:
                        continue
                    nome_n = normalizar_texto(nome)
                    exato = nome_n == alvo_n
                    if not exato and not (len(alvo_n) >= 3 and alvo_n in nome_n):
                        continue
                    if ctrl.IsOffscreen or not ctrl.IsEnabled:
                        continue
                    r = ctrl.BoundingRectangle
                    if r.width() <= 0 or r.height() <= 0:
                        continue
                    tipo = ctrl.ControlTypeName
                    achados.append(
                        Elemento(nome, tipo, r.xcenter(), r.ycenter(), exato, tipo in CLICAVEIS)
                    )
                except Exception:  # noqa: BLE001 - elemento sumiu no meio da leitura
                    continue
        return achados

    def campo_focado_e_senha(self) -> bool:
        """True se o campo com o cursor de texto e um campo de senha."""
        import uiautomation as auto

        try:
            with auto.UIAutomationInitializerInThread():
                ctrl = auto.GetFocusedControl()
                return bool(ctrl is not None and ctrl.IsPassword)
        except Exception:  # noqa: BLE001
            logger.debug("nao consegui ler o campo focado", exc_info=True)
            return False

    # ------------------------------------------------------------ print e posicao
    def _tela_virtual(self) -> tuple[int, int, int, int]:
        user32, _ = self._api()
        return (
            user32.GetSystemMetrics(76),  # SM_XVIRTUALSCREEN
            user32.GetSystemMetrics(77),
            max(1, user32.GetSystemMetrics(78)),
            max(1, user32.GetSystemMetrics(79)),
        )

    def print_tela(self) -> Print:
        """Print de todas as telas juntas, reduzido para no maximo 1920 px de largura."""
        self._api()
        from PIL import ImageGrab

        imagem = ImageGrab.grab(all_screens=True).convert("RGB")
        largura, altura = imagem.size
        if largura > LARGURA_MAX_PRINT:
            imagem.thumbnail((LARGURA_MAX_PRINT, max(1, altura * LARGURA_MAX_PRINT // largura)))
        buf = io.BytesIO()
        imagem.save(buf, "JPEG", quality=80)
        return Print(buf.getvalue(), imagem.size[0], imagem.size[1])

    def ponto_da_fracao(self, fx: float, fy: float) -> tuple[int, int]:
        """Converte uma posicao relativa (0 a 1) do print em pixels da tela."""
        x0, y0, largura, altura = self._tela_virtual()
        fx = min(max(fx, 0.0), 1.0)
        fy = min(max(fy, 0.0), 1.0)
        return x0 + round(fx * (largura - 1)), y0 + round(fy * (altura - 1))

    def cursor_no_canto(self) -> bool:
        """Trava de seguranca: True se o mouse esta encostado num canto da tela."""
        user32, _ = self._api()
        ponto = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(ponto))
        x0, y0, largura, altura = self._tela_virtual()
        m = MARGEM_CANTO_PX
        perto_x = ponto.x <= x0 + m or ponto.x >= x0 + largura - 1 - m
        perto_y = ponto.y <= y0 + m or ponto.y >= y0 + altura - 1 - m
        return perto_x and perto_y

    # ------------------------------------------------------------ mouse e teclado
    def _enviar(self, entradas: list[_INPUT]) -> None:
        user32, _ = self._api()
        for inicio in range(0, len(entradas), 200):
            lote = entradas[inicio : inicio + 200]
            vetor = (_INPUT * len(lote))(*lote)
            enviados = user32.SendInput(len(lote), vetor, ctypes.sizeof(_INPUT))
            if enviados != len(lote):
                raise OSError(
                    "O Windows bloqueou o mouse/teclado (talvez uma janela de administrador "
                    "esteja na frente)."
                )
            if len(entradas) > 200:
                time.sleep(0.02)

    def clicar(self, x: int, y: int, tipo: str = "simples") -> None:
        """Move o mouse ate (x, y) e clica. ``tipo``: simples, duplo ou direito."""
        user32, _ = self._api()
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        desce, sobe = _MOUSE_RIGHT if tipo == "direito" else _MOUSE_LEFT
        for _ in range(2 if tipo == "duplo" else 1):
            self._enviar([_mouse(desce), _mouse(sobe)])
            time.sleep(0.06)

    def digitar(self, texto: str, quebra_com_shift: bool = False) -> None:
        """Digita o texto no campo que esta com o cursor."""
        self._enviar(entradas_de_texto(texto, quebra_com_shift))

    def teclas(self, codigos: list[int], vezes: int = 1) -> None:
        """Aperta uma combinacao (modificadores primeiro, ex.: Ctrl+S) ``vezes`` vezes."""
        if not codigos:
            return
        *modificadores, principal = codigos
        for _ in range(max(1, vezes)):
            entradas = [_tecla(m) for m in modificadores]
            entradas += [_tecla(principal), _tecla(principal, solta=True)]
            entradas += [_tecla(m, solta=True) for m in reversed(modificadores)]
            self._enviar(entradas)
            time.sleep(0.04)
