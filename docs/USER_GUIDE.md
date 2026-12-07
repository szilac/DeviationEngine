# Deviation Engine – User Guide

This guide explains how to use Deviation Engine as an end user: from your first run, through creating timelines, to generating narratives, translations, images, and audio.

To install and start the app, see [SETUP.md](SETUP.md) (or the Quick Start in the [README](../README.md)).

---

## 1. Core Concepts (What You Work With)

- Deviation Point:
  - A specific date in real history within the supported range (AD 1–2025).
  - A clear description of "what changed".
  - A scenario type, which tells the agents how far the change reaches:
    - **local_deviation**: one event changes; strict historical realism, butterfly effects.
    - **global_deviation**: a systemic shock; resources and priorities reallocate.
    - **reality_fracture**: the rules of the world break (physics, biology).
    - **geological_shift**: the environment changes (climate, geography, disasters).
    - **external_intervention**: an outside actor intervenes; paranoia, forbidden knowledge, shadow wars.
- Timeline:
  - A complete alternate history built from your deviation point.
  - Contains one or more Generations.
- Generation:
  - A time segment within a timeline.
  - Contains:
    - Structured analytical report (8 sections).
    - Optional narrative prose.
    - Attached media (images, audio).
- Skeleton:
  - An editable list of key events.
  - You review and refine this before generating a full Generation from it.
- Media:
  - Image prompts and generated images.
  - Audio scripts and TTS audio tracks.
  - NotebookLM AI podcast audio.
- Translation:
  - Localized versions of your reports, narratives, and scripts.
- Historical Figures:
  - Characters detected in or added to your timeline, with AI-generated profiles.
  - Enables in-character chat within the context of your alternate world.
- Temporal Atlas:
  - An interactive D3.js canvas showing all your timelines as branching paths from a shared main axis.
- Ripple Map:
  - A force-directed graph showing the causal web of events within a timeline.

You will mainly interact with timelines, skeletons, media, and translations via the web UI.

---

## 2. Accessing the Application

The launcher opens the app at http://localhost:8000 (in development mode the frontend runs at
http://localhost:5173). API docs, for reference: http://localhost:8000/docs.

Use a modern browser (Chrome, Edge, Firefox, Safari). Keep the launcher's terminal open while you
use the app.

---

## 3. First Run Checklist

You can open the Library, read saved reports, view saved Ripple Maps, and explore the Temporal
Atlas before connecting a provider. A new installation's Library already holds a showcase
timeline (report, narrative, ripple map, novella, a character chat, images and audio): open it to
see what the app produces.

1. Click **Not connected** in the header.
2. Choose a provider and enter its API key or CLIProxy URL. Click **Save and test**. If the
   connection is already saved or comes from the environment, click **Test connection**.
3. After the test passes, choose a global model from the refreshed list and click **Set as global
   model**. The header shows the provider and model once you can generate content.

If you start a generation first, the same dialog opens over the form. After connecting, submit
the form again. Choose **DeepL** in the dialog to connect it separately and see the remaining
translation quota. Audio Studio shows the NotebookLM tab once the `nlm` CLI is installed.
Click **Re-check NotebookLM** after installation or sign-in.

---

## 4. Creating Your First Timeline

The create form reports problems with the bundled historical reports and blocks generation if
none can be read. Smart Search requires a tested Google connection and an index. When either
is missing, the form shows the reason and uses full historical reports.

Open **Console** in the top navigation. One form creates every timeline; its **Review key events
first** checkbox chooses between the two ways to generate:

### 4.1 Review Key Events First (Recommended)

Use when:
- You care about realism, coherence, or fine control over events.
- You want to review/edit the key events before committing.

Steps:

1. Open **Console** and tick **Review key events first**.

2. Define your deviation:
   - Deviation date:
     - Choose a date in the allowed range (AD 1–2025).
   - Deviation description:
     - Write a concrete change, e.g.:
       - "The 1929 stock market crash is prevented by a coordinated central bank intervention."
   - Simulation years:
     - Choose how far into the future to simulate (e.g., 10–30 years).
   - Scenario type:
     - Select one:
       - local_deviation, global_deviation, reality_fracture, geological_shift, external_intervention
     - Use the examples picker to quickly pick strong inputs.

3. Draft the key events:
   - Click **Draft key events**.
   - Follow progress on the job page. When generation finishes, click **Open result** to review
     the key events across the chosen period. Unfinished drafts are listed in **Library →
     Skeletons**.

4. Review and edit events:
   Typical actions:
   - Edit: Refine descriptions for clarity or tone.
   - Add: Insert missing events that matter to your scenario.
   - Delete: Remove events that feel implausible or out-of-scope.
   - Events are kept in date order; change an event's date to move it.
   Recommended practices:
   - Keep cause-and-effect clear.
   - Maintain consistent geopolitical and technological logic.

5. Choose the report settings:
   - Choose Narrative Mode:
     - none → fastest, structured analysis only.
     - basic → single-pass narrative.
     - advanced_omniscient → high-quality, neutral third-person.
     - advanced_custom_pov → specify a custom perspective in the UI.
6. Approve and generate the full report:
   - **Approve & Generate** saves pending edits, approves the saved version, and starts generation.
   - Choose **Approve Skeleton** to save and approve now. Choose **Generate Full Report** when ready.
   - If you edit the skeleton again, review and approve the new revision before generating.
   - Follow progress on the job page, then click **Open result**.
   - Result:
     - A new timeline with at least one Generation:
       - 8-section analytical report.
       - Optional narrative.
       - Model metadata for transparency.

7. Explore your result:
   - Use the generation selector / timeline controls to inspect the period.
   - View both structured sections and narrative tabs.

### 4.2 Direct Generation (Faster, Less Control)

Use when:
- You want immediate results and trust the AI to handle structure.

Steps:

1. Open **Console** and leave **Review key events first** unticked.
2. Fill in:
   - Deviation date.
   - Deviation description.
   - Simulation years.
   - Scenario type.
   - Narrative mode.
3. Click **Generate timeline**.
4. Follow progress on the job page and click **Open result** to inspect the saved report
   and its narrative. You can extend the timeline from the report.

### 4.3 Following and retrying generation jobs

The job page shows each stage as it runs. Refreshing that page reconnects to the same job.
Ripple maps, novellas, audio and scripts, image prompts and gallery entries, and character profiles
also run as jobs. Open **View generation job** from the operation to follow its progress.

Open **Jobs** from the header to browse jobs by timeline. The newest activity appears first.
Expand a timeline to see its jobs, or filter by status. Each header shows the latest activity
and running, failed, and interrupted counts. New timelines and standalone drafts appear under
**Unsaved** until they are linked to a saved timeline. NotebookLM entries link to Audio Studio,
where NotebookLM jobs are managed. The Library continues to show running and interrupted jobs.

If the app stopped during generation, the next startup marks the job **Interrupted**.
Choose **Retry** on an interrupted or failed job to resume from its first unfinished stage.
Completed stages keep their results across retries.

Reports are saved before world-state extraction and Smart Search indexing. If either of
these stages fails, the job page shows the stage error and the saved report is still readable.

---

## 5. Working with Saved Timelines

Once you have timelines, manage them in the **Library**.

Key actions:

- Open a timeline:
  - Shows all Generations: you can switch between segments.
- Inspect a Generation:
  - Analytical sections (executive summary, politics, economics, etc.).
  - Narrative prose (if enabled).
  - Associated media (images, audio).
- Extend a timeline:
  - Click **Extend Chronicle** in the timeline view (or **Extend** in the Library card's menu).
    The same form opens with the timeline's details; enter the additional years.
  - With **Review key events first**: draft, edit and approve events for the new period, then
    generate the new Generation from them (**Draft key events**).
  - Without it: generate the new period immediately (**Extend timeline**).
- Delete:
  - Remove a timeline you no longer need (note: this is destructive).

Use extensions to follow long-term consequences without redoing the initial deviation.

---

## 6. Image Generation Workflow

Images help visualize your alternate history. The system uses prompt skeletons, then generates image URLs (e.g., via Pollinations.ai).

Typical flow (from a timeline):

1. Open a timeline and navigate to the Images tab or media section.
2. Generate image prompt skeleton:
   - Choose:
     - Target timeline (and optionally a specific Generation).
     - Number of images (e.g., 3–20).
     - Focus areas (political, economic, social, technological, military, cultural).
   - Click "Generate Image Prompts".
3. Review prompts:
   - Edit prompt text to:
     - Emphasize historical style, atmosphere, or key figures.
   - Adjust:
     - Titles, descriptions.
     - Event years.
     - Style notes (e.g., "sepia-toned 1920s photograph", "newsreel frame").
4. Approve the prompts and generate images:
   - **Approve & Generate** saves pending edits, approves the saved prompts, and generates the gallery.
   - Choose **Approve** to save and approve now, then **Generate Images** when ready.
   - Approve the new revision if you edit the prompts again before generating.
6. Browse and manage:
   - View images in a grid/lightbox.
   - Remove ones you don't like.
   - Regenerate prompts if needed (new skeleton).

Tips:
- Start with fewer prompts, refine language, then scale up.
- Keep stylistic notes consistent for a documentary-like feel.

---

## 7. Translation Workflow

If DeepL or LLM-based translation is configured, you can localize your content.

Supported concepts:
- Translating structured reports (all 8 sections).
- Translating narrative prose.
- Translating audio scripts.

Typical usage:

1. Configure translation:
   - Save your DeepL key on the DeepL card in **Settings → § I. Connections & Model**.
   - In **Settings → Advanced → § IV. Translation Usage**, choose the tier, switch translation on and watch your monthly usage. Or rely on LLM translation (where available).
2. In a timeline view:
   - Select target language from the language selector.
3. For a Generation:
   - Click:
     - **Translate Report** to translate the analytical sections, or
     - **Translate Narrative** on the narrative tab.
   - Choose the method: **DeepL** or **AI Translation**.
4. Review:
   - Translation appears with:
     - Method indicator (DeepL / LLM).
     - Option to show original text.
5. Retry / switch method:
   - Delete an existing translation (where supported).
   - Re-run with another method if you need different style/quality.

Guidelines:
- Use DeepL for fast, large-volume translations.
- Use LLM mode (if enabled) for nuanced or creative texts.

Supported languages: Hungarian, German, Spanish, Italian, French, Portuguese, Polish, Dutch, Japanese, Chinese.

---

## 8. Audio Content

The Audio Studio offers two independent pipelines for turning your scenario into audio. Both are accessible from the **Audio Studio** panel on any timeline.

### 8.1 Script + Google TTS

Full control over narration: generate a script, review it, then produce audio.

1. Open a timeline and scroll to the Audio Studio / Audio section.
2. Choose content:
   - Select which Generations or sections to base the script on.
3. Select a preset:
   - Documentary Narration
   - Two Participants Debate
   - Historical News Bulletin
   - Narrative Storytelling
4. (Optional) Add instructions:
   - e.g., "Emphasize economic impact and avoid technical jargon."
5. Generate:
   - Click "Generate Audio Script".
   - Wait for processing; review the resulting script.
6. Edit the script:
   - Adjust phrasing, length, or emphasis.
   - Select the language you want to generate.
7. Approve and generate audio:
   - **Approve & Generate** saves pending edits, approves the saved script, and starts audio generation.
   - Choose **Approve for Audio** to save and approve now, then **Generate Audio** when ready.
   - Approve the new revision after editing the script or a translation.
8. Playback:
   - Use built-in controls to play, pause, or scrub.
   - Regenerate or delete audio if not satisfied.

### 8.2 NotebookLM Audio

Uses Google's NotebookLM to generate a natural-sounding AI podcast discussion about your timeline. Two AI hosts genuinely discuss your content rather than simply reading it.

Requires: `nlm` CLI installed and authenticated. See [NotebookLM audio](SETUP.md#notebooklm-audio).

Audio Studio checks the CLI when it opens. Click **Re-check NotebookLM** after running `nlm login`.

Steps:

1. Open any timeline → **Audio Studio** → **NotebookLM** tab.
2. Select generations to include (reports and/or narrative prose).
3. Choose format:
   - **Deep Dive**: Two-host podcast exploring the alternate history in depth.
   - **Brief**: Concise summary of key events and implications.
   - **Critique**: Critical analysis examining strengths and weaknesses.
   - **Debate**: Two perspectives debating plausibility and consequences.
4. Set length and language options.
5. (Optional) Add focus instructions, e.g.:
   - "Focus on the economic consequences."
   - "Discuss as if you lived through these events."
6. Click **Generate NotebookLM Audio**.
7. Wait 5–20 minutes (Google processes this externally).
8. The finished audio appears in the Past Generations section when complete.

Comparison:

| | Script + Google TTS | NotebookLM Audio |
| --- | --- | --- |
| **Sound** | Narrated, documentary-style | Natural conversation between two AI hosts |
| **Formats** | 4 scripted presets | Deep Dive, Brief, Critique, Debate |
| **Control** | Full script editing | Focus instructions only |
| **Speed** | ~5–10 minutes | 5–20 minutes (processed by Google) |
| **Cost** | Free (with rate limit) | Free (uses your Google account) |
| **API key required** | Yes (Google TTS) | No — uses `nlm` CLI + your Google login |

---

## 9. Historical Figure Chat

Bring the people of your alternate timeline to life.

### 9.1 Detecting and Adding Figures

1. Open any timeline with at least one generation.
2. Find the **Historical Figures** panel.
3. Auto-detect:
   - Click **Scan Timeline** to automatically find historical figures mentioned in the content.
4. Add custom characters:
   - Click **Add Custom** and provide a name and biography.

### 9.2 Generating Profiles

1. Select a figure and click **Generate Profile**.
2. Set a cutoff year — the profile captures the character as they exist up to that point in your alternate timeline.
3. Wait ~30–60 seconds.
4. The profile includes: personality, beliefs, speaking style, and known relationships.

### 9.3 Chatting

1. Once a figure is **Ready**, click **Chat**.
2. Pick a year context for the conversation.
3. The figure responds in character — they only know what happened in your alternate world up to their year context.
4. Responses are grounded in actual timeline events via RAG retrieval.
5. Earlier conversations with the figure are listed under **Previous Conversations** when you
   click **Chat**: click one to resume it, or its trash icon to delete it. In a conversation,
   **End session** closes it (it stays readable), and the download icon exports it as Markdown.

Tips:
- Generate profiles at different cutoff years to capture character development over time.
- Use multiple figures to explore different perspectives on the same events.

---

## 10. Temporal Atlas

Explore all your timelines on a unified D3.js canvas.

1. Navigate to **Atlas** in the top navigation.
2. The canvas shows:
   - A main time axis with deviation point diamond medallions.
   - Colour-coded branching paths for each alternate timeline.
   - Animated floating rope branches with cursor interaction.
   - Particle animation showing causal energy propagation.
3. Click on any timeline branch or node to navigate to that timeline.

Use the Atlas to compare the scale and divergence of multiple timelines at a glance.

---

## 11. Ripple Map

Explore the causal web of your alternate history with an interactive force-directed graph.

1. Open any timeline and navigate to **Ripple Map** (or access it from the Atlas).
2. The graph shows:
   - Nodes coloured by domain (political, economic, social, technological, cultural, military).
   - Node size represents magnitude of the event.
   - Directional edges showing causal relationships between events.
3. Use the filter controls to:
   - Filter by domain.
   - Filter by confidence level.
   - Filter by generation.
4. Switch between **Linear** and **Radial** layout modes.
5. Click any node to open a detail panel with the event description and relationships.

Use the Ripple Map to understand how your deviation propagated through different domains of history.

---

## 12. Exporting and Importing Timelines

Use exports to back up, share, or move timelines between installations.

### 12.1 Export

1. Open the desired timeline.
2. Click **Export** in the timeline header.
3. The app downloads a `.devtl` file containing:
   - Deviation info.
   - All Generations and narrative content.
   - Approved skeleton snapshots with the revision and events used to generate each report.
   - Audio script text, revision, and approval state. Audio files are not included. Scripts with
     current approval can generate audio after import.
   - (Note: image binaries are not included; URLs are preserved.)

You can also export individual generations as Markdown from the generation view.

### 12.2 Import

1. Open the **Library** and click **Import**.
2. Select a `.devtl` file exported earlier.
3. Upload:
   - The system validates structure and creates a new local timeline.
4. Open:
   - You are redirected to the imported timeline with a new ID.

This is the recommended way to share complex scenarios.

---

## 13. Best Practices for High-Quality Scenarios

- Write sharp deviation statements:
  - Focus on one clear change.
  - Avoid overly broad or vague changes.
- Respect time and scope:
  - Choose simulation ranges that let consequences unfold without becoming incoherent.
- Use **Review key events first** for:
  - Classroom use.
  - Serious alternate history writing.
  - Content you plan to share or publish.
- Iterate:
  - If a result feels off:
    - Adjust the skeleton.
    - Regenerate only the affected segments.
- Track realism vs. speculation:
  - Use scenario types consistently to signal how "wild" the scenario is meant to be.

**Writing deviation descriptions.** Good: *"Archduke Franz Ferdinand's driver takes the correct
turn in Sarajevo"*, *"The Wright Brothers' first flight fails due to strong winds"*, *"Marie Curie
receives full credit for discovering radioactivity"*. Avoid the vague (*"Something happens in
1929"*), the too broad (*"All of World War 1 never happens"*) and dates outside AD 1–2025.

**Choosing simulation years.** 1–10 years: immediate effects in detail. 10–30: a balance of scope
and detail. 30–50: long-term implications, broader view.

**Narrative modes.** *None*: report only (fastest). *Basic*: a good balance. *Advanced
Omniscient*: best quality, neutral perspective. *Advanced Custom POV*: a perspective you write,
e.g. *"From the viewpoint of a journalist in Berlin"*.

**Images.** Start with 5–10 images; use focus areas for themed galleries; edit prompts before
generating; add style notes such as *"photorealistic 1920s documentary"*.

---

## 14. Choosing Models

Use the header’s connection button to test a provider and set a global model. To manage
multiple models, open **Settings → § I. Connections & Model** and click **Refresh models**. Choose
which models to enable and select a provider default, then click **Save enabled models**.
Use **Add by ID** if the provider list omits a model you need.

Use **Settings → Advanced → § III. Per-Agent Models** to choose an enabled model for
an agent. Agents without an override use the global model. If a refresh flags a model as retired,
review the affected settings and choose replacements yourself.

| Agent | Recommendation |
|---|---|
| Skeleton, Historian, Ripple Analyst | structure-heavy: capable reasoning models work well |
| Storyteller, Character Profiler | creative: better models give noticeably better results |
| Translator | needs a multilingual model; Gemini Flash and GPT models are reliable |
| Impersonator | conversational: small, fast models are fine and cheaper |

- **Starting point:** the Gemini Flash family has a generous free tier and a very large context
  window, which suits the long prompts this app sends.
- **Rate limits:** different Gemini Flash versions have separate quotas; if one is exhausted,
  switch the affected agent to another version.
- **Transient failures:** providers sometimes fail under load; wait a few minutes and retry. The
  terminal shows the detailed error.
- **OpenRouter** needs a small credit balance and reaches almost any major model; watch each
  model's context window and price.
- **Subscriptions** (Claude, OpenAI, Antigravity) work through CLIProxy: see
  [SETUP.md](SETUP.md#cliproxy-use-a-subscription-instead-of-an-api-key).
- **Claude through CLIProxy and the report agents:** with the Historian and Skeleton Historian,
  Claude can keep deliberating until it runs out of tokens without writing the report (the job
  fails with *"Model token limit … exceeded before any response was generated"*). Use a Gemini
  model for those two agents (Settings → Advanced → § III. Per-Agent Models); Claude works for
  the others.

### Context mode: Auto, Smart Search or Full Context

Set the default in **Settings → § II. Context & Index → Default context mode**; it is saved and survives a restart. The default is **Full Context** until you change
it (the `CONTEXT_RETRIEVAL_MODE` environment variable applies only while nothing is saved). The
create and extend form (its **Advanced: context mode** section) and a skeleton draft can choose a
mode for that one generation.

| Mode | Tokens | Quality | Best for |
|---|---|---|---|
| **Auto** | Smart Search when available, otherwise high | as the mode it used | letting the app decide |
| **Smart Search (RAG)** | very low (~90% fewer) | good; occasionally misses relevant context | cost-conscious use |
| **Full Context** | high | rich and consistent; may overwhelm small context windows | capable large-context models |

Full Context sends all historical sources for the period and never touches the vector store; for
an extension it does no search over the earlier generations. Smart Search needs the index and a
tested Google connection ([SETUP.md](SETUP.md#smart-search-index)).

An explicit choice is never changed silently. If Smart Search is chosen but unavailable, the form
says why, with a **Set up** link, and will not submit. If retrieval fails during a run, the request
stops with an error that names the cause and suggests Full Context or Auto, before any model is
called. Only **Auto** falls back to Full Context, and it says so.

Every generation records the mode requested, the mode used and, for an Auto fallback, the reason;
the report view shows them under "Historical context". A skeleton draft keeps the mode it was
created with; its report uses that mode unless you choose another on the draft page. `legacy` is an
accepted alias for `full`.

### Diagnostics

In **Settings → Advanced → § V. Diagnostics**: **RAG Debug Mode** logs retrieval details in the terminal (start with `./start.sh --debug` to see them); **Agent Prompt Logging**
saves every prompt to `backend/data/agent_prompts/`. Both are saved, apply at once and survive a restart. **Reset creative work** (§ VI. Data Management) resets your data.

---

## 15. Troubleshooting (User-Facing)

If something doesn't work as expected:

- No response / endless loading:
  - Check backend terminal for errors.
  - Confirm the API is reachable at http://localhost:8000/api/health.
- Empty or broken UI:
  - Refresh the page.
  - Confirm the launcher's terminal (or `npm run dev` in development) is still running.
- Generation failures:
  - Open the job and check **Show error** for the failure reason. After resolving the issue,
    choose **Retry** to resume.
  - Verify your LLM provider configuration (Settings page).
  - Ensure API keys are valid and not rate-limited.
  - *"Model token limit … exceeded before any response was generated"*: the model spent its whole
    output budget without answering. Switch that agent to another model (see
    [Choosing Models](#14-choosing-models)).
- Translation errors:
  - Confirm DeepL or LLM translation is enabled.
  - Check error messages or backend logs.
- NotebookLM Audio not appearing:
  - Check that the `nlm` CLI is on the backend's PATH. Run `nlm login` if sign-in is required.
  - Click **Re-check NotebookLM** in Audio Studio.
  - Note: generation takes 5–20 minutes; check Past Generations after waiting.
- CLIProxy generation fails:
  - Confirm `./cli-proxy-api` is running in a terminal (from the `cliproxyapi` folder).
  - If the session has expired, re-authenticate with your provider: `./cli-proxy-api -antigravity-login`, `-claude-login`, or `-codex-login`.
  - Check the CLIProxy connection in the header's **Connect** dialog.
- Historical Figure Chat not responding correctly:
  - Ensure the timeline has at least one generation with content.
  - Try regenerating the figure's profile.

For setup problems see [SETUP.md → Troubleshooting](SETUP.md#troubleshooting); for persistent
issues, [GitHub Issues](https://github.com/szilac/DeviationEngine/issues).

---

## 16. Quick Reference: Common Flows

- "I want a polished, realistic alternate history":
  - Console with **Review key events first** → edit → **Approve & Generate** → Advanced Omniscient narrative → Optional images + translations.
- "I need a quick draft idea":
  - Use direct generation with Basic or None narrative.
- "I want visuals and audio for a class or video":
  - Generate timeline → Add images via Image tab → Create Audio Script → Generate TTS → Export timeline.
- "I want a natural-sounding podcast about my scenario":
  - Generate timeline → Audio Studio → NotebookLM tab → Deep Dive format → wait 5–20 minutes.
- "I want to interview a historical figure from my alternate world":
  - Open timeline → Historical Figures panel → Scan Timeline → Generate Profile → Chat.
- "I want to see how all my timelines relate to each other":
  - Navigate to Atlas → browse the branching visualisation.
- "I want to understand the causal chain of my scenario":
  - Open timeline → Ripple Map → filter by domain or generation.

---

## 17. World-State Continuity Snapshots

New direct and skeleton-based reports can save an advisory world-state snapshot.
It accumulates entity statuses and directional relationships across reports: omitted
facts remain, and explicitly ended relationships remain recorded as inactive.
Extensions include the full structured record in direct report prompts, skeleton
planning prompts, and skeleton report prompts. Approved skeleton events remain
authoritative; explicit changes should explain the transition.

Configure **World State Extractor** in the existing per-agent model settings. Without
an override it uses the global model configuration, independently of the historian's
override. Extraction starts after the report is saved and has its own time budget,
including model creation and retries. Extraction failure, invalid output, or timeout leaves
the report readable and marks the world-state stage failed.

Only the immediately preceding generation's valid snapshot is carried forward.
A missing snapshot breaks the accumulation chain: the next report uses existing
prose/RAG context and can start a new snapshot. There is no backfill of old reports,
so older facts absent from that report cannot be recovered automatically. Facts are
not pruned; prompt size grows with the timeline.

This version preserves snapshots in `.devtl` export/import and accepts older files
without them. Older app versions may discard the optional field. Snapshots are
extracted from generated prose, not independently verified historical truth, and
prompt constraints do not guarantee model consistency. Real-model extraction quality
has not been verified by the deterministic implementation tests.
