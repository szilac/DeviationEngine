# Deviation Engine — Setup

Installing, running and configuring Deviation Engine. For using the app, see the
[User Guide](USER_GUIDE.md).

- [Requirements](#requirements)
- [Install and start](#install-and-start)
- [Docker](#docker)
- [Connecting a model provider](#connecting-a-model-provider)
- [CLIProxy: use a subscription instead of an API key](#cliproxy-use-a-subscription-instead-of-an-api-key)
- [NotebookLM audio](#notebooklm-audio)
- [Smart Search index](#smart-search-index)
- [Data](#data)
- [Configuration reference](#configuration-reference)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

---

## Requirements

| Tool | Version | Notes |
|---|---|---|
| Python | 3.10 or newer | tested on 3.12 |
| Node.js | 20.19+ or 22.12+ | tested on 22; npm is included |
| Git | any | |

Tested on Python 3.12 and Node 22. On Python 3.11–3.13 the installer gets exactly the package
versions the app was tested with; on 3.10 some packages get older releases that still support it.

**A model provider for generation**, from this list:

| Provider | Key from | Cost |
|---|---|---|
| Google Gemini (recommended) | [aistudio.google.com](https://aistudio.google.com/) | free tier available |
| OpenRouter | [openrouter.ai](https://openrouter.ai/) | pay per use |
| Anthropic | [console.anthropic.com](https://console.anthropic.com/) | pay per use |
| OpenAI | [platform.openai.com](https://platform.openai.com/) | pay per use |
| CLIProxy | your Antigravity, Claude or OpenAI subscription | see [CLIProxy](#cliproxy-use-a-subscription-instead-of-an-api-key) |

A **Gemini key** is also needed for Smart Search (embeddings) and Google TTS audio, whichever
provider writes the reports.

Optional: a [DeepL key](https://www.deepl.com/pro-api) (500,000 characters a month free) for fast
translation.

---

## Install and start

```bash
git clone https://github.com/szilac/DeviationEngine.git
cd DeviationEngine
./install.sh        # Windows: install.bat — once, and again after each update
./start.sh          # Windows: start.bat — every time
```

Open the app and browse the Library or Atlas: a new installation already holds a showcase
timeline (report, ripple map, novella, chat, images and audio). When you want to generate
content, click **Not connected** in the header to set up a provider in the browser.
[Connecting a model provider](#connecting-a-model-provider) walks through the steps.

**`./install.sh`** (`python3 start.py install`) needs the network. It:

1. checks Python (3.10+) and Node (20.19+ or 22.12+) and stops with the reason if either is too old;
2. creates `backend/venv` and installs the exact Python versions in `backend/requirements.lock`,
   plus the test tools in `backend/requirements-dev.txt`;
3. installs the exact frontend packages in `frontend/package-lock.json` (`npm ci`);
4. downloads the spaCy language model, which improves *Scan Timeline* for historical figures. If
   the download fails it only warns: *Scan Timeline* then uses a simpler fallback, and running
   the installer again retries;
5. on a new installation (no `timelines.db` in the data folder yet), downloads the seed bundle
   (about 50 MB, checksum-verified) and installs it: the showcase timeline and a ready-built
   Smart Search index. An existing profile is never touched. If the download fails it only
   warns and the app starts with an empty Library.

It records what it installed (`backend/venv/.install-stamp`, `frontend/node_modules/.install-stamp`);
run again, it reinstalls only the side whose lock file, Python or Node version changed.

**`./start.sh`** (`python3 start.py`) works offline. It:

1. stops with *"Dependencies changed — run ./install.sh"* if the installed packages no longer
   match the lock files (after a `git pull`, say);
2. builds the frontend when its sources changed;
3. starts the app at <http://localhost:8000> and opens your browser.

| Option | What it does |
|---|---|
| `--port N` | serve on port N instead of 8000 |
| `--debug` | detailed terminal log (see [Configuration reference](#configuration-reference)) |

If the app already runs on that port, the launcher opens the browser there instead. If another
program holds the port, it names it and suggests a free one: `./start.sh --port 8001`.

The app listens on your own computer only (`127.0.0.1`); other devices on the network cannot
reach it.

**After an update** (`git pull`): run `./install.sh`, then `./start.sh`.

---

## Docker

```bash
docker compose up -d
```

Open <http://localhost:8000>. One container serves the app and API on the same origin. Compose
publishes the port on `127.0.0.1` only. Use Docker Compose 2.24 or later for the optional
`backend/.env`.

Enter your API key through **Not connected** in the browser header. To use an environment file,
copy `backend/.env.example` to `backend/.env` and uncomment the settings you need.

| Command | What it does |
|---|---|
| `docker compose up -d` | start the app |
| `docker compose down` | stop the app |
| `docker compose logs -f app` | follow the app log |
| `git pull && docker compose up -d --build --remove-orphans` | update the app and its shipped ground truth |

The `deviation_data` volume holds your database, audio, and vector store across restarts and
updates. Keep the existing Compose project name when updating so Compose reuses its volume.
The update command removes the old backend and frontend containers from the same project.
On first start, an empty volume installs the seed bundle (the showcase timeline and a
ready-built Smart Search index). A volume that already holds `timelines.db` skips it.

```bash
# Back up the data volume
docker compose exec -T app tar czf - -C /app/data . > deviation_backup.tar.gz

# Start fresh (deletes all your timelines)
docker compose down -v && docker compose up -d
```

For CLIProxy running on the host, use `http://host.docker.internal:8317/v1` as the CLIProxy
endpoint. Compose maps that name to the Docker host gateway. The host command in the CLIProxy
setup section uses localhost. If your CLIProxy listener binds only to localhost, configure it
to listen on a host interface reachable from the Docker bridge.

| Capability | Launcher | Docker |
|---|---|---|
| Providers | Configure in the browser or environment. Live calls untested. | Same configuration. Live calls untested. |
| Smart Search/RAG | Needs an index and an eligible Google embedding connection. Live calls untested. | Same requirements. Live calls untested. |
| Images | Pollinations.ai, with an optional key. Live calls untested. | Same configuration. Live calls untested. |
| Audio TTS | Needs a Google connection. Live synthesis untested. | Same requirement. Serving saved audio tested. Live synthesis untested. |
| NotebookLM | Needs the CLI and a browser login on the host. Live login untested. | Unavailable. The reason was verified in the capability API and Audio Studio. |
| spaCy Scan Timeline | Installer attempts to fetch `en_core_web_sm`. Scan Timeline has a fallback. | `en_core_web_sm` installation verified through the capability API. Scan Timeline output untested. |
| CLIProxy | Use the host listener, typically `http://localhost:8317/v1`. Live calls untested. | Host gateway resolution verified. CLIProxy connectivity and live calls untested. |

---

## Connecting a model provider

Click **Not connected** or the current provider and model in the header. Each provider has one
shared connection.

1. Choose a provider and enter its API key or CLIProxy URL.
2. Click **Save and test**. For a saved or environment connection, click **Test connection**.
   A failed check leaves the connection saved and shows the provider error. A successful check
   shows when the provider connected and refreshes the model list for that provider.
3. Choose a global model and click **Set as global model**. The header shows the selected
   provider and model when the app is ready.

Checking the connection is free. Generations are billed by your provider. DeepL has its own
connection and shows its remaining character quota after a successful test. A successful DeepL
setup enables DeepL translation from the browser.

A saved value takes precedence over its environment fallback. Set API keys in `backend/.env`
with `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
`CLIPROXY_API_KEY`, or `DEEPL_API_KEY`. CLIProxy reads `CLIPROXY_BASE_URL` and uses
`http://localhost:8317/v1` if an API key is configured without a URL. To use an
unauthenticated proxy, save its Base URL or set `CLIPROXY_BASE_URL`.

To manage several models for a provider, open **Settings → § I. Connections & Model**. Click **Refresh
models**, choose which models to enable, and click **Save enabled models**. Use **Add by ID** if
the provider omits a model you want. Saved keys are write-only.

In **Settings → Advanced → § III. Per-Agent Models**, agents can choose from the same enabled
models and use their provider's shared connection. A later refresh marks models that are
missing and shows which settings use them. To remove an in-use model, change those settings
first. See the [User Guide](USER_GUIDE.md#14-choosing-models) for model advice.

In **Settings → Advanced → § VI. Data Management**, **Clear saved connections** removes saved keys and URLs
and lists active environment fallbacks (each provider card in § I also has its own **Clear**). **Reset creative work** deletes generated work and keeps
your provider connections.

---

## CLIProxy: use a subscription instead of an API key

[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) is a local proxy with an
OpenAI-compatible API at `http://localhost:8317/v1`. It lets the app use a subscription:

| Provider | Cost | Login flag |
|---|---|---|
| Antigravity | free | `-antigravity-login` |
| Claude Pro/Max | subscription | `-claude-login` |
| OpenAI / Codex | subscription | `-codex-login` |

More: [help.router-for.me](https://help.router-for.me/).

1. **Install (Linux):**
   ```bash
   curl -fsSL https://raw.githubusercontent.com/brokechubb/cliproxyapi-installer/refs/heads/master/cliproxyapi-installer | bash
   ```
2. **Configure:** in the installer's `config.yaml`, remove the example API keys (line 35).
3. **Log in once**, from the `cliproxyapi` folder: `./cli-proxy-api -antigravity-login` (or
   `-claude-login`, `-codex-login`).
4. **Run** `./cli-proxy-api` and keep it running while you use the app.
5. **In the app:** click **Not connected**, choose **CLIProxy**, enter the proxy URL and its key
   if required, and click **Save and test**. Choose a model and click **Set as global model**.

To check which models your proxy serves: `curl http://localhost:8317/v1/models`. A different
proxy URL can be saved on the CLIProxy connection or set with `CLIPROXY_BASE_URL` in `backend/.env`.
CLIProxy appears in the model provider lists once the connection is saved or configured in the environment.

---

## NotebookLM audio

NotebookLM turns a timeline into a two-host podcast discussion. It needs no API key, only your
Google account.

```bash
pip install notebooklm-cli
nlm login            # browser sign-in, once
nlm login --check    # "Authentication valid!"
```

Open **Audio Studio**. The **NotebookLM** tab appears when the `nlm` CLI is installed.
Click **Re-check NotebookLM** after installing the CLI or signing in.

For each request the app creates a temporary notebook, uploads the selected reports or prose,
starts the audio, checks every 30 seconds (Google takes 5–20 minutes), downloads the `.m4a` file
and deletes the notebook.

---

## Smart Search index

Smart Search (RAG) retrieves only the relevant parts of the historical sources (about 90% fewer
tokens than full context). It needs the sources in `backend/resources/ground_truth/` indexed into the
vector store, and a Google connection that has passed **Test connection**: the embeddings come from
the Gemini API (`gemini-embedding-001`), so indexing and every search need that key. New timelines
use the default context mode (Full Context unless you change it; see **Context mode** in the User
Guide). Auto falls back to full context when Smart Search is unavailable; an explicit Smart Search
choice stops with an error instead. If the create form reports a missing or
unreadable corpus, restore the bundled files in `backend/resources/ground_truth/` and restart the app.

**The manifest.** The index keeps its own bookkeeping in
`backend/data/vector_store/ground_truth_manifest.json`: the Chroma version, the embedding model,
dimensions and task type, the chunk size, and for each source file its MD5 and chunk count. It is
rewritten after every finished file. The app compares it with the sources whenever it starts and
whenever Settings is open, locally and without any embedding request:

| State | Meaning | Smart Search |
|---|---|---|
| `missing` | no manifest or no store | not used |
| `fresh` | every source matches the manifest | used |
| `stale` | new, changed or removed source files (Settings lists the counts) | still used |
| `incompatible` | the embedding model, dimensions, task type or Chroma major.minor changed | not used until rebuilt |
| `rebuilding` | a rebuild is running (progress shows in Settings) | used if the index was usable when it began |
| `disabled` | the vector store is off (`VECTOR_STORE_ENABLED=false`) | not used |

**Rebuild index** (Settings → § II. Context & Index) starts a background rebuild and returns at once.
It indexes new files, re-indexes changed ones, deletes the chunks of removed files, and removes any
chunks left by an interrupted run. An `incompatible` index is cleared and built again from
scratch. If a rebuild stops (for example the daily quota runs out), the finished files stay in the
manifest, the error shows in Settings, and the next rebuild resumes after them. Only one rebuild
runs at a time. The command line does the same, in the foreground, printing progress:

```bash
cd backend
source venv/bin/activate          # Windows: venv\Scripts\activate
python scripts/index_ground_truth.py            # --force starts over, --debug is verbose
```

**Update the index automatically** (Settings, off by default): after startup, if Google is connected
and the index is `stale` or `missing`, one rebuild runs in the background. An `incompatible` index is
never rebuilt automatically.

A new installation gets a ready-built, `fresh` index with the seed bundle (see
[Install and start](#install-and-start)), so no build is needed. You only rebuild when the index is
missing (no seed), `stale` after source changes, or `incompatible`. The 103 source reports make
about 2,700 chunks; on Gemini's **free tier** (1,000 embedding requests a day) a full build takes
**about three days**: rebuild again each day until the state is `fresh`. Without an index, Auto
and Full Context still work; Smart Search does not.

**Carrying over an index built by an older version.** Older versions tracked the index in
`timelines.db`. To keep an index you already built, write its manifest once from the old database
(read-only, no embedding request) into the vector store you want to keep using:

```bash
python scripts/export_gt_manifest.py --db <old>/timelines.db --vector-store <data>/vector_store
```

If the old index used a different embedding model than the current settings, the app reports it as
`incompatible`.

---

## Data

Everything you create is stored under `backend/data/` (or the folder named by `DATA_DIR`);
the historical sources and example scenarios shipped with the app live in `backend/resources/`.

| Path | Contents |
|---|---|
| `timelines.db` | the SQLite database: timelines, reports, settings, saved keys |
| `audio/` | generated audio files |
| `vector_store/` | the Smart Search index and your indexed reports |
| `agent_prompts/` | saved prompts, when prompt logging is on |

None of it is tracked by git.

**After an update** the app may stop with *"This data folder is from another version"*: the new
version stores data differently and does not convert old databases. Export the timelines you want
to keep as `.devtl` files **before** updating. Then move the whole `backend/data/` folder aside
(for example to `backend/data-old/`; don't delete only `timelines.db`, the old index and audio
would stay behind), run `./install.sh` (it installs the seed into the new, empty data folder),
start the app and import your `.devtl` files.

**Back up and restore:**
```bash
python start.py backup                 # writes deviation-engine-backup-<date>.zip here (safe while the app runs)
python start.py restore <backup.zip>   # stop the app first; the current data folder is moved aside, not deleted
```
A backup from another version is refused, like an old data folder. **Move timelines** between installations:
export them as `.devtl` files (see the [User Guide](USER_GUIDE.md#12-exporting-and-importing-timelines)).

**Reset:**
```bash
cd backend
python scripts/purge_data.py --yes                         # timelines and media
python scripts/purge_data.py --include-ground-truth --yes  # also the index (re-index afterwards)
```
or Settings → Advanced → § VI. Data Management → **Reset creative work**. This keeps provider
connections and model settings.

---

## Configuration reference

Every setting is listed and explained in **`backend/.env.example`**, all of them commented out:
nothing is required. To change one, copy the file to `backend/.env` and uncomment the line.
The app and Docker Compose both read `backend/.env`; real environment variables win over it.
Most users only set API keys, and those can be set in the app instead.

The groups: provider keys and `CLIPROXY_BASE_URL`; data location (`DATA_DIR`,
`VECTOR_STORE_PATH`); context mode (`CONTEXT_RETRIEVAL_MODE`: `auto`, `rag` or `full`; `legacy` means `full`; default `full`; a mode saved in Settings wins); translation
and images (`DEEPL_API_KEY`, `DEEPL_API_TIER`, `DEEPL_ENABLED`, `POLLINATIONS_API_KEY`); RAG and
embedding tuning (`VECTOR_STORE_ENABLED`, `EMBEDDING_*`, `RAG_*`); diagnostics (`LOG_LEVEL`,
`RAG_DEBUG_MODE`, `DEBUG_AGENT_PROMPTS`; both are only the fallback while nothing is saved in Settings → Advanced → § V. Diagnostics). `VECTOR_STORE_ENABLED` is an environment setting only; there is no switch for it in Settings.

**Terminal log.** At the default `LOG_LEVEL=INFO` a generation prints a handful of lines: started,
context built, models used, each step with its duration, saved; plus any warning or error. Each
line carries a short tag such as `[a3f9]` that groups the lines of one request. For everything
(request lines, SQL statements, `[RAG DEBUG]` retrieval dumps), start with `./start.sh --debug`
or set `LOG_LEVEL=DEBUG`. Full prompts go to files, not the terminal (Agent Prompt Logging).

---

## Troubleshooting

| Problem | What to check |
|---|---|
| Installer stops at the Python or Node check | Install Python 3.10+ / Node 20.19+ or 22.12+ and reopen the terminal. |
| *"Dependencies changed — run ./install.sh"* | The lock files, Python or Node changed since the last install (an update, say). Run `./install.sh`. |
| *Scan Timeline* finds few figures | The spaCy model is missing (the installer warned). Run `./install.sh` again. |
| Page loads but shows no data | Is the backend running? Open <http://localhost:8000/api/health>. |
| Generation fails with an API error | Check the key (no quotes or spaces), the provider's rate limits, or switch provider in Settings. |
| Smart Search not used | Index the sources, set a Gemini key, check `VECTOR_STORE_ENABLED=true`, and choose Smart Search or Auto in the form or Settings (the default is Full Context). In Auto a failed retrieval falls back to full context with a warning in the terminal and a note on the report; with Smart Search chosen, generation stops with a 409 error and nothing is sent to the model. |
| CLIProxy errors | Is `./cli-proxy-api` running? Log in again if the session expired; check the model is in `curl http://localhost:8317/v1/models`. |
| NotebookLM audio never appears | Install the `nlm` CLI, run `nlm login`, and click **Re-check NotebookLM** in Audio Studio. |
| Port 8000 busy | The launcher names the program holding it. Stop it, or start on another port: `./start.sh --port 8001`. |

---

## Development

Two terminals, with hot reload:

```bash
./install.sh        # once: backend/venv (with the test tools) and frontend/node_modules

# Terminal 1 — backend (http://127.0.0.1:8000, API docs at /docs)
cd backend && source venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — frontend (http://localhost:5173)
cd frontend
DEVIATION_BACKEND=http://127.0.0.1:8000 npm run dev
```

Vite proxies `/api` and `/audio` to `DEVIATION_BACKEND` (defaults to
`http://127.0.0.1:8000`). For a backend running on port 8014, use
`DEVIATION_BACKEND=http://127.0.0.1:8014 npm run dev -- --port 5174`.

**Dependencies.** `backend/requirements.in` lists the backend's runtime dependencies;
`backend/requirements.lock` pins every package exactly, for all platforms. To add or update one,
edit `requirements.in`, recompile the lock with [uv](https://docs.astral.sh/uv/) (the command is
at the top of `requirements.in`), then run `./install.sh`. Users only need `venv` and `pip`. The
test tools are pinned in `backend/requirements-dev.txt`, which the installer also installs.
Frontend: change packages with `npm install <package>` in `frontend/`, commit `package-lock.json`.

**Tests** (from `backend/`):

```bash
pytest                                              # offline suite; `live` tests are skipped
pytest -m live                                      # needs network, keys and the real data folder
pytest tests/test_prompt_goldens.py --update-goldens  # after an intended prompt change; review the diff
```

The prompt goldens (`backend/tests/goldens/`) record exactly what every agent sends to the
model; a template or prompt-building change fails the affected goldens.

**Parity** (real model calls, for changes to prompts, model resolution, retrieval or workflows):

```bash
python scripts/parity/run.py --vector-store <fixed copy of a vector store> --mode full
python scripts/parity/judge.py parity/baseline parity/<new run>
```

`run.py` runs four fixed cases through the API against a scratch database, so your own data is
never touched; `judge.py` compares two runs and flags regressions.

**Frontend:** `npm run build` (type-check and production build into `frontend/dist`, served by
the backend), `npm run lint`.

**API types:** `frontend/src/types/api.generated.ts` is generated from the backend's OpenAPI
schema. After changing an API model or route, run `npm run gen:api` in `frontend/` (it uses
`backend/venv`) and commit the result; `tests/test_openapi_types.py` fails while the file is stale.

### Building the seed bundle (maintainers)

Start with a fresh `DATA_DIR` and copy a backed-up vector store with a fresh ground-truth index
into its `vector_store/`, including `ground_truth_manifest.json`. Use the same embedding settings
that built the index. Start the app against this profile, create the showcase example and any
audio it should ship with, then stop the app before packaging. The builder creates a new Chroma
store from the ground truth and the vector entries for timelines in this profile.

From `backend/`, run:

```bash
venv/bin/python scripts/build_seed.py --profile "$DATA_DIR" --out "$SEED_OUT" --port 8014
(cd "$SEED_OUT" && sha256sum -c deviation-seed-*.tar.gz.sha256)
```

Set `SEED_OUT` to a separate output directory and use the backend port you actually stopped.
Check the printed timeline names and collection counts. The builder scans the staged files for
credentials and verifies the archive by installing it into a fresh scratch profile. Upload the
`.tar.gz` as a Release asset, then set `SEED_URL` to its download URL and `SEED_SHA256` to the
printed digest in `backend/app/seed.py`.
