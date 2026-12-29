"""Português é o original; quem prefere outra língua no navegador, ou a escolhe no botão, vê em inglês.

A chave de cada tradução é o texto em português."""
from flask import has_request_context, request


LANGUAGE_COOKIE = "idioma"  # "pt" ou "en": o que a pessoa escolheu no botão


def english():
    if not has_request_context():
        return False
    if (chosen := request.cookies.get(LANGUAGE_COOKIE)) in ("pt", "en"):
        return chosen == "en"
    best = request.accept_languages.best  # sem cabeçalho (ou em testes) fica o original
    return bool(best) and best != "*" and not best.lower().startswith("pt")


def t(text, /, **values):
    """Texto já traduzido ou desconhecido passa igual: dá para traduzir na tela o que foi guardado pronto."""
    if english():
        text = EN.get(text, text)
    return text.format(**values) if values else text


EN = {
    # moldura
    "Músicas para playlist": "Songs to playlist",
    "Pular para o conteúdo": "Skip to content",
    "Principal": "Main",
    "Início": "Home",
    "Minhas playlists": "My playlists",
    "Sair ou trocar de conta": "Sign out or switch account",
    "Spotify conectado:": "Spotify connected:",
    "Modo demonstração: músicas inventadas, nada é criado no Spotify.":
        "Demo mode: made-up songs, nothing is created on Spotify.",
    "Você mandou:": "You sent:",
    # início
    "Sua lista do YouTube no Spotify": "Your YouTube list on Spotify",
    "Cole um link, uma lista ou uma música.": "Paste a link, a list or a song.",
    "Entrar no Spotify": "Sign in to Spotify",
    "Tentar de novo com o que já foi lido": "Try again with what was already read",
    "Link, lista ou nome de uma música": "Link, list or song name",
    "Cole aqui…": "Paste here…",
    "Enter envia": "Enter sends",
    "Buscar": "Search",
    "Colar o que copiei": "Paste what I copied",
    "Um toque: cola o link e já procura.": "One tap: pastes the link and starts searching.",
    "A busca pode levar um minuto. Aguarde a página carregar.": "The search can take a minute. Wait for the page to load.",
    "Conversa": "Conversation",
    "Lendo o que você mandou…": "Reading what you sent…",
    "Não consegui ler o que você copiou. Toque no campo e cole.": "I couldn't read what you copied. Tap the field and paste.",
    "Colado. Confira e envie.": "Pasted. Check it and send.",
    "Cole o link daquele mix…": "Paste the link to that mix…",
    "A lista do churrasco, uma por linha": "The barbecue list, one per line",
    "Por enquanto o MixPonte funciona só neste computador.": "For now MixPonte runs only on this computer.",
    "Pausar animações": "Pause animations",
    # três passos
    "São três passos.": "Three steps.",
    "Nada é criado sem você ver.": "Nothing is created unseen.",
    "Cole": "Paste",
    "Um link ou playlist do YouTube, uma lista com uma música por linha ou só o nome.":
        "A YouTube link or playlist, a list with one song per line, or just a name.",
    "Confira": "Check",
    "Na dúvida, você escolhe pela capa.": "When in doubt, you pick by the cover.",
    "de": "of",
    "quase tudo": "almost all",
    "Qual Evidências?": "Which Evidências?",
    "Estúdio": "Studio",
    "Ao vivo": "Live",
    "3 não achadas": "3 not found",
    "Ouça": "Listen",
    "A playlist aparece no seu Spotify, e só você vê.": "The playlist shows up in your Spotify, visible only to you.",
    "Exemplo · privada · 47 músicas": "Example · private · 47 songs",
    "Colar um link": "Paste a link",
    # capas desenhadas
    "Forró de sábado": "Saturday forró",
    "Forró de sexta": "Friday forró",
    "Pagode de domingo": "Sunday pagode",
    "Baile": "Dance night",
    "MPB de manhã": "Morning MPB",
    "Estrada à noite": "Night drive",
    "Sofrência": "Heartbreak",
    "Churrasco": "Barbecue",
    "Lado B": "B-side",
    # espera
    "Procurando": "Searching",
    "Li {total} música. Procurando no Spotify…": "Read {total} song. Searching Spotify…",
    "Li {total} músicas. Procurando no Spotify…": "Read {total} songs. Searching Spotify…",
    "Busca das músicas": "Song search",
    "A busca pode levar um minuto. Se a página não mudar,": "The search can take a minute. If the page doesn't change,",
    "continue por aqui": "continue here",
    # prévia e resultado
    "Prévia": "Preview",
    "nova": "new",
    "novas": "new",
    "para colocar em «{nome}», que você criou com este link. Nada foi mudado ainda.":
        "to add to “{nome}”, which you created from this link. Nothing has changed yet.",
    "música certa": "song matched",
    "músicas certas": "songs matched",
    "Nada foi criado ainda.": "Nothing has been created yet.",
    "todas": "all of them",
    "mais da metade": "more than half",
    "poucas": "a few",
    "nenhuma": "none",
    "Nome da playlist": "Playlist name",
    "Capa da playlist": "Playlist cover",
    "Sem capa": "No cover",
    "Trocar capa": "Change cover",
    "Foto da capa": "Cover photo",
    "Enviando…": "Uploading…",
    "Não consegui ler essa imagem. Escolha outra foto.": "I couldn't read that image. Choose another photo.",
    "Esse mix é montado para a sua conta do YouTube e o app não consegue lê-lo. Usei o mix da música que estava tocando: a lista pode ser diferente.":
        "This mix is built for your YouTube account and the app can't read it. I used the mix of the song that was playing, so the list may differ.",
    "Conferir": "To check",
    "Toque na capa certa. Se não escolher, a música fica de fora.": "Tap the right cover. If you don't pick one, the song is left out.",
    "Certas": "Matched",
    "Vai para a conta": "Goes to the account",
    "Criar uma playlist nova": "Create a new playlist",
    "Adicionar as novas": "Add the new ones",
    "Criar playlist privada": "Create private playlist",
    "{n} música": "{n} song",
    "{n} músicas": "{n} songs",
    "Adicionar {n} nova a «{nome}»": "Add {n} new to “{nome}”",
    "Adicionar {n} novas a «{nome}»": "Add {n} new to “{nome}”",
    "Nenhuma música nova": "No new songs",
    "Adicionando…": "Adding…",
    "Criando a playlist…": "Creating the playlist…",
    "No mix": "In the mix",
    "Na playlist": "In the playlist",
    "Na lista": "In the list",
    "sem artista": "no artist",
    "mesma duração": "same length",
    "mais longa": "longer",
    "mais curta": "shorter",
    "Já está na playlist": "Already in the playlist",
    "Nenhuma música neste grupo.": "No songs in this group.",
    "Buscar outro nome": "Search another name",
    "para": "for",
    "Nome da música e artista…": "Song name and artist…",
    "Outro nome para": "Another name for",
    "outro nome para": "another name for",
    "Pular, deixar de fora": "Skip, leave it out",
    "Não encontradas": "Not found",
    "Baixar a lista original:": "Download the original list:",
    "Playlist criada": "Playlist created",
    "A playlist ficou incompleta": "The playlist is incomplete",
    "Playlist atualizada": "Playlist updated",
    "Playlist privada criada": "Private playlist created",
    "Enviar foto": "Upload photo",
    "Salvar": "Save",
    "nome": "name",
    "Abrir no Spotify": "Open in Spotify",
    "Confira a playlist no Spotify antes de acrescentar de novo.": "Check the playlist on Spotify before adding again.",
    "Entraram {added} de {chosen} músicas escolhidas.": "{added} of {chosen} chosen songs were added.",
    "Músicas na playlist": "Songs in the playlist",
    "Certas que não entraram": "Matched but not added",
    "Toque na capa das que você quer colocar.": "Tap the cover of the ones you want to add.",
    "Acrescentar à playlist": "Add to playlist",
    "Conferir (0): nada pendente.": "To check (0): nothing pending.",
    "Levar outra lista": "Move another list",
    # minhas playlists e erro
    "Nenhuma playlist criada por aqui ainda.": "No playlists created here yet.",
    "música": "song",
    "músicas": "songs",
    "Erro": "Error",
    "Não deu certo": "That didn't work",
    "Voltar ao início": "Back to home",
    # avisos
    "Falta o SPOTIFY_CLIENT_ID no arquivo .env. Veja o README e reinicie o programa.":
        "SPOTIFY_CLIENT_ID is missing from the .env file. See the README and restart the app.",
    "Confira no Spotify se a playlist foi criada antes de tentar de novo.":
        "Check on Spotify whether the playlist was created before trying again.",
    "Algo não saiu como esperado. Confira no Spotify se a playlist foi criada antes de tentar de novo.":
        "Something didn't go as expected. Check on Spotify whether the playlist was created before trying again.",
    "A playlist está sendo criada. Aguarde um pouco e recarregue a página.":
        "The playlist is being created. Wait a moment and reload the page.",
    "Pedido inválido ou formulário expirado. Abra {url} e tente de novo.": "Invalid request or expired form. Open {url} and try again.",
    "Página não encontrada.": "Page not found.",
    "Essa página não pode ser aberta desse jeito.": "This page can't be opened that way.",
    "Envio grande demais. Escolha uma imagem menor ou uma lista mais curta.": "Upload too large. Choose a smaller image or a shorter list.",
    "Muitos pedidos seguidos. Espere um minuto e tente de novo.": "Too many requests. Wait a minute and try again.",
    "Não foi possível atender esse pedido.": "That request couldn't be handled.",
    "Essa revisão não vale mais. Cole o link ou a lista de novo.": "This review is no longer valid. Paste the link or list again.",
    "Marque pelo menos uma música.": "Select at least one song.",
    "Não foi possível salvar o login neste computador: será preciso entrar de novo depois.":
        "The sign-in couldn't be saved on this computer, so you'll need to sign in again later.",
    "Entre no Spotify para continuar.": "Sign in to Spotify to continue.",
    "O login no Spotify expirou. Entre de novo.": "Your Spotify sign-in expired. Sign in again.",
    "Cole um link, uma lista ou escreva o nome de uma música.": "Paste a link or a list, or type a song name.",
    "Cole só o link, sem outro texto junto.": "Paste only the link, with no other text.",
    "Mix a partir de «{song}»": "Mix based on “{song}”",
    "Não foi possível confirmar o login. Cole o link ou a lista e tente de novo.":
        "The sign-in couldn't be confirmed. Paste the link or list and try again.",
    "O acesso ao Spotify não foi autorizado.": "Access to Spotify wasn't authorized.",
    "Cole um link ou uma lista para começar.": "Paste a link or a list to begin.",
    "Essa playlist não está mais disponível para atualizar.": "That playlist can no longer be updated.",
    "Nada de novo para adicionar.": "Nothing new to add.",
    "Escreva o nome da música para buscar.": "Type the song name to search.",
    "Nada encontrado para «{text}».": "Nothing found for “{text}”.",
    "Não foi possível mudar o nome da playlist.": "The playlist name couldn't be changed.",
    "Não foi possível colocar a capa. Toque na capa para enviar outra foto.":
        "The cover couldn't be set. Tap the cover to upload another photo.",
    "Escreva um nome para a playlist.": "Type a name for the playlist.",
    "Nome atualizado.": "Name updated.",
    "Capa enviada.": "Cover uploaded.",
    "Não foi possível apagar o login salvo (pasta .contas/logins). Apague o arquivo à mão.":
        "The saved sign-in couldn't be deleted (.contas/logins folder). Delete the file by hand.",
    "Você saiu do Spotify neste computador.": "You signed out of Spotify on this computer.",
    # lista, YouTube e Spotify
    "Artista": "Artist",
    "Música": "Song",
    "Duração": "Length",
    "Minha lista": "My list",
    "Cole pelo menos uma música, uma por linha.": "Paste at least one song, one per line.",
    "A lista tem {total} músicas; usei as {limit} primeiras ({left} ficaram de fora).":
        "The list has {total} songs; I used the first {limit} ({left} were left out).",
    "Não consegui ler essa playlist. Confira se ela existe, tem músicas e é pública ou não listada.":
        "I couldn't read that playlist. Check that it exists, has songs and is public or unlisted.",
    "Não consigo usar esse link. Cole o link de um vídeo, mix ou playlist do YouTube, ou escreva o nome de uma música.":
        "I can't use that link. Paste a YouTube video, mix or playlist link, or type a song name.",
    "O YouTube não respondeu como esperado.": "YouTube didn't respond as expected.",
    "Não encontrei essa música. Confira o nome ou cole um link.": "I couldn't find that song. Check the name or paste a link.",
    "A playlist tem {total} músicas; usei só {used} ({left} ficaram de fora).":
        "The playlist has {total} songs; I used only {used} ({left} were left out).",
    "A playlist tem mais de {limit} músicas; usei só as {limit} primeiras.":
        "The playlist has more than {limit} songs; I used only the first {limit}.",
    "O Spotify respondeu de forma inesperada.": "Spotify responded unexpectedly.",
    "Não foi possível falar com o Spotify.": "Couldn't reach Spotify.",
    "A cota do app no Spotify acabou.": "The app's Spotify quota has run out.",
    "O Spotify pediu uma pausa longa. Tente de novo mais tarde.": "Spotify asked for a long pause. Try again later.",
    "O login no Spotify expirou ou foi revogado.": "Your Spotify sign-in expired or was revoked.",
    "O Spotify respondeu com erro {status}.": "Spotify returned error {status}.",
    "A capa precisa ser uma imagem JPEG de até 190 KB.": "The cover must be a JPEG image up to 190 KB.",
}
