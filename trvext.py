"""Extensão trvext para o G-Earth: acompanha quem está no quarto e avisa acenos."""

import subprocess
import sys
import threading
import time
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
WHISPER_PACKET = "Whisper"  # {in:Whisper}: sussurro recebido (ou mostrado só no seu cliente)
WHISPER_OUT_PACKET = "Whisper"  # {out:Whisper}: sussurro que você envia
CHAT_PACKET = "Chat"  # {in:Chat}: alguém falou no quarto
SHOUT_PACKET = "Shout"  # {in:Shout}: alguém gritou no quarto
CHAT_OUT_PACKET = "Chat"  # {out:Chat}: você falou
SHOUT_OUT_PACKET = "Shout"  # {out:Shout}: você gritou
START_TYPING_PACKET = "StartTyping"  # {out:StartTyping}: você começou a digitar
CANCEL_TYPING_PACKET = "CancelTyping"  # {out:CancelTyping}: você parou de digitar
USER_OBJECT_PACKET = "UserObject"  # {in:UserObject}: seus dados, enviados no login

#: Valor de y no pacote Expression que corresponde a acenar.
EXPRESSION_ACENO = 1

#: Texto que precisa estar no motto para o aceno ser avisado.
MOTTO_FILTRO = "DIC"

#: Som tocado junto com o piscar da janela. None desliga o som.
SOM_ALERTA: str | None = "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga"

#: Segundos de pausa entre um toque e outro, enquanto a janela do Habbo
#: não for aberta.
INTERVALO_SOM = 0.5

#: Avisos que podem ser ligados e desligados por comando no chat.
#: Todos começam ligados.
avisos_ativos = {
    "aceno": True,  # alguém com MOTTO_FILTRO acenou
    "sussurro": True,  # alguém sussurrou com você
    "fala": True,  # alguém falou DISTANCIA_ATRAS blocos atrás de você
}

#: Comando digitado no chat -> aviso que ele liga/desliga.
COMANDOS = {f":{nome}": nome for nome in avisos_ativos}

#: Comando que mostra o estado de todos os avisos.
COMANDO_STATUS = ":status"

#: Quando True, os outros não veem o balão de "digitando..." sobre você.
BLOQUEAR_DIGITANDO = True

#: Quando True, toda fala normal que você envia vira grito.
FORCAR_SHOUT = True

#: Falas que começam com isto são comandos (ex.: ":sit") e seguem como
#: fala normal: o hotel pode não reconhecer comandos enviados como grito.
PREFIXO_COMANDO = ":"

#: A quantos blocos atrás de você uma fala dispara o aviso.
DISTANCIA_ATRAS = 2

#: Direção do corpo no Habbo (0 a 7) -> passo (dx, dy) de um bloco para a
#: frente. 0 = norte (y diminui), 2 = leste (x aumenta), e assim por diante
#: no sentido horário, com as diagonais nos ímpares.
PASSO_POR_DIRECAO = {
    0: (0, -1),
    1: (1, -1),
    2: (1, 0),
    3: (1, 1),
    4: (0, 1),
    5: (-1, 1),
    6: (-1, 0),
    7: (-1, -1),
}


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
    "WHISPER": "\033[95m",  # rosa
    "ATRAS": "\033[93m",  # amarelo claro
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
    #: Direção do corpo (0 a 7, ver PASSO_POR_DIRECAO). None até chegar o
    #: primeiro UserUpdate com a pessoa.
    direcao: int | None = None

    def descrever(self) -> str:
        """Formata o usuário em uma linha: nick, id e motto."""
        motto_txt = f'"{self.motto}"' if self.motto else "(sem motto)"
        return f"{self.nick:<20} id={self.user_id:<10} motto={motto_txt}"


def regiao(x: int, y: int) -> str:
    """Diz de qual parte do quarto é o piso (x, y)."""
    # TODO(human): hoje não divide o quarto em partes.
    return "?"


def atras_de(eu: Usuario, outro: Usuario, distancia: int = DISTANCIA_ATRAS) -> bool:
    """True se outro está exatamente `distancia` blocos atrás de eu, na
    direção oposta à que eu está virado."""
    if eu.direcao is None:
        return False
    dx, dy = PASSO_POR_DIRECAO[eu.direcao]
    return (outro.x, outro.y) == (eu.x - dx * distancia, eu.y - dy * distancia)


class Quarto:
    """Os jogadores do quarto atual, acessíveis por índice no quarto."""

    def __init__(self) -> None:
        self._por_indice: dict[int, Usuario] = {}
        #: Seu user_id. Vale para a sessão inteira, não só para este
        #: quarto, por isso limpar() não o apaga.
        self.meu_id: int | None = None

    def eu(self) -> Usuario | None:
        """Você, se já se sabe quem é e você está na lista deste quarto."""
        if self.meu_id is None:
            return None
        for usuario in self._por_indice.values():
            if usuario.user_id == self.meu_id:
                return usuario
        return None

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


def janela_em_foco(id_janela: str) -> bool:
    """True se a janela é a ativa agora (a que você está usando).

    wmctrl escreve o ID com zeros à esquerda (0x06000003) e xprop sem
    (0x6000003), por isso a comparação é numérica.
    """
    saida = subprocess.run(
        ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
        capture_output=True, text=True, check=True,
    ).stdout
    # Formato: _NET_ACTIVE_WINDOW(WINDOW): window id # 0x520157a
    return int(saida.rsplit("#", 1)[-1].strip(), 16) == int(id_janela, 16)


def piscar_habbo() -> str | None:
    """Pisca a janela do Habbo interceptado e devolve o ID dela.

    Erros viram aviso no log e o retorno é None.
    """
    try:
        id_janela = janela_do_habbo()
        if id_janela is None:
            log("AVISO", "Janela do Habbo conectada ao G-Earth não encontrada")
            return None
        piscar_janela(id_janela)
        return id_janela
    except (OSError, subprocess.CalledProcessError) as erro:
        log("AVISO", f"Não foi possível piscar a janela do Habbo: {erro}")
        return None


def tocar_som(arquivo: str) -> bool:
    """Toca um arquivo de som pelo servidor de áudio da sessão (paplay).

    Espera o som terminar. Devolve False se não conseguiu tocar.
    """
    try:
        subprocess.run(["paplay", arquivo], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError) as erro:
        log("AVISO", f"Não foi possível tocar o som: {erro}")
        return False


def _deve_continuar_tocando(id_janela: str | None) -> bool:
    """Continua enquanto a janela do Habbo existir e não estiver em foco.

    Para também se não der para saber (erro no xprop, janela fechada ou
    cliente desconectado do G-Earth), para nunca tocar sem fim.
    """
    if id_janela is None:
        return False
    try:
        return janela_do_habbo() == id_janela and not janela_em_foco(id_janela)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return False


#: Garante um só alarme tocando por vez: avisos que chegam enquanto ele
#: toca só fazem a janela piscar de novo.
_alarme_tocando = threading.Lock()


def _alertar() -> None:
    id_janela = piscar_habbo()
    if SOM_ALERTA is None or not _alarme_tocando.acquire(blocking=False):
        return
    try:
        # Toca ao menos uma vez, mesmo com a janela já aberta.
        while tocar_som(SOM_ALERTA) and _deve_continuar_tocando(id_janela):
            time.sleep(INTERVALO_SOM)
    finally:
        _alarme_tocando.release()


def alertar() -> None:
    """Pisca a janela do Habbo e toca o som de alerta até ela ser aberta.

    Roda em outra thread: os interceptadores seguram o pacote até
    terminar, e ss/wmctrl/paplay levam de milissegundos a segundos.
    """
    threading.Thread(target=_alertar, daemon=True).start()


# --------------------------------------------------------------------------
# Avisos
# --------------------------------------------------------------------------


class TextosPendentes:
    """Textos que você (ou a extensão) acabou de enviar, à espera da cópia
    que o servidor devolve. Cada texto é consumido na primeira chegada.

    É assim que se reconhece um pacote {in:...} como sendo seu: o hotel
    devolve suas falas e sussurros com o mesmo texto.
    """

    def __init__(self, limite: int = 50) -> None:
        self._textos: list[str] = []
        self._lock = threading.Lock()  # interceptadores rodam em threads
        self._limite = limite

    def adicionar(self, texto: str) -> None:
        with self._lock:
            self._textos.append(texto)
            del self._textos[: -self._limite]  # não cresce sem limite

    def consumir(self, texto: str) -> bool:
        """True (e esquece o texto) se ele estava pendente."""
        with self._lock:
            if texto in self._textos:
                self._textos.remove(texto)
                return True
            return False


#: Sussurros que não devem disparar o aviso: os que esta extensão mostra
#: (aviso de aceno) e os que você mesmo enviou.
_whispers_meus = TextosPendentes()

#: Falas e gritos que você enviou; a cópia revela seu índice no quarto.
_falas_minhas = TextosPendentes()


def enviar_whisper(texto: str) -> None:
    """Mostra um sussurro no seu cliente (só você vê; nada vai ao servidor).

    {in:Whisper}{i:104}{s:texto}{i:0}{i:210}{i:0}{i:-1}{i:104}{i:-1}
    """
    if _ext is None:
        return
    _whispers_meus.adicionar(texto)
    _ext.send_to_client(HPacket(WHISPER_PACKET, 104, texto, 0, 210, 0, -1, 104, -1))


def avisar_aceno(usuario: Usuario | None, indice: int) -> None:
    """Avisa que alguém acenou: terminal, whisper, janela piscando e som.

    usuario é None quando quem acenou não está na lista (ex.: já estava no
    quarto antes de a extensão iniciar); aí o aviso no jogo é genérico.
    """
    if not avisos_ativos["aceno"]:
        return
    if usuario is None:
        log("EXPR", f"Alguém acenou (índice={indice}, fora da lista)")
        enviar_whisper("Alguém acenou.")
    else:
        log(
            "EXPR",
            f"{usuario.nick} (id={usuario.user_id}) acenou de {regiao(usuario.x, usuario.y)} "
            f"(x={usuario.x}, y={usuario.y})",
        )
        enviar_whisper(f"{usuario.nick} acenou!")
    alertar()


def avisar_fala_atras(usuario: Usuario, texto: str) -> None:
    """Avisa que alguém falou atrás de você: terminal, whisper, janela e som."""
    if not avisos_ativos["fala"]:
        return
    log("ATRAS", f'{usuario.nick} (id={usuario.user_id}) falou atrás de você: "{texto}"')
    enviar_whisper(f"{usuario.nick} falou atrás de você!")
    alertar()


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
    """{in:UserUpdate}: atualiza a posição e a direção dos jogadores.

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
            indice, x, y, _z, _cabeca, corpo, _acao = packet.read("iiisiis")
            if not (0 <= x <= _MAX_COORD and 0 <= y <= _MAX_COORD):
                raise ValueError(f"x={x}, y={y}")
            if corpo not in PASSO_POR_DIRECAO:
                raise ValueError(f"direção={corpo}")
            novas.append((indice, x, y, corpo))
    except (ValueError, IndexError, UnicodeDecodeError) as erro:
        if not _aviso_user_update_dado:
            _aviso_user_update_dado = True
            log("AVISO", f"UserUpdate em formato inesperado ({erro}); posições não serão atualizadas")
        return

    # Só aplica depois de ler o pacote inteiro sem erro.
    for indice, x, y, corpo in novas:
        usuario = quarto.por_indice(indice)
        if usuario is not None:
            usuario.x, usuario.y, usuario.direcao = x, y, corpo


def on_room_changed(_message: HMessage) -> None:
    """Ao trocar de quarto, ninguém do quarto anterior continua presente."""
    quarto.limpar()
    log("QUARTO", "Entrou em um novo quarto; lista de usuários zerada")


def on_whisper_enviado(message: HMessage) -> None:
    """{out:Whisper}: {s:"destinatário mensagem"}{i:balão}.

    Comandos da extensão (ex.: sussurrar ":status" para alguém) são
    executados e bloqueados: o destinatário não recebe nada. As demais
    mensagens são guardadas para reconhecer a cópia que o servidor devolve.
    """
    _destinatario, _, mensagem = utf8(message.packet.read_string()).partition(" ")
    if executar_comando(mensagem):
        message.is_blocked = True
        return
    _whispers_meus.adicionar(mensagem)


def on_whisper(message: HMessage) -> None:
    """{in:Whisper}: {i:índice de quem falou}{s:texto}{i:gesto}{i:balão}...

    Alerta para sussurros de outros jogadores e de fontes desconhecidas
    (índice que não está na lista). Só não alerta quando o índice é o seu,
    como nos wireds que sussurram para você: esses aparecem só no
    terminal, sem som nem janela piscando.
    """
    indice, texto = message.packet.read("is")
    texto = utf8(texto)
    if _whispers_meus.consumir(texto) or not avisos_ativos["sussurro"]:
        return
    usuario = quarto.por_indice(indice)
    if usuario is not None and usuario is quarto.eu():
        log("WHISPER", f'(ignorado, veio do seu próprio índice): "{texto}"')
        return
    quem = f"{usuario.nick} (id={usuario.user_id})" if usuario else f"(fonte desconhecida, índice={indice})"
    log("WHISPER", f'{quem}: "{texto}"')
    alertar()


def _definir_meu_id(user_id: int, origem: str) -> None:
    if quarto.meu_id != user_id:
        quarto.meu_id = user_id
        eu = quarto.eu()
        nome = eu.nick if eu else "?"
        log("INFO", f"Você é {nome} (id={user_id}), identificado por {origem}")


def on_user_object(message: HMessage) -> None:
    """{in:UserObject}: {i:seu id}{s:seu nick}... chega no login."""
    user_id, _nick = message.packet.read("is")
    _definir_meu_id(user_id, "UserObject")


def _estado(nome: str) -> str:
    return "ativado" if avisos_ativos[nome] else "desativado"


def texto_status() -> str:
    """Ex.: "Aceno: desativado / Sussurro: ativado / Fala: ativado"."""
    return " / ".join(f"{nome.capitalize()}: {_estado(nome)}" for nome in avisos_ativos)


def on_digitando(message: HMessage) -> None:
    """{out:StartTyping} / {out:CancelTyping}: não deixa o servidor saber
    que você está digitando, então o balão de "..." não aparece."""
    if BLOQUEAR_DIGITANDO:
        message.is_blocked = True


def executar_comando(texto: str) -> bool:
    """Se o texto é um comando da extensão, executa e devolve True; senão
    devolve False. As respostas vão por whisper local: só aparecem no seu
    cliente, nada vai ao servidor.

    :status mostra o estado dos avisos; :aceno, :sussurro e :fala
    ativam/desativam o aviso correspondente.
    """
    comando = texto.strip().lower()
    if comando == COMANDO_STATUS:
        status = texto_status()
        log("INFO", status)
        enviar_whisper(status)
        return True
    nome = COMANDOS.get(comando)
    if nome is None:
        return False
    avisos_ativos[nome] = not avisos_ativos[nome]
    log("INFO", f"Aviso de {nome} {_estado(nome)}")
    enviar_whisper(f"Aviso de {nome}: {_estado(nome)}")
    return True


def on_fala_enviada(message: HMessage) -> None:
    """{out:Shout}: {s:texto}{i:balão}...

    Comandos da extensão são bloqueados. Os demais textos são guardados
    para reconhecer a cópia e descobrir seu índice.
    """
    texto = utf8(message.packet.read_string())
    if executar_comando(texto):
        message.is_blocked = True
        return
    _falas_minhas.adicionar(texto)


def on_chat_enviado(message: HMessage) -> None:
    """{out:Chat}: {s:texto}{i:balão}{i:...}.

    Executa os comandos da extensão (bloqueando a mensagem) e troca a fala
    normal por grito: bloqueia o original e envia {out:Shout}{s:texto}{i:balão}.
    """
    texto_bruto, balao = message.packet.read("si")
    texto = utf8(texto_bruto)
    # Comandos primeiro: bloqueados, nunca chegam ao servidor.
    if executar_comando(texto):
        message.is_blocked = True
        return
    if not FORCAR_SHOUT or _ext is None or texto.startswith(PREFIXO_COMANDO):
        _falas_minhas.adicionar(texto)
        return
    message.is_blocked = True
    # A cópia que voltar (como {in:Shout}) ainda identifica você.
    _falas_minhas.adicionar(texto)
    _ext.send_to_server(HPacket(SHOUT_OUT_PACKET, texto, balao))
    log("INFO", f'Fala enviada como grito: "{texto}"')


def on_fala(message: HMessage) -> None:
    """{in:Chat} / {in:Shout}: {i:índice de quem falou}{s:texto}{i:gesto}...

    Avisa se quem falou está DISTANCIA_ATRAS blocos atrás de você.
    """
    indice, texto = message.packet.read("is")
    texto = utf8(texto)
    usuario = quarto.por_indice(indice)

    if _falas_minhas.consumir(texto):
        # Cópia da sua própria fala: o índice dela é o seu.
        if usuario is not None:
            _definir_meu_id(usuario.user_id, "sua fala no chat")
        return

    eu = quarto.eu()
    if usuario is None or eu is None or usuario is eu:
        return
    if atras_de(eu, usuario):
        avisar_fala_atras(usuario, texto)


def on_expression(message: HMessage) -> None:
    """{in:Expression}: {i:índice no quarto}{i:tipo}.

    Avisa o aceno de quem tem MOTTO_FILTRO no motto, e também o de quem
    não está na lista: sem motto conhecido, não dá para filtrar.
    """
    indice, tipo = message.packet.read("ii")
    if tipo != EXPRESSION_ACENO:
        return
    usuario = quarto.por_indice(indice)
    if usuario is not None and MOTTO_FILTRO not in usuario.motto:
        return
    avisar_aceno(usuario, indice)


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
    ext.intercept(Direction.TO_CLIENT, on_whisper, WHISPER_PACKET)
    ext.intercept(Direction.TO_SERVER, on_whisper_enviado, WHISPER_OUT_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_user_object, USER_OBJECT_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_fala, CHAT_PACKET)
    ext.intercept(Direction.TO_CLIENT, on_fala, SHOUT_PACKET)
    ext.intercept(Direction.TO_SERVER, on_chat_enviado, CHAT_OUT_PACKET)
    ext.intercept(Direction.TO_SERVER, on_digitando, START_TYPING_PACKET)
    ext.intercept(Direction.TO_SERVER, on_digitando, CANCEL_TYPING_PACKET)
    ext.intercept(Direction.TO_SERVER, on_fala_enviada, SHOUT_OUT_PACKET)

    ext.start()


if __name__ == "__main__":
    main()
