DrugDesign v3.0.1 — Research-first peptide & radiopharmaceutical studio
====================================================================

START
-----
Windows 10/11 x64: download DrugDesign_v3.exe, then run. No Python needed.
Settings -> AI Providers: select provider, Base URL, Model ID and API key;
enable AI requests, Save Provider, then Test Connection. The executable is
unsigned: verify its release checksum before trusting a download.

CORRECT ENDPOINTS
-----------------
Gemini native: provider gemini, protocol auto/gemini,
  Base URL https://generativelanguage.googleapis.com/v1beta
  Model ID gemini-2.5-flash (models/ prefix is cleaned automatically).
  Request: /models/{model}:generateContent?key={key}; native JSON.
Gemini OpenAI-compatible: provider gemini, protocol auto/openai,
  Base URL https://generativelanguage.googleapis.com/v1beta/openai
  Same cleaned Model ID; /chat/completions, Bearer key, compatible JSON.
OpenAI-compatible/custom: your API root, usually ending in /v1.
  Pasted /chat/completions and trailing slashes are normalized, not doubled.
Anthropic: https://api.anthropic.com/v1, protocol auto/anthropic.
Presets also cover OpenRouter, DeepSeek, Groq, Together, Mistral, xAI,
Fireworks, Perplexity, Ollama and LM Studio. Model availability is account-
specific. Fetch Models is optional; manual model entry is always supported.

RESILIENCE AND DIAGNOSTICS
-------------------------
* Shared builder for designs, chats and minimal "Say OK" five-token pings.
* Up to three retries after HTTP 429/503, exponential backoff plus jitter.
  Retry-After seconds/HTTP dates are respected. A wait above 120 seconds is
  surfaced instead of retrying early; resolve quota or retry later.
* Every AI request, including tests/model discovery, is serialized through a
  shared gate. Configurable cooldown defaults to 3 seconds; increase it for
  restrictive free tiers. A provider's exhausted quota cannot be fixed locally.
* Expand Request diagnostics for exact status, masked requested URL and raw
  provider response (redacted; bounded to 16,000 error-body characters).
* requests.Session(trust_env=True) uses environment/Windows system proxy
  discovery. TLS verification remains enabled; redirects never forward keys.
  VPN/firewall/certificate policies may still block access. Configure approved
  system proxies/CA trust; do not disable TLS verification.
* 404 is not retried: an invalid/unavailable model or wrong service root must
  be corrected. 429/503 may still persist after retries; no success is invented.

STRICT TOKEN OPTIMIZATION
-------------------------
Designs query only selected-target context (up to 3 matching target summaries),
4 PK-relevant linker summaries and 4 application-relevant chelator summaries.
No complete database tables, large SMILES, descriptors or full rationale dumps
are injected. Chat uses at most three concise candidate summaries.

Wire output uses compact JSON keys. Per-task completion limits:
  design 6000; database 2200; conversational chat 1800; connection test 5.
The configured global limit may lower these limits. Design batches are 1–10
candidates; smaller batches reduce truncation and cost. Incomplete responses
are reported, not accepted/cached as complete scientific output.

History keeps four recent exchanges, with older user intents in an extractive
2-sentence rolling summary. Oversized individual messages are visibly clipped;
the complete prompt has a hard 20 KB UTF-8 budget and fails before sending if
it cannot fit. Summarization itself never incurs another model request.

Token badges in chat and status bar use exact provider-reported prompt and
completion counts. Session total excludes local cache hits; missing counts
are shown as unreported, not guessed. Gemini thinking and Anthropic cache
input counters are included when reported. Failed calls can incur unreported
provider billing: the UI does not claim to be an invoice or quota meter.

Use Cached reuses an identical endpoint/model/context request. Force Regenerate
bypasses both research and AI cache reads and refreshes the result cache.
Structured design reruns do not inject previous design history, so identical
form reruns really can hit cache. Contextual chat requests intentionally change
when conversation history changes.

SQLite cache: %APPDATA%\DrugDesign\ai_cache.sqlite3
  AI TTL 7 days; search TTL 24 hours; at most 250 responses combined.
  Keys are SHA-256 hashes; plaintext prompts and credentials are not stored.
  Scientific responses/abstracts ARE stored locally unencrypted. Clear Cache
  in Settings removes these records. Consider proprietary-data policies.

LIVE SCIENTIFIC AND WEB SEARCH
------------------------------
Both tabs have Enable Web & Literature Search and Search Only (no AI tokens).
PubMed E-utilities and Europe PMC require no key. General web defaults to a
zero-key DuckDuckGo HTML search, with a Bing RSS fallback on bot challenges. Settings optionally supports Tavily, Serper
or Brave with a separately encrypted search key. General search engines may
rate-limit or present bot challenges; partial failures are shown explicitly.
Search snippets/metadata are not proof of a chemical or therapeutic claim.

Only 3–5 deduplicated sources are retained for model context, bounded to
2800 UTF-8 bytes of titles/key abstract excerpts (roughly 600–800 English
model tokens, tokenizer-dependent). Actual counts come from provider usage.
Source URLs/IDs and backend failures are displayed. These excerpts are
truncations of real retrieved abstracts/snippets, not fabricated summaries;
sequence motifs may be visible when present in the retrieved abstract, but
full-text methods/supporting data are not automatically extracted.

DESIGN: RESEARCH FIRST, THEN PROPOSE
-----------------------------------
Select cancer, subtype, explicit receptor or AI Auto-Select, and constraints.
Search retrieves evidence first when enabled, broadening restrictive queries.
Missing sources/PMIDs or empty/unknown references NEVER reject a structurally
valid candidate. Such candidates show "De Novo / Needs Literature Verification"
and "De novo hypothesis". Real author/year/PMID are requested only when known;
invented/unmatched IDs are never presented as retrieved evidence. An enabled
AI endpoint is always required for sequence generation: no local generator.

AI describes the peptide/full construct, parent (or empty for de novo), changes,
biochemical rationale, chelator/isotope and uncertainties.
Local checks reject unchanged normalized reference/parent notation and known
clinical labels (e.g. c(RGDfK), Pentixafor, RM2, TATE). These are conservative
text checks, not a novelty, patent, stereochemical-identity or efficacy proof.
Predicted improvements remain hypotheses requiring experiments.

Design Chat uses the same source/originality/chemistry verifier for structured
refinements. Ask explanatory questions or request candidate modifications.
Source IDs verify that papers were retrieved, NOT that a paper supports every
AI interpretation. Always inspect the original publication independently.

DATABASE EXPANSION
------------------
Ask the Database Assistant, review "Preview & Add to Database", then approve.
Explicit "linker" or "chelator" requests select that destination automatically.
TXA -> Tranexamic acid, IPBA -> 4-(p-iodophenyl)butyric acid, DOTA, NOTA and
Macropa resolve automatically via PubChem. SMILES, IUPAC, synonyms and properties
are retrieved; MW/LogP/formula are recalculated locally by RDKit, never taken
from model estimates. The assistant never requires manual SMILES/MW/LogP.
If offline, curated built-ins are clearly flagged NEEDS VERIFICATION. The TXA
offline record specifies connectivity only (trans stereochemistry unresolved).
Unknown compounds without a resolvable identity are not guessed. Try their full
name. Nonchemical claims still require actual source IDs. The read-only preview
shows calculated properties and a 2D structure. Nothing is inserted until human
approval; edited proposals must be resolved again. Approved batches are atomic.

BOUNDED TOOL AGENT / CHAT
------------------------
Both chats can use a compact model-generated tool plan. Maximum four autonomous
tool steps: PubMed/Europe PMC/general web, PubChem, UniProt sequences/domains,
RCSB PDB metadata, parameterized read-only SQLite lookup, RDKit and Biopython.
Database batch resolution reserves one of these stages (up to five records).
Explicit compound requests take a shorter direct PubChem -> RDKit path.
At most four compact tool snippets (~700 English tokens, tokenizer-dependent)
and five source links are retained, never a full database. Search off disables
public research tools. Live stage labels and all expensive work use workers.
The plan uses a separate 500-token output cap; design chat shares the 6000-token
design budget. Markdown emphasis/tables and mixed Persian/English direction are
rendered richly. Raw/fenced candidate JSON (even surrounded by prose) is hidden,
validated through the same engine and loaded into the Design Studio table.
The first candidate is selected automatically with rationale and peptide 2D/3D.
Malformed candidate JSON is hidden and requests regeneration, not partially used.

LOCAL CHEMISTRY / UI
--------------------
Peptide SMILES are built LOCALLY from the explicit peptide sequence with RDKit
MolFromSequence or modification/D-aware residue assembly. Model estimated_smiles
are ignored: they cannot replace a peptide with a linker fragment. All standard
residue assemblies are regression-checked against RDKit. Historical Arg/DArg
connectivity is corrected narrowly without reseeding user databases.
Conjugate designs show peptide-component structures/descriptors, NOT falsely
certified complete conjugates; linker/chelator attachments remain unresolved.
RDKit validates SMILES and computes structure-based descriptors. Biopython
computes pI, charge pH 7.4, GRAVY and instability for exact standard linear
free-terminal peptides. Unsupported modified/cyclic peptide ProtParam values stay null
rather than using misleading projections. Valence sanitation does not prove
sequence-to-structure identity, receptor specificity or clinical suitability.
Automatic background 3D ETKDG/MMFF/UFF conformers are illustrations, not docking/bound-state proof;
interactive rendering requires a working OpenGL driver.

Database columns remain resizable, with complete tooltips and a collapsible
record/2D/3D inspector. Cached light/dark QSS and signal-guarded EN/FA RTL
switching retain page widgets. Some scientific/admin text remains English.
Network, database, search, validation and structure jobs run off the GUI thread.
Closing waits asynchronously for finite worker requests to finish.

SECURITY / PRIVACY
------------------
Windows credentials, custom headers and optional search key use account-bound
DPAPI encryption in ai_settings.json. Non-Windows secrets are session-only.
Search queries go to the chosen public research/search services. Selected
context and excerpts go to the configured AI endpoint. Never submit patient
identifiers or confidential compounds without institutional authorization.
Endpoint/model availability, third-party factual accuracy and global novelty
cannot be guaranteed by this application. RESEARCH USE ONLY.

SOURCE / BUILD / VERIFICATION
----------------------------
main.py --selftest: packaged local smoke report at
%APPDATA%\DrugDesign\drugdesign_selftest.log
scripts/check_live_research.py: separate real-network PubMed/Europe PMC/DDG
acceptance probe; it never substitutes fixtures for live results.

Core modules:
  ai_client.py       normalized protocol builders, secure settings, cache/usage
  network.py         proxies, bounded HTTP, retries, cooldowns, redaction
  token_engine.py    compact context/history, SQLite cache, token ledger
  literature.py      live search, source IDs, PubChem chemical identity
  engine.py          research-first original proposal and local verification
  research.py        shared database/design chat workflows
  agent.py           bounded tool planning and UniProt/RCSB/SQLite tools
  compounds.py       PubChem/built-in identity resolution and approved batches
  peptide_builder.py local peptide molecule construction and descriptor scope
  ui/ai_widgets.py   expandable diagnostics and live token badges

Python 3.11:
  pip install -r requirements.txt pytest pyinstaller
  python -m pytest tests -q
  python main.py
  pyinstaller --noconfirm DrugDesign.spec

PyInstaller builds DrugDesign.exe with the custom icon; Drive delivery names
it DrugDesign_v3.exe. Source, README and validation report accompany the build.
No production fallback sequences, credentials or fabricated evidence are bundled.
