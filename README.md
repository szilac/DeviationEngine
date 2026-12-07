# Deviation Engine

**AI-powered alternate history timeline generator**

Change a single moment in history between AD 1 and 2025 and see how the world could have
evolved: an analytical report, narrative prose, images, audio, a causal ripple map and
in-character chats with the people of your alternate world.

[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## What is it?

Deviation Engine asks *"What if this one thing had been different?"*

- *"What if Franz Ferdinand survived the assassination attempt?"*
- *"What if the 1929 stock market crash was prevented?"*
- *"What if the Black Death never reached Europe?"*

A fleet of AI agents reads the real historical context of the period, then writes an
eight-section report on how politics, conflicts, economy, society and technology change over
the years you choose. From there you can:

- **review key events first**: draft 15–25 events, edit them, then generate the report from them;
- **extend** a timeline by more years, as many times as you like;
- turn it into **narrative prose**, a **novella**, **images**, a **podcast or documentary**
  (Google TTS or NotebookLM);
- **chat with historical figures** as they exist in your alternate world;
- explore the **Ripple Map** (causal graph) and the **Temporal Atlas** (all timelines at once);
- **translate** into 10 languages and **export** timelines as portable `.devtl` files.

It is a single-user application that runs on your own computer. AI content is plausible
fiction, not verified history.

---

## Quick start

You need **Git**, **Python 3.10+** and **Node.js 20.19+** (or 22.12+). Details and
troubleshooting: [docs/SETUP.md](docs/SETUP.md).

```bash
git clone https://github.com/szilac/DeviationEngine.git
cd DeviationEngine
./install.sh        # Windows: double-click install.bat — once, and again after each update
./start.sh          # Windows: double-click start.bat — every time
```

`install` downloads the dependencies and, on a new installation, a showcase timeline with a
ready-built Smart Search index (about 50 MB); `start` runs offline and opens the app in your
browser at <http://localhost:8000> (`./start.sh --port 8001` for another port, `--debug` for a
detailed log). Browse the example in the Library, then click **Not connected** in the header to
add an API key: a free Gemini key from
[Google AI Studio](https://aistudio.google.com/app/apikey) is enough. Tested on Python 3.12 and
Node 22.

**No API key?** A Claude, OpenAI or Antigravity subscription works through CLIProxy: see
[CLIProxy](docs/SETUP.md#cliproxy-use-a-subscription-instead-of-an-api-key).

### Docker

```bash
docker compose up -d
```

Open <http://localhost:8000>. One container serves the app and API; its first start installs the
showcase timeline. Add your API key through **Not connected** in the header. A `backend/.env` is
optional; to use one, copy `backend/.env.example` to `backend/.env` and uncomment the lines you
need. See [Docker](docs/SETUP.md#docker).

---

## Documentation

| Document | For |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Using the app: creating, extending, audio, images, chat, tips and model choice |
| [docs/SETUP.md](docs/SETUP.md) | Installing, running, Docker, providers, CLIProxy, NotebookLM, data, configuration, troubleshooting, development |
| <http://localhost:8000/docs> | API reference (while the app runs) |

---

## Limitations

- Single user, no authentication; the app listens on your own computer only.
- Deviation dates are limited to AD 1–2025.
- Smart Search (RAG) and Google TTS need a Gemini API key, whatever model you generate with.
- NotebookLM audio takes 5–20 minutes and is processed by Google.

---

## Support

[GitHub Issues](https://github.com/szilac/DeviationEngine/issues)

## License

MIT License — see [LICENSE](LICENSE).

## Acknowledgments

Built with [FastAPI](https://fastapi.tiangolo.com/), [React 19](https://react.dev/),
[Pydantic-AI](https://ai.pydantic.dev/) and [D3.js](https://d3js.org/). Models from
[Google Gemini](https://deepmind.google/technologies/gemini/), [OpenRouter](https://openrouter.ai/),
Anthropic and OpenAI, or through [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) with
an existing subscription. NotebookLM audio via
[notebooklm-cli](https://github.com/jnsahaj/notebooklm-cli). UI in the Quantum Manuscript design
system: Tailwind CSS v4, Motion, IM Fell English and Crimson Pro.

---

*Explore history. Change a moment. See the ripples.*
