DrugDesign v2.0.0 — AI Research Studio
======================================
Windows 10/11 x64 • Standalone DrugDesign_v2.exe (built as DrugDesign.exe)

QUICK START
-----------
1. Download DrugDesign_v2.exe from DrugDesign_Windows_App in Google Drive.
2. Run it from a writable local folder. Python is not required.
3. Open Settings -> AI Providers. Select a preset or Custom, enter Base URL,
   API key and Model ID, enable AI requests, and Save Provider.
4. Test Connection sends a small request to your selected model. Fetch
   Available Models is optional; manual Model ID entry always works.
5. Open Design Studio, select cancer/subtype and an explicit target or
   Auto-Select Optimal Target (AI), set constraints, and Generate with AI.
6. Review every proposal, cited source, structure and local verification note.

This build is not code-signed. Windows may display a SmartScreen warning.
Verify the download's SHA-256 against the supplied release report before use.
Do not disable system security or run an untrusted executable.

WHAT CHANGED FROM V1
--------------------
* Removed the local heuristic/random sequence generator and composite affinity,
  stability and PK scores. Designs now require a configured AI endpoint/model.
  Failed API calls never fall back to local candidate generation or filler.
* Dynamic Target Receptor / Biomarker selection, Auto-Select and Custom Target.
* Structured scientific JSON proposals, full biochemical rationale, scaffolds,
  literature references, modification/linker/chelator/isotope explanations.
* Integrated Design Chat includes form constraints and prior candidates.
  Conversational design/refinement JSON passes the same local validation.
* Database Assistant proposes structured entries. Editable preview plus explicit
  approval is required. Allowed-field checks, RDKit validation and atomic
  all-or-nothing insertion protect the SQLite database.
* Database columns are interactive/resizable, use pixel scrolling, sensible
  initial widths and complete cell tooltips. The collapsible Detail Inspector
  shows every field and includes 2D and 3D views.
* Fixed recursive language-combo signals that could hang theme/language
  changes. Retranslation preserves page identities, form state and selections;
  it never reloads SQLite or reconstructs the widget tree. English/Persian
  layout switching uses LTR/RTL and Segoe UI/Vazirmatn fonts. Scientific terms
  and some assistant/administrative labels remain English in Persian mode.
* Cached light.qss/dark.qss, slate/teal styling, SVG sidebar icons, molecular
  helix logo, title-bar/About icon and embedded Windows executable icon.
* Background QThreadPool workers for provider requests, initial database seed,
  queries, CRUD, imports/exports, descriptors, RDKit 2D drawing and 3D embedding.
  Stale structure/database results are discarded. Closing waits asynchronously
  for finite background requests instead of destroying active Qt receivers.

SUPPORTED PROVIDERS
-------------------
OpenAI, Anthropic (native Messages), Google Gemini (native generateContent),
OpenRouter, DeepSeek, Groq, Together AI, Mistral, xAI, Fireworks AI, Perplexity,
Ollama, LM Studio and any Custom OpenAI-compatible chat endpoint.

The OpenAI-compatible Base URL normally ends in /v1 (not /chat/completions).
For Anthropic use https://api.anthropic.com/v1 and for Gemini use
https://generativelanguage.googleapis.com/v1beta. Presets supply editable
example models, not a guarantee of availability. Each provider/account may
have different model access, quotas, token limits or extra API requirements.

Custom provider name, Base URL, masked key with show toggle, editable model
combo, model discovery, JSON HTTP headers, temperature, max tokens and timeout
are supported. Connection testing reports status and latency in the background.
Discovery may not be offered by a provider; enter a model manually instead.
Remote endpoints require HTTPS. HTTP is allowed only for loopback local servers.
Redirects are refused to avoid forwarding credentials to another origin.

On your Windows desktop, localhost refers to your own local Ollama/LM Studio
server. Those servers and their model weights are not bundled in this download.

SCIENTIFIC VALIDATION AND IMPORTANT LIMITS
-----------------------------------------
This software proposes research hypotheses, NOT experimentally validated drugs,
clinical recommendations or proof of receptor binding. An AI requirement does
not guarantee scientific correctness. No browsing/retrieval tool is built into
these assistants. AI references may be wrong and MUST be checked independently.

* RDKit parses/sanitizes AI SMILES, rejects disconnected/oversized constructs,
  and computes structure-based MW, formula, logP and related descriptors.
* For exact standard, linear, unmodified, free-terminal peptide sequences,
  RDKit builds the molecule locally and Biopython computes pI, net charge at
  pH 7.4, GRAVY and instability index. A conflicting supplied SMILES is rejected.
* For modified, cyclic, D/nonstandard or conjugated peptides, generic standard
  ProtParam estimates are NOT presented as exact values: unsupported pI/charge/
  GRAVY/instability fields are null and the reason is displayed. Reliable MW
  requires a complete valid SMILES. No guessed or fabricated numbers fill gaps.
* RDKit sanitation does NOT prove an AI SMILES matches its declared modified
  sequence, stereochemistry, conjugation attachment site, metal coordination,
  receptor pharmacology or chelator/isotope compatibility. Expert review is
  mandatory. Modified-construct length constraints may need manual checking.
* 3D uses seeded ETKDG and MMFF/UFF relaxation; it is an illustrative conformer,
  not docking, a bound pose or an ensemble. Embedding is bounded and limited to
  500 heavy atoms. The interactive viewer requires a working OpenGL driver.
* Invalid candidates are rejected, with reasons. Fewer candidates than requested
  may be returned. The application never pads the list to simulate success.

PRIVACY AND STORAGE
-------------------
Your selected design form, relevant curated target/linker/chelator data and chat
context are sent to the endpoint you configure. Follow your institution's data
policies; do not send confidential patient data or unauthorized compounds.

Windows writable data: %APPDATA%\DrugDesign\
  drugdesign.db       persistent SQLite records (v1 databases reused)
  ai_settings.json    provider configuration and DPAPI-encrypted secrets
  ui_prefs.json       appearance preferences

API keys AND custom headers are encrypted using Windows DPAPI for your Windows
account. They are not portable to another user account. On non-Windows source
runs credentials are session-only and never persisted as plaintext. Legacy v1
plaintext API keys are migrated when settings load. Chats are in-memory only;
export design reports explicitly if you want to keep proposals.

EXPORTS
-------
JSON, CSV, SDF (available validated structures only), HTML and PDF. Reports
include rationale, computed descriptors and scientific limitations. SDF fails
clearly if no valid structures exist. No fabricated ranking scores are emitted.

SOURCE / VERIFICATION
---------------------
Python 3.11 + PySide6 + RDKit + Biopython + SQLite + pyqtgraph/OpenGL + ReportLab.
main.py                         app entry and --selftest
DrugDesign.spec                 one-file Windows packaging with custom icon
.github/workflows/windows-build.yml
                                Windows tests, build and packaged smoke test

drugdesign/ai_client.py          native/compatible protocols and DPAPI storage
drugdesign/engine.py             strict AI JSON contract and local verification
drugdesign/db.py                 curated seed, CRUD and approved batch insertion
drugdesign/ui/workers.py         retained workers and queued GUI-thread callbacks
drugdesign/ui/chat_panel.py      collapsible context-aware conversations
drugdesign/ui/page_design.py     form, target catalog, proposals and exports
drugdesign/ui/page_databases.py  interactive tables, inspector, assistant preview
drugdesign/ui/pages_misc.py      provider configuration, overview and About
drugdesign/ui/structure_view.py  asynchronous RDKit 2D/3D calculations
drugdesign/assets/               logo.svg, DrugDesign.ico, icons, cached QSS

Development:
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt pytest pyinstaller
  .venv\Scripts\python -m pytest tests -q
  .venv\Scripts\python main.py
  .venv\Scripts\pyinstaller --noconfirm DrugDesign.spec
  dist\DrugDesign.exe --selftest

Self-test log: %APPDATA%\DrugDesign\drugdesign_selftest.log
Tests use explicitly labeled transport fixtures, never production fallback data.
Local HTTP tests cover compatible, Anthropic and Gemini request formats. Without
provider credentials, live commercial-provider correctness is NOT claimed.
GPU interaction, screen readers, real high-DPI monitors and all third-party
provider/account combinations need additional machine-specific acceptance tests.
