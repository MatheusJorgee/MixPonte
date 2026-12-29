# MixPonte: leve seu mix do YouTube para o Spotify

[![tests](https://github.com/MatheusJorgee/MixPonte/actions/workflows/tests.yml/badge.svg)](https://github.com/MatheusJorgee/MixPonte/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)
![Roda no seu computador](https://img.shields.io/badge/roda-no%20seu%20computador-d6f36b)

[English](README.md) · **Português**

Cole um mix, uma playlist do YouTube, uma lista de músicas ou o nome de uma música. O MixPonte procura tudo no Spotify, mostra o que achou e só cria a playlist, privada, depois que você confirma. O nome é provisório.

![Um mix do YouTube virando playlist no Spotify, com músicas de exemplo](docs/images/pt-BR/demo.webp)

> [!IMPORTANT]
> **O app ainda não pode ser aberto ao público.** Pelas regras do Spotify, só o dono e mais 5 contas cadastradas conseguem entrar. Estou procurando soluções para tirar esse limite ([detalhes](#a-barreira-o-limite-de-5-contas)).

**Conteúdo:** [Por que](#por-que) · [Recursos](#recursos) · [Demonstração](#testar-sem-conta-do-spotify) · [Comparação](#como-funciona-a-comparação) · [A barreira](#a-barreira-o-limite-de-5-contas) ·
[Instalar](#instalar) · [Segurança](#segurança) · [Limitações](#limitações) · [Publicar](#publicar)

## Por que

O YouTube monta sozinho um mix a partir de qualquer música. Quem ouve no Spotify precisa refazer a lista à mão, música por música. No MixPonte você cola o link e confere o resultado.

## Recursos

![Conferência antes de criar a playlist](docs/images/pt-BR/review.png)

- **Um campo só.** O app entende se é link de mix, de vídeo, de playlist, uma lista ou o nome de uma música.
- **Nada é criado sem você ver.** As músicas saem separadas em certas, para conferir e não encontradas.
- **Dúvida se resolve pela capa.** Cada versão mostra a diferença de duração para o original (ao vivo, remix, instrumental).
- **Busca à mão** quando o app não acha.
- **Nome e capa** à sua escolha, antes ou depois de criar.
- **Atualizar** uma playlist já criada só com as músicas novas.
- **Baixar a lista original** em `.txt` ou `.csv`.
- **Português e inglês**, com um botão para trocar.
- **Celular e computador.**

![MixPonte no celular](docs/images/pt-BR/phone.png)

> As telas usam músicas e capas inventadas.

### O que dá para colar

| Entrada | O que acontece |
|---|---|
| Link de mix (`list=RD...`) | lê até 50 músicas |
| Link de vídeo (`youtu.be`, `watch?v=`, `shorts/`) | carrega o mix daquele vídeo |
| Link de playlist ou álbum (`list=PL...`, `OLAK5uy_...`) | até 100 músicas, pública ou não listada |
| Várias linhas `Artista - Música` | até 100 músicas; linha sem artista vai para conferir |
| Uma linha de texto | usa o primeiro resultado do YouTube Music e carrega o mix dele |

## Testar sem conta do Spotify

O modo demonstração roda o app inteiro com músicas inventadas. Não pede Premium nem Client ID, não fala com o Spotify nem com o YouTube e não cria playlist. Qualquer link do YouTube serve de entrada.

Com Docker:

```sh
docker build -t mixponte .
docker run --rm -p 127.0.0.1:8888:8888 mixponte python app.py --demo
```

Ou com Python, depois de instalar as dependências (veja [Instalar](#instalar)):

```powershell
.venv\Scripts\python app.py --demo
```

Depois abra <http://127.0.0.1:8888>.

## Como funciona a comparação

O título de um vídeo quase nunca é só o nome da música. Vem com "Clipe Oficial", o nome da turnê, o canal ou o artista no meio. O código está em [`mixponte/matching.py`](mixponte/matching.py) e [`mixponte/lookup.py`](mixponte/lookup.py).

1. **Limpa o título.** Tira as marcas de clipe e lançamento e a assinatura do canal.
2. **Procura no Spotify** por título e artista. Sem certeza, procura só pelo título e depois com as duas metades trocadas (`Música - Artista`).
3. **Descarta** candidatas com título menos de 50% parecido, a não ser que o título do vídeo diga essa música e esse artista.
4. **Ordena** o resto: título vale 55%, artista 35%, duração 10%.
5. **Decide.** A música só é *certa* quando título e artista batem e nenhuma palavra de versão muda o som (remix, instrumental, playback, sanfona, "versão" ou um cover que ninguém pediu). Senão, você escolhe pela capa entre até 3 opções. Sem candidata, fica como *não encontrada*.

```mermaid
flowchart TD
    A[Link, lista ou nome] --> B{O que é?}
    B -->|mix ou playlist| C[Lê no YouTube]
    B -->|lista| D[Lê as linhas]
    C --> E[Limpa os títulos]
    D --> E
    E --> F[Procura no Spotify]
    F --> G[Certas / a conferir / não achadas]
    G --> H[Você confere]
    H --> I[Playlist privada]
```

Quando você escreve só o nome de uma música, o app a procura no YouTube Music e lê o mix dela.

## A barreira: o limite de 5 contas

Um app novo no Spotify começa no nível Personal. Nele, [só o dono e mais 5 pessoas](https://developer.spotify.com/documentation/web-api/concepts/access-tiers) conseguem entrar, cada uma cadastrada à mão no painel, e o dono precisa de Premium. A sexta recebe erro.

Para liberar o acesso a todos existe o nível Business, que pede [empresa registrada, verificação e aprovação](https://developer.spotify.com/blog/2026-12-08-updates-to-spotify-for-developers), além de um produto já público. A exigência de 250 mil usuários por mês caiu em dezembro de 2026. As [regras para desenvolvedores](https://developer.spotify.com/policy) ainda proíbem cobrar por uma função que dependa do Spotify, então a ideia é manter o app grátis.

**Estou procurando soluções para tirar esse limite, dentro das regras.** O que já olhei (dezembro de 2026):

| Caminho | Situação |
|---|---|
| Pedir o nível Business | precisa abrir empresa; falta confirmar se uma importação do YouTube é aceita |
| Entregar a lista ao [Soundiiz](https://soundiiz.com/api/doc/public_import), que já tem acesso ao Spotify | a API aceitou 50 músicas; descartado porque a pessoa teria que sair do app para terminar |
| Gerar links do Spotify por uma base aberta (ListenBrainz) | achou 8 de 50 músicas; descartado |
| Cada pessoa usar o próprio Client ID | funciona para quem instala no computador; pede Premium e configuração |
| Fila que reveza as 5 vagas | cadastro manual e lento; não serve para um site público |

Se você conhece outro caminho, abra uma issue.

## Instalar

Você precisa de Spotify Premium e de Python (testado com 3.12).

1. Em <https://developer.spotify.com/dashboard>, crie um app (Web API).
2. Cadastre o Redirect URI exatamente assim: `http://127.0.0.1:8888/callback`
3. Copie `.env.example` para `.env` e preencha `SPOTIFY_CLIENT_ID`. Não é preciso client secret.
4. Instale (Windows, PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

Ou dê dois cliques em `MixPonte.bat`, que liga o programa e abre a página. Abra <http://127.0.0.1:8888> (use `127.0.0.1`, não `localhost`).

Para um atalho na área de trabalho: botão direito em `MixPonte.bat` > **Mostrar mais opções** > **Enviar para** > **Área de trabalho (criar atalho)**. Para parar, feche a janela preta.

Com Docker no lugar do Python, depois dos passos 1 a 3:

```sh
docker build -t mixponte .
docker run --rm -p 127.0.0.1:8888:8888 -e SPOTIFY_CLIENT_ID=seu_id mixponte
```

Mantenha o `127.0.0.1:` no `-p`, para o app só ser acessado do seu computador. Com `--rm`, o login e o histórico são apagados quando o contêiner para.

Se você usava uma versão anterior, o Spotify vai pedir permissão de novo, porque agora ela inclui enviar a capa.

## Segurança

- O app pede só duas permissões: criar e alterar playlists privadas, e enviar capa.
- O login fica na pasta `.contas/logins`. Quem tiver esses arquivos consegue alterar suas playlists privadas, então não os compartilhe. "Sair ou trocar de conta" apaga o do seu navegador.
- Use só em um computador em que você confia: o navegador envia o cookie do login a qualquer programa que responda em outra porta de 127.0.0.1.
- Confira o nome da conta antes de criar uma playlist.

### O que fica guardado

| Arquivo | Conteúdo |
|---|---|
| `.contas/historicos` | playlists criadas por cada conta; apague para limpar |
| `.resultados.jsonl` | músicas da origem e candidatos, sem tokens, para ajustar a comparação (não é gravado no modo publicado) |
| `.buscas.json` | respostas de busca do Spotify por 7 dias, até 1000, só dados públicos; pode apagar |

## Limitações

- O YouTube é lido pela biblioteca [`ytmusicapi`](https://github.com/sigma67/ytmusicapi), que não é oficial e pode parar de funcionar.
- Mixes montados para a sua conta do YouTube não podem ser lidos sem login; o app usa o mix do vídeo e avisa.
- A comparação erra às vezes, principalmente entre versões. Confira antes de criar.
- O site só tem português e inglês. Ele segue o idioma do navegador, e um botão no topo troca.

## Testes

```powershell
.venv\Scripts\python -m pytest -v
```

## Publicar

No seu computador nada disto é preciso. Para colocar num servidor, defina as variáveis de ambiente:

| Variável | Para quê |
|---|---|
| `PUBLIC_URL` | endereço do site com `https://`; liga o modo publicado |
| `MIXPONTE_KEY` | criptografa os logins salvos. Gere uma vez com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` e guarde no cofre de segredos do serviço, nunca no git. Se trocar, todos entram de novo |
| `SPOTIFY_CLIENT_ID` | como no computador |
| `PORT`, `BIND` | porta (8888) e interface (127.0.0.1). Em Render, Railway e Fly.io use `BIND=0.0.0.0` |
| `PROXY_HOPS` | quantos proxies há na frente do app (1). Um número maior que o real deixa burlar o limite por minuto |

No painel do Spotify, cadastre `PUBLIC_URL` + `/callback` como Redirect URI e rode `python app.py`.

O app não faz HTTPS sozinho: o serviço de hospedagem ou um proxy (Caddy, nginx) faz. Rode um processo só, porque as sessões ficam na memória. A pasta `.contas` precisa sobreviver a reinícios. Não copie para o servidor o `.contas` nem o `.resultados.jsonl` do seu computador. O limite de 5 contas continua valendo no servidor.

## Como contribuir

Você pode fazer um fork do MixPonte e continuar a partir dele. Se resolver algo que eu não resolvi, quero saber como: abra uma [issue](https://github.com/MatheusJorgee/MixPonte/issues) ou mande um pull request.

Aqui a ajuda faz diferença:

- O limite de 5 contas. Deixe a sua ideia [nesta issue](https://github.com/MatheusJorgee/MixPonte/issues/1), desde que respeite as regras do Spotify.
- A comparação de músicas. Às vezes o app escolhe a versão errada (ao vivo, remix, instrumental).
- A instalação. São passos demais até o app rodar.

## Licença

[MIT](LICENSE). A fonte Outfit mantém a licença dela ([OFL](mixponte/static/fonts/OFL.txt)).
