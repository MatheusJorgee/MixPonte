# MixPonte: take your YouTube mix to Spotify

[![tests](https://github.com/MatheusJorgee/MixPonte/actions/workflows/tests.yml/badge.svg)](https://github.com/MatheusJorgee/MixPonte/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)
![Runs on your computer](https://img.shields.io/badge/runs-on%20your%20computer-d6f36b)

**English** · [Português](README.pt-BR.md)

Paste a YouTube mix, a playlist, a list of songs or a song name. MixPonte searches Spotify, shows what it found, and creates a private playlist only after you confirm. The name is provisional.

![A YouTube mix becoming a Spotify playlist, with example songs](docs/images/en/demo.webp)

> [!IMPORTANT]
> **The app cannot be opened to the public yet.** Under Spotify's rules, only the owner and 5 more registered accounts can sign in. I am looking for ways to lift that limit ([details](#the-barrier-the-5-account-limit)).

**Contents:** [Why](#why) · [Features](#features) · [Demo](#try-it-without-a-spotify-account) · [Matching](#how-matching-works) · [The barrier](#the-barrier-the-5-account-limit) ·
[Install](#install) · [Security](#security) · [Limitations](#limitations) · [Deploy](#deploy)

## Why

YouTube builds a mix from any song. If you listen on Spotify, you have to rebuild that list by hand, song by song. With MixPonte you paste the link and check the result.

## Features

![Review screen before the playlist is created](docs/images/en/review.png)

- **One field.** The app tells apart a mix link, a video link, a playlist, a list or a song name.
- **Nothing is created before you see it.** Songs are split into matched, to be checked and not found.
- **Pick the right version by its cover.** Each option shows how its length differs from the original (live, remix, instrumental).
- **Manual search** when the app finds nothing.
- **Name and cover** of your choice, before or after creating.
- **Update** an existing playlist with only the new songs.
- **Download the original list** as `.txt` or `.csv`.
- **Portuguese and English**, with a button to switch.
- **Phone and desktop.**

![MixPonte on a phone](docs/images/en/phone.png)

> Screenshots use made-up songs and covers. The interface is in Portuguese or English: it follows the browser language, and a button at the top switches it.

### What you can paste

| Input | What happens |
|---|---|
| Mix link (`list=RD...`) | reads up to 50 songs |
| Video link (`youtu.be`, `watch?v=`, `shorts/`) | loads that video's mix |
| Playlist or album link (`list=PL...`, `OLAK5uy_...`) | up to 100 songs, public or unlisted |
| Several `Artist - Song` lines | up to 100 songs; a line without an artist goes to review |
| One line of text | takes the first YouTube Music result and loads its mix |

## Try it without a Spotify account

Demo mode runs the whole app with made-up songs. It needs no Premium and no Client ID, never talks to Spotify or YouTube, and creates no playlist. Any YouTube link works as input.

With Docker:

```sh
docker build -t mixponte .
docker run --rm -p 127.0.0.1:8888:8888 mixponte python app.py --demo
```

Or with Python, after installing the requirements (see [Install](#install)):

```powershell
.venv\Scripts\python app.py --demo
```

Then open <http://127.0.0.1:8888>.

## How matching works

A YouTube title is rarely the song's name. It comes with "Official Video", the tour, the channel or the artist mixed in. The code is in [`mixponte/matching.py`](mixponte/matching.py) and [`mixponte/lookup.py`](mixponte/lookup.py).

1. **Clean the title.** Remove video and release tags, and the channel's signature.
2. **Search Spotify** for title and artist. If nothing is certain, search the title alone, then with its two halves swapped (`Song - Artist`).
3. **Drop** candidates whose title is less than 50% similar, unless the video title names that song and artist.
4. **Rank** the rest: title 55%, artist 35%, length 10%.
5. **Decide.** A song is *matched* only when title and artist agree and no version word changes the music (remix, instrumental, playback, accordion, "version", or a cover nobody asked for). Otherwise you choose among up to 3 options by cover. With no candidate, it is *not found*.

```mermaid
flowchart TD
    A[Link, list or song name] --> B{What is it?}
    B -->|mix or playlist| C[Read it from YouTube]
    B -->|list| D[Read the lines]
    C --> E[Clean titles]
    D --> E
    E --> F[Search Spotify]
    F --> G[Matched / to check / not found]
    G --> H[You review]
    H --> I[Private playlist]
```

A single song name is first looked up on YouTube Music, and then its mix is read.

## The barrier: the 5-account limit

A new Spotify app starts on the Personal tier. There, [only the owner and 5 other people](https://developer.spotify.com/documentation/web-api/concepts/access-tiers) can sign in, each one added by hand in the dashboard, and the owner needs Premium. The sixth person gets an error.

Access for everyone requires the Business tier, which asks for [a registered business, verification and approval](https://developer.spotify.com/blog/2026-12-08-updates-to-spotify-for-developers), plus a product that is already public. The 250,000 monthly users requirement was dropped in December 2026. The [developer policy](https://developer.spotify.com/policy) also forbids charging for a feature that depends on Spotify, so the plan is to keep the app free.

**I am looking for ways to lift this limit, within the rules.** What I have looked at so far (December 2026):

| Path | Status |
|---|---|
| Apply for the Business tier | needs a company; still unconfirmed whether importing from YouTube is accepted |
| Hand the list to [Soundiiz](https://soundiiz.com/api/doc/public_import), which already has Spotify access | its API accepted 50 songs; ruled out because people would have to leave the app to finish |
| Build Spotify links from an open database (ListenBrainz) | found 8 of 50 songs; dropped |
| Each person uses their own Client ID | works for local installs; needs Premium and setup |
| A queue rotating the 5 seats | manual and slow; not suitable for a public site |

If you know another path, please open an issue.

## Install

You need Spotify Premium and Python (tested with 3.12).

1. At <https://developer.spotify.com/dashboard>, create an app (Web API).
2. Register this Redirect URI exactly: `http://127.0.0.1:8888/callback`
3. Copy `.env.example` to `.env` and set `SPOTIFY_CLIENT_ID`. No client secret is needed.
4. Install (Windows, PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

Or double-click `MixPonte.bat`, which starts the app and opens the page. Go to <http://127.0.0.1:8888> (use `127.0.0.1`, not `localhost`). To stop it, close the console window.

With Docker instead of Python, after steps 1 to 3:

```sh
docker build -t mixponte .
docker run --rm -p 127.0.0.1:8888:8888 -e SPOTIFY_CLIENT_ID=your_id mixponte
```

Keep `127.0.0.1:` in `-p`, so the app is reachable only from your computer. With `--rm`, your login and history are erased when the container stops.

If you used an earlier version, Spotify will ask for permission again, because it now includes uploading the cover.

## Security

- The app asks for two permissions only: create and edit private playlists, and upload a cover.
- Your login is stored in `.contas/logins`. Anyone with those files can change your private playlists, so do not share them. "Sign out or switch account" deletes the one for your browser.
- Use it only on a computer you trust: the browser sends the login cookie to any program answering on another port of 127.0.0.1.
- Check the account name before creating a playlist.

### What is stored

| File | Content |
|---|---|
| `.contas/historicos` | playlists created by each account; delete to clear |
| `.resultados.jsonl` | source songs and candidates, no tokens, used to tune matching (not written when deployed) |
| `.buscas.json` | Spotify search answers for 7 days, up to 1000, public data only; safe to delete |

## Limitations

- YouTube is read with [`ytmusicapi`](https://github.com/sigma67/ytmusicapi), an unofficial library that may stop working.
- Mixes made for your YouTube account cannot be read without signing in; the app uses the video's mix and says so.
- Matching is sometimes wrong, mostly between versions. Check before creating.
- The interface has only two languages, Portuguese and English.

## Tests

```powershell
.venv\Scripts\python -m pytest -v
```

## Deploy

None of this is needed on your own computer. On a server, set these environment variables:

| Variable | Purpose |
|---|---|
| `PUBLIC_URL` | site address with `https://`; turns on deployed mode |
| `MIXPONTE_KEY` | encrypts saved logins. Generate once with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep it in the host's secret store, never in git. Changing it signs everyone out |
| `SPOTIFY_CLIENT_ID` | same as locally |
| `PORT`, `BIND` | port (8888) and interface (127.0.0.1). On Render, Railway and Fly.io use `BIND=0.0.0.0` |
| `PROXY_HOPS` | number of proxies in front of the app (1). A number higher than the real one lets the per-minute limit be bypassed |

Add `PUBLIC_URL` + `/callback` as a Redirect URI in the Spotify dashboard, then run `python app.py`.

The app does not serve HTTPS itself: your host or a proxy (Caddy, nginx) must. Run a single process, because sessions live in memory. The `.contas` folder must survive restarts. Do not copy `.contas` or `.resultados.jsonl` from your computer to the server. The 5-account limit still applies on a server.

## Contributing

You can fork MixPonte and build on it. If you solve something I haven't, I'd like to hear how: open an [issue](https://github.com/MatheusJorgee/MixPonte/issues) or send a pull request.

These are the parts where I'd welcome help:

- The 5-account limit. Ideas go in [this issue](https://github.com/MatheusJorgee/MixPonte/issues/1), as long as they follow Spotify's rules.
- Matching. The app sometimes picks the wrong version of a song (live, remix, instrumental).
- Setup. Getting it to run takes too many steps.

## License

[MIT](LICENSE). The Outfit font keeps its own license ([OFL](mixponte/static/fonts/OFL.txt)).
