"""Extensão trvext para o G-Earth: acompanha quem está no quarto e avisa acenos."""

import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime

from g_python.gextension import Extension
from g_python.hmessage import Direction, HMessage
from g_python.hpacket import HPacket
from g_python.hparsers import HEntity, HEntityType

EXTENSION_INFO = {
    "title": "trvext",
    "description": "Extensão G-Earth",
    "version": "0.1",
    "author": "rafael",
}

#: Nome oficial do pacote {in:Expression} na versão atual do hotel. O nome
#: curto "Expression" não existe aqui, e interceptar por um nome desconhecido
#: não dá erro: o interceptador só nunca é chamado.
EXPRESSION_PACKET = 3209

#: Pacotes usados para acompanhar quem está no quarto. Um nome que não
#: existe neste hotel não dá erro: o interceptador só nunca é chamado.
#: Nesse caso troque pelo ID numérico, como em EXPRESSION_PACKET.
USERS_PACKET = 1245  # {in:Users}: alguém entrou (ou a lista inicial do quarto)
USER_REMOVE_PACKET = "UserRemove"  # {in:UserRemove}: alguém saiu (traz o índice no quarto)
ROOM_READY_PACKET = "RoomReady"  # {in:RoomReady}: entrou em outro quarto
USER_CHANGE_PACKET = "UserChange"  # {in:UserChange}: trocou visual, gênero ou motto
USER_UPDATE_PACKET = "UserUpdate"  # {in:UserUpdate}: posição/movimento dos usuários
WHISPER_PACKET = "Whisper"  # {in:Whisper}: sussurro mostrado só no seu cliente

#: Valor de y no pacote Expression que corresponde a acenar.
EXPRESSION_ACENO = 1

#: Texto que precisa estar no motto para o aceno ser avisado.
MOTTO_FILTRO = "DIC"


# --------------------------------------------------------------------------
# Log no terminal
# --------------------------------------------------------------------------

#: Cores ANSI por etiqueta de log. Desligadas quando a saída não é um
#: terminal (ex.: redirecionada para arquivo), para não sujar o texto.
_CORES = {
    "INFO": "\033[36m",  # ciano
    "ENTROU": "\033[32m",  # verde
    "SAIU": "\033[31m",  # vermelho
    "QUARTO": "\033[35m",  # magenta
    "EXPR": "\033[33m",  # amarelo
    "MOTTO": "\033[34m",  # azul
    "AVISO": "\033[91m",  # vermelho claro
}
_RESET = "\033[0m"
_USAR_COR = sys.stdout.isatty()


def log(etiqueta: str, mensagem: str) -> None:
    """Escreve uma linha no formato: HH:MM:SS [ETIQUETA] mensagem."""
    hora = datetime.now().strftime("%H:%M:%S")
    tag = f"[{etiqueta}]".ljust(9)
    if _USAR_COR:
        tag = f"{_CORES.get(etiqueta, '')}{tag}{_RESET}"
    print(f"{hora} {tag} {mensagem}", flush=True)


def utf8(texto: str) -> str:
    """Corrige o texto de um pacote: o g_python lê strings como iso-8859-1,
    mas o hotel manda UTF-8, e sem isso "olá" vira "olÃ¡"."""
    return texto.encode("iso-8859-1").decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# Modelo: usuários e quarto
# --------------------------------------------------------------------------


@dataclass
class Usuario:
    """Um jogador presente no quarto atual."""

    user_id: int
    nick: str
    motto: str
    #: Índice da entidade no quarto: é como UserRemove, UserChange,
    #: UserUpdate e Expression identificam a pessoa.
    indice: int
    x: int
    y: int

    def descrever(self) -> str:
        """Formata o usuário em uma linha: nick, id e motto."""
        motto_txt = f'"{self.motto}"' if self.motto else "(sem motto)"
        return f"{self.nick:<20} id={self.user_id:<10} motto={motto_txt}"


def regiao(x: int, y: int) -> str:
    """Diz de qual parte do quarto é o piso (x, y)."""
    # TODO(human): hoje não divide o quarto em partes.
    return "?"


class Quarto:
    """Os jogadores do quarto atual, acessíveis por índice no quarto."""

    def __init__(self) -> None:
        self._por_indice: dict[int, Usuario] = {}

    @property
    def usuarios(self) -> list[Usuario]:
        """Lista dos usuários presentes, na ordem em que entraram."""
        return list(self._por_indice.values())

    def __len__(self) -> int:
        return len(self._por_indice)

    def entrar(self, usuario: Usuario) -> None:
        """Adiciona o usuário. Se ele já estava (ex.: o quarto recarregou),
        a entrada antiga é trocada pela nova, sem duplicar."""
        for indice, existente in list(self._por_indice.items()):
            if existente.user_id == usuario.user_id:
                del self._por_indice[indice]
        self._por_indice[usuario.indice] = usuario

    def sair(self, indice: int) -> Usuario | None:
        """Remove e devolve o usuário daquele índice, se existir."""
        return self._por_indice.pop(indice, None)

    def por_indice(self, indice: int) -> Usuario | None:
        return self._por_indice.get(indice)

    def limpar(self) -> None:
        self._por_indice.clear()


#: Quarto em que você está agora.
quarto = Quarto()

#: Extensão conectada ao G-Earth, guardada em main() para que as funções
#: de aviso consigam enviar pacotes.
_ext: Extension | None = None


# --------------------------------------------------------------------------
# Janela do Habbo (Linux/X11, usa ss e wmctrl)
# --------------------------------------------------------------------------


def _pids_conectados_ao_g_earth() -> set[int]:
    """PIDs de clientes Habbo com conexão aberta para 127.0.0.1.

    O cliente interceptado conversa com o G-Earth na máquina local; um
    cliente aberto sem G-Earth conecta direto no servidor do hotel. É
    assim que se distingue qual das janelas do Habbo é a certa.
    """
    saida = subprocess.run(
        ["ss", "-tnpH", "state", "established"],
        capture_output=True, text=True, check=True,
    ).stdout
    pids = set()
    for linha in saida.splitlines():
        # Colunas: Recv-Q Send-Q Local Remoto users:(("Habbo",pid=123,fd=20))
        colunas = linha.split()
        if len(colunas) < 5 or not colunas[3].startswith("127.") or '"Habbo"' not in colunas[4]:
            continue
        pids.add(int(colunas[4].split("pid=")[1].split(",")[0]))
    return pids


def janela_do_habbo() -> str | None:
    """ID X11 da janela do cliente Habbo interceptado pelo G-Earth."""
    pids = _pids_conectados_ao_g_earth()
    saida = subprocess.run(
        ["wmctrl", "-lp"], capture_output=True, text=True, check=True
    ).stdout
    for linha in saida.splitlines():
        # Colunas: id_janela desktop pid máquina título...
        colunas = linha.split(maxsplit=3)
        if len(colunas) >= 3 and colunas[2].isdigit() and int(colunas[2]) in pids:
            return colunas[0]
    return None


def piscar_janela(id_janela: str) -> None:
    """Faz o ícone da janela piscar na barra de tarefas até ela ganhar foco.

    Tira e põe de novo a marca "pedindo atenção": se ela já estivesse
    ativa (de um aceno anterior), só pôr de novo não faria piscar.
    """
    for acao in ("remove", "add"):
        subprocess.run(
            ["wmctrl", "-i", "-r", id_janela, "-b", f"{acao},demands_attention"],
            check=True,
        )


def piscar_habbo() -> None:
    """Pisca a janela do Habbo interceptado. Erros viram aviso no log."""
    try:
        id_janela = janela_do_habbo()
        if id_janela is None:
            log("AVISO", "Janela do Habbo conectada ao G-Earth não encontrada")
            return
        piscar_janela(id_janela)
    except (OSError, subprocess.CalledProcessError) as erro:
        log("AVISO", f"Não foi possível piscar a janela do Habbo: {erro}")


# --------------------------------------------------------------------------
# Avisos
# --------------------------------------------------------------------------


def enviar_whisper(texto: str) -> None:
    """Mostra um sussurro no seu cliente (só você vê; nada vai ao servidor).

    {in:Whisper}{i:104}{s:texto}{i:0}{i:210}{i:0}{i:-1}{i:104}{i:-1}
    """
    if _ext is None:
        return
    _ext.send_to_client(HPacket(WHISPER_PACKET, 104, texto, 0, 210, 0, -1, 104, -1))


def avisar_aceno(usuario: Usuario) -> None:
    """Avisa que o usuário acenou: no terminal, por whisper e piscando a janela."""
    log(
        "EXPR",
        f"{usuario.nick} (id={usuario.user_id}) acenou de {regiao(usuario.x, usuario.y)} "
        f"(x={usuario.x}, y={usuario.y})",
    )
    enviar_whisper(f"{usuario.nick} acenou!")
    # Em outra thread: o pacote Expression fica parado até este
    # interceptador terminar, e chamar ss/wmctrl leva alguns milissegundos.
    threading.Thread(target=piscar_habbo, daemon=True).start()


# --------------------------------------------------------------------------
# Interceptadores de pacotes
# --------------------------------------------------------------------------


def deve_registrar(entity: HEntity) -> bool:
    """Só jogadores entram na lista; pets e bots ficam de fora."""
    return entity.entity_type == HEntityType.HABBO


def on_users(message: HMessage) -> None:
    """{in:Users}: adiciona na lista cada jogador que entrou no quarto."""
    for entity in HEntity.parse(message.packet):
        if not deve_registrar(entity):
            continue
        usuario = Usuario(
            user_id=entity.id,
            nick=utf8(entity.name),
            motto=utf8(entity.motto),
            indice=entity.index,
            x=entity.tile.x,
            y=entity.tile.y,
        )
        quarto.entrar(usuario)
        log("ENTROU", f"{usuario.descrever()}  | {len(quarto)} no quarto")


def on_user_remove(message: HMessage) -> None:
    """{in:UserRemove}: remove da lista o usuário que saiu do quarto.

    O pacote traz só o índice da entidade no quarto, como string.
    """
    usuario = quarto.sair(int(message.packet.read_string()))
    if usuario is not None:
        log("SAIU", f"{usuario.descrever()}  | {len(quarto)} no quarto")


def on_user_change(message: HMessage) -> None:
    """{in:UserChange}: {i:índice}{s:visual}{s:gênero}{s:motto}{i:pontos}.

    O pacote chega a cada mudança de visual também, então só registra
    quando o motto é diferente do que está na lista.
    """
    indice, _visual, _genero, motto = message.packet.read("isss")
    usuario = quarto.por_indice(indice)
    if usuario is None:
        return
    novo = utf8(motto)
    if novo == usuario.motto:
        return
    antigo, usuario.motto = usuario.motto, novo
    log("MOTTO", f'{usuario.nick} (id={usuario.user_id}): "{antigo}" -> "{novo}"')


#: Limites de sanidade para o UserUpdate. Se o formato do pacote neste hotel
#: for diferente do esperado, a leitura devolve números sem sentido; esses
#: limites detectam isso em vez de gravar posições erradas.
_MAX_ATUALIZACOES = 500
_MAX_COORD = 512
_aviso_user_update_dado = False


def on_user_update(message: HMessage) -> None:
    """{in:UserUpdate}: atualiza a posição dos jogadores.

    Formato padrão do Habbo, repetido {i:quantidade} vezes:
    {i:índice}{i:x}{i:y}{s:z}{i:cabeça}{i:corpo}{s:ação}

    Diferente do parser do g_python, não converte a direção em enum (era
    isso que quebrava) e confere se os números fazem sentido.
    """
    global _aviso_user_update_dado
    packet = message.packet
    try:
        quantidade = packet.read_int()
        if not 0 <= quantidade <= _MAX_ATUALIZACOES:
            raise ValueError(f"quantidade={quantidade}")
        novas = []
        for _ in range(quantidade):
            indice, x, y, _z, _cabeca, _corpo, _acao = packet.read("iiisiis")
            if not (0 <= x <= _MAX_COORD and 0 <= y <= _MAX_COORD):
                raise ValueError(f"x={x}, y={y}")
            novas.append((indice, x, y))
    except (ValueError, IndexError, UnicodeDecodeError) as erro:
        if not _aviso_user_update_dado:
            _aviso_user_update_dado = True
            log("AVISO", f"UserUpdate em formato inesperado ({erro}); posições não serão atualizadas")
        return

    # Só aplica depois de ler o pacote inteiro sem erro.
    for indice, x, y in novas:
        usuario = quarto.por_indice(indice)
        if usuario is not None:
            usuario.x, usuario.y = x, y


def on_room_changed(_message: HMessage) -> None:
    """Ao trocar de quarto, ninguém do quarto anterior continua presente."""
    quarto.limpar()
    log("QUARTO", "Entrou em um novo quarto; lista de usuários zerada")


def on_expression(message: HMessage) -> None:
    """{in:Expression}: {i:índice no quarto}{i:tipo}.

    Só avisa o aceno de quem tem MOTTO_FILTRO no motto.
    """
    indice, tipo = message.packet.read("ii")
    if tipo != EXPRESSION_ACENO:
        return
    # Quem não está na lista (pet, bot, ou alguém que já estava no quarto
    # antes de a extensão iniciar) não tem motto conhecido: é ignorado.
    usuario = quarto.por_indice(indice)
    if usuario is None or MOTTO_FILTRO not in usuario.motto:
        return
    avisar_aceno(usuario)


def main() -> None:
    """Cria a extensão, registra os eventos de conexão e conecta ao G-Earth."""
    global _ext
    ext = Extension(EXTENSION_INFO, sys.argv)
    _ext = ext

    ext.on_event("init", lambda: log("INFO", "Inicializada pelo G-Earth"))
    ext.on_event(
        "connection_start",
        lambda: log("INFO", f"Conectado ao jogo: {ext.connection_info}"),
    )
    ext.on_event("connection_end", lambda: log("INFO", "Desconectado do jogo"))

    # Registrados antes de ext.start() para não perder nenhum pacote.
    ext.intercept(Direction.TO_CLIENT, on_expression, EXPRESSION_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_users, USERS_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_user_remove, USER_REMOVE_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_user_change, USER_CHANGE_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_user_update, USER_UPDATE_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_room_changed, ROOM_READY_PACKET)

    ext.start()


if __name__ == "__main__":
    main()
