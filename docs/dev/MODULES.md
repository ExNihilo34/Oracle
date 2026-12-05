# Module contracts (for contributors)

Each module below has a fixed public API so modules can be built and tested independently;
`oracle/app.py` wires them together. Read `oracle/schema.py`, `docs/ARCHITECTURE.md`,
`docs/API.md` and the research notes in `docs/dev/research/` first.

## Rules for everyone

* Python ≥ 3.10 syntax (the Windows build uses 3.12). `from __future__ import annotations` at the
  top of each module. Type hints on public functions.
* Runtime dependencies: `aiohttp`, `pystray`, `Pillow`, `segno`, and nothing else without a good
  reason (each one ends up inside Oracle.exe). Dev: `pytest`, `pytest-asyncio`
  (asyncio_mode = auto), `ruff`, `pyinstaller`. Everything else: stdlib. Windows APIs via
  `ctypes` / `winreg` (no pywin32). A new dependency goes into `requirements.txt` and
  `pyproject.toml` (oldest version that works) and `requirements-lock.txt` (the exact version CI
  and the release build install).
* Setup: `python -m venv .venv`, activate it, `pip install -r requirements-dev.txt`. Before a
  pull request run `pytest -q` (or `pytest tests/test_<module>.py -q` while working) and
  `ruff check .`; CI runs both, on Linux and on Windows.
* `oracle/schema.py` (the JSON shapes and the `Backend` protocol) and `oracle/config.py` (the
  config keys and file names) are shared by every module, the web app and the iPhone app. A
  change there is a change to the contracts in this file and in `docs/API.md`: update them in
  the same pull request.
* Windows-only code must import cleanly on Linux (guard with `sys.platform == "win32"`) and have
  a working fallback, so the test suite runs on Linux. Windows code paths are additionally run
  by CI on a Windows runner, so write them carefully (exact registry paths, ctypes signatures).
* Start external programs only through `oracle.procutil` (`run`, `run_async`, `hidden_kwargs`,
  `Job`), so no console window flashes on Windows.
* User-facing text (errors that reach the UI, statuses) is plain English for a non-technical
  person: what happened and what to do next. Raise `schema.UserError(message)` for those.
* asyncio everywhere that does I/O. No blocking calls on the event loop for more than ~50 ms
  (use `asyncio.to_thread` for file scans, registry reads, subprocess.run).
* Logging: `log = logging.getLogger(__name__)`. Never log tokens or keys.
* Tests go in `tests/test_<module>.py`. Use `tmp_path`; never touch real user folders.

---

## oracle/config.py
`Paths` (`Paths.default()`, `Paths.standard()`, `Paths.at(dir)`, `.ensure()`), `custom_home()`,
`ConfigStore(path)` with `.get()` (deep copy), `.update(fn)` and `.refresh()` (while config.json
can't be read, `.unreadable` is True and the defaults stand in, never written over the file;
`refresh()` reads it again and returns True once the config is the file's; model folders saved
with variables, `%USERPROFILE%\AI`, are filled in as the file is read), `default_config()`,
`default_settings()`, `normalize()`, `write_json_atomic`, `write_bytes_atomic`, `read_json`,
`DEFAULT_PORT=8484`, `DEFAULT_CLASSIC_PORT=8485`, `ENV_HOME="ORACLE_LOCALAI_HOME"`,
`LEGACY_ENV_HOME="ORACLE_HOME"`. Config keys: `settings`, `lastModelId`, `models`
(id → ModelSettings), `engine` {tag, backend, serverPath, installedAt, lastUpdateCheck, latest,
note},
`port`, `classicPort`, `installedVersion`, `downloaded` (ids `user/repo:QUANT` of the models Oracle
downloaded into llama.cpp's cache, without duplicates; the app keeps it in step with the router's
list).
`Paths` fields: `data_dir`, `config` (config.json), `devices` (devices.json), `preset`
(presets.ini), `key` (internal.key), `hardware` (hardware.json), `models_cache`
(models-cache.json), `remote_state` (remote.json: the port last shared through Tailscale),
`chats_dir`, `logs_dir`, `engine_dir`, `temp_dir`. Every file Oracle keeps in the data folder is a
field here: `custom_home()` uses these names to tell an old ORACLE_HOME data folder from someone
else's.
```python
Paths.default() -> Paths   # custom_home() if set, else Paths.standard()
Paths.standard() -> Paths  # the per-user folder, ignoring the environment: %LOCALAPPDATA%\Oracle on
                           # Windows, ~/Library/Application Support/Oracle on macOS, $XDG_CONFIG_HOME
                           # (or ~/.config)/<APP_ID> elsewhere
def custom_home() -> str   # ORACLE_LOCALAI_HOME; else ORACLE_HOME, but only if that folder doesn't exist
                           # yet or holds nothing but Oracle's own files (Oracle Database and Instant
                           # Client set ORACLE_HOME to their program folder); else "" (standard folder)
```

## oracle/procutil.py
`hidden_kwargs()`, `run(args, timeout)`, `await run_async(args, timeout, env, cwd) -> (code, output)`,
`Job(kill_on_close=True)` with `.assign(pid)`, `.terminate()`, `.close()`; `app_job()`.

## oracle/hardware.py
```python
async def detect() -> Hardware            # never raises; partial info is fine
def recommend_backend(hw: Hardware) -> str  # "cuda": NVIDIA (compute capability 5.0+ or unknown);
                                            # "vulkan": AMD, Intel Arc / discrete Intel, older NVIDIA;
                                            # else "cpu" (also plain Intel integrated graphics, and macOS)
def summary(hw: Hardware) -> str          # "NVIDIA GeForce RTX 4070 (12 GB) · 32 GB RAM"
def parse_nvidia_smi_csv(text: str) -> list[GPU]   # --query-gpu=name,memory.total,memory.free,driver_version,compute_cap --format=csv,noheader,nounits (MiB)
def parse_nvidia_cuda_version(text: str) -> str    # "CUDA Version: 13.0" in plain `nvidia-smi` output -> "13.0"
def load_cached(path) -> Hardware | None ; def save_cache(path, hw) -> None
```
Windows: RAM via `GlobalMemoryStatusEx` (ctypes, set dwLength); CPU name from registry
`HKLM\HARDWARE\DESCRIPTION\System\CentralProcessor\0\ProcessorNameString`; cores/threads via
`os.cpu_count()` (+ `GetLogicalProcessorInformationEx` optional); GPUs from the display class key
`HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0000..00NN`
(skip the `Properties` subkey; read `DriverDesc`, `HardwareInformation.qwMemorySize` (QWORD, or
REG_BINARY little-endian), fallback `HardwareInformation.MemorySize`, `MatchingDeviceId`
(`VEN_10DE` nvidia, `VEN_1002` amd, `VEN_8086` intel)); skip "Microsoft Basic Display Adapter",
"Microsoft Remote Display Adapter", Parsec/virtual adapters. NVIDIA details (exact VRAM, free
VRAM, driver, compute capability, max CUDA version) from `nvidia-smi.exe` (PATH,
`C:\Windows\System32\nvidia-smi.exe`, `%ProgramW6432%\NVIDIA Corporation\NVSMI\nvidia-smi.exe`)
with a 5 s timeout; merge by name. Integrated GPU: Intel without "Arc" in the name, AMD
"Radeon(TM) Graphics"/"Radeon Graphics"/"Vega N Graphics" style names, or VRAM < 1 GiB.
Linux: `/proc/meminfo`, `/proc/cpuinfo`, `nvidia-smi` if present. macOS: `sysctl`.

## oracle/engine.py
```python
@dataclass class Asset: name: str; url: str; size: int
@dataclass class Release: tag: str; published_at: str; assets: list[Asset]
    older: list[Release]   # the other recent releases with a build for this PC, newest first (from
                           # latest()); install() uses the newest one that has the chosen build when
                           # this release doesn't (its files may still be uploading)
@dataclass class Installed: tag: str; backend: str; dir: Path; server_path: Path

class Installer:
    def __init__(self, engine_dir: Path, temp_dir: Path, session_factory=None,
                 api_base="https://api.github.com", repo="ggml-org/llama.cpp",
                 platform: str = sys.platform, machine: str = platform.machine())
    async def latest(self) -> Release
    async def install(self, rel: Release, backend: str, hw: Hardware,
                      progress: Callable[[int, int, str], None] | None = None) -> Installed
    def list_installed(self) -> list[Installed]     # newest first
    def prune(self, keep: int = 2) -> None
def select_assets(rel: Release, backend: str, hw: Hardware, platform: str, machine: str) -> tuple[list[Asset], str]
def backends_for(hw: Hardware) -> list[str]           # offered backends, best first
def server_binary_name() -> str                       # "llama-server.exe" on Windows
def find_existing() -> list[Path]                     # PATH, winget %LOCALAPPDATA%\Microsoft\WinGet\Packages\ggml.llamacpp_*, C:\llama.cpp, ~\llama.cpp
async def version(server_path: Path) -> str           # parse `--version` ("version: 1.1.1-dev (build 12939, commit abc)" -> "b12939"; the older "version: 12939 (abc)" too)
async def list_devices(server_path: Path) -> list[str]  # `--list-devices`, lines like "CUDA0: NVIDIA ... (12281 MiB, 11000 MiB free)"; [] for "(none)"
async def supports_router(server_path: Path) -> bool    # `--help` mentions --models-preset
def vc_runtime_ok() -> bool                            # Windows: vcruntime140.dll, vcruntime140_1.dll, msvcp140.dll in System32; True elsewhere
VC_REDIST_URL = "https://aka.ms/vc14/vc_redist.x64.exe"
```
Release lookup (see research notes!): `GET /repos/{repo}/releases?per_page=15` (headers
`User-Agent: Oracle/<version>`, `Accept: application/vnd.github+json`; no auth, except that when
the environment variable `ORACLE_GITHUB_TOKEN` (`GITHUB_TOKEN_ENV`) is set, as in CI, it is sent as
`Authorization: Bearer <token>` to the GitHub API only: never with downloads, never logged, and
removed from the environment of the llama.cpp programs Oracle runs) and take the newest entry
whose tag matches `^b\d+$` and that has a `-bin-win-` asset; for non-Windows platforms the
matching `-bin-ubuntu-`/`-bin-macos-` assets. The other matching releases go into `Release.older`.
Handle 403/429 rate limits with a clear message.
Asset patterns: `llama-{tag}-bin-win-cpu-x64.zip`, `...-win-vulkan-x64.zip`,
`...-win-cuda-{X.Y}-x64.zip` + `cudart-llama-bin-win-cuda-{X.Y}-x64.zip` (no tag in the name!),
`...-win-rocm-{X.Y}-x64.zip` (backend name "hip"), `...-win-sycl-x64.zip`, arm64 variants. Match with
regexes. CUDA choice: highest CUDA build whose major.minor ≤ the driver's CUDA version
(GPU.cuda); if compute capability < 7.5 or driver CUDA < 13.0 use the highest 12.x build; unknown
driver → highest 12.x. Download with resume (HTTP Range into temp_dir/<name>.part), verify size,
extract to `engine_dir/<tag>-<backend>.partial/` with zip-slip protection, flatten a single
top-level folder, merge the cudart zip into the same folder, run `version()` to verify, then
rename to `engine_dir/<tag>-<backend>/`. On failure keep the old install and raise
`UserError` with a plain-English reason. `progress(done, total, message)` messages such as
"Downloading llama.cpp (CUDA build) 120 / 235 MB".

## oracle/gguf.py
```python
@dataclass class GGUFMeta:
    arch: str = ""; name: str = ""; basename: str = ""; size_label: str = ""; finetune: str = ""
    type: str = ""            # general.type ("model", "mmproj", "adapter", ...)
    file_type: int = -1       # general.file_type
    context_length: int = 0   # <arch>.context_length
    expert_count: int = 0     # <arch>.expert_count (MoE if > 0)
    block_count: int = 0
    has_chat_template: bool = False
    is_projector: bool = False  # arch == "clip" or type == "mmproj" or projector keys present
def read_meta(path) -> GGUFMeta   # header + KV section only; supports GGUF v2/v3, little-endian;
                                  # skips arrays; tokenizer.chat_template is only checked for presence;
                                  # string values over 4 KB (MAX_STRING = 4096 bytes) are skipped, not
                                  # read (names and labels are short); more than 100k entries
                                  # (MAX_KV), arrays of arrays or lists of more than 4M texts count
                                  # as damage; raises ValueError (plain English) on bad files
```

## oracle/models.py
```python
@dataclass class LocalModel:
    id: str          # slug of file name without .gguf / -0000N-of-0000M; unique; only [A-Za-z0-9._-]
    name: str        # "Gemma 4 12B"
    path: str        # first shard
    shards: list[str]  # other shards in order
    mmproj: str      # projector path or ""
    size_bytes: int  # all shards
    quant: str; params: str; arch: str
    context_max: int
    moe: bool
    mtime: float
    usable: bool = True
    problem: str = ""  # e.g. "The folder name contains ';' or '#', which llama.cpp can't read. Rename it."
async def scan(folders: list[str], skip_dirs: list[str]) -> list[LocalModel]   # runs in a thread
def save_scan_cache(path, models) / load_scan_cache(path) -> list[LocalModel]
def quant_name(file_type: int) -> str          # llama_ftype -> "Q4_K_M", "Q8_0", "F16", "BF16", "IQ4_XS", "MXFP4", ...
def quant_from_filename(name: str) -> str      # Q4_K_M / UD-Q4_K_XL / IQ3_XXS / Q8_0 / F16 / BF16 / MXFP4 / Q4_0 ...
def friendly_name(meta: GGUFMeta, file_name: str) -> str
def friendly_from_router_id(model_id: str) -> tuple[str, str]   # "unsloth/gemma-4-12b-it-GGUF:Q4_K_M" -> ("Gemma 4 12B It", "Q4_K_M")
def hf_cache_dir() -> str     # LLAMA_CACHE, HF_HUB_CACHE, HUGGINGFACE_HUB_CACHE, HF_HOME/hub, XDG_CACHE_HOME/huggingface/hub, ~/.cache/huggingface/hub
def hf_cache_files(model_id: str, cache_dir: str | None = None) -> list[str]
    # GGUF files of a downloaded "user/repo:TAG" in <cache>/models--user--repo/snapshots/*/ (newest
    # snapshot first): the model file(s) whose name ends with TAG (all parts of a split model), then
    # the projector if one was downloaded; [] if none. Blocking (a few stat calls).
def hf_cache_size(model_id: str, cache_dir: str | None = None) -> int   # bytes of those files; 0 if unknown
def clean_folder(text: str) -> str    # a typed/pasted path without surrounding spaces and the quotes of
                                      # Explorer's "Copy as path"; "" for non-text
def expand_folder(text: str) -> str   # clean_folder() plus %VARIABLES% and ~ filled in; only for a folder
                                      # just added on the PC (stored folders are used as they are; ones
                                      # saved with variables by Oracle 1.0 are filled in when config.json
                                      # is read, see config.py)
def recheck_models(models: list[LocalModel]) -> list[LocalModel]
    # cheap re-check of cached scan results before llama.cpp reads them (blocking: run in a thread):
    # a model whose file is gone or is now an online-only OneDrive/Dropbox placeholder becomes
    # usable=False with a problem; such a projector is dropped. Returns copies, same order.
CATALOG: list[CatalogEntry]   # curated downloads (see research notes models-windows.md)
def catalog_for(hw: Hardware, installed_ids: set[str]) -> list[CatalogEntry]  # fills fit/fitText/installed
def catalog_entry(model_id: str) -> CatalogEntry | None   # the CATALOG entry with the same repo and quant
                                                          # as a downloaded id ("user/repo:QUANT"), or None
def catalog_defaults(model_id: str) -> dict   # a copy of that entry's recommended settings
                                              # (temperature, topK, ...); {} for other models
def fit_verdict(size_bytes: int, moe: bool, hw: Hardware) -> tuple[str, str]  # gpu|partial|cpu|too-big|unknown + plain English
def auto_context(context_max: int, hw: Hardware) -> int   # CPU-only: 8192 (16384 if RAM ≥ 32 GB), never above context_max
```
Scan: max depth 4, skip hidden dirs, `node_modules`, `$RECYCLE.BIN`, `System Volume Information`,
and `skip_dirs` (the HF cache, which the router lists itself); group split shards; pair
projector files in the same folder (prefer F16, BF16, then Q8_0); ignore projector and draft
(`mtp-`, `dflash-`, `dspark-`, `eagle3-`) files as models; unreadable files skipped; sort by name.
A path containing `;`, `#`, a line break or another control character can't be written into
llama-server's INI: mark `usable=False` with a helpful `problem` (`path_problem(path)`). Brackets
are fine in paths. Scan folders are used as stored (no `%VARIABLE%` expansion; `~` still works);
a relative folder is skipped.
Finding models the owner already has (first-run setup, Settings → Models; PC only in the gateway):
```python
async def find_model_folders(known: list[str], skip_dirs: list[str], *, cancel: threading.Event | None = None,
                             seconds: float = FIND_SECONDS) -> ModelSearch
    # folders with GGUF models that the scan of `known` doesn't reach: other local-AI apps' model
    # folders (LM Studio incl. a moved downloads folder, Jan, GPT4All, AnythingLLM, a Hugging Face hub
    # cache other than llama.cpp's own), Desktop/Documents/Downloads, the user's folder, the top
    # levels of every fixed drive (text-generation-webui and KoboldCpp folders are found there). {"folders": [{"path","name","app","models","sizeBytes","names"}],
    # "complete", "ollama"}; never raises for what is on disk.
def browse_path(text: object) -> str      # a path a page sent, checked ("" = the top list); UserError 400
async def list_folder(path: object) -> FolderListing
    # the sub-folders of one folder by name, with a quick count of the models below each;
    # problems (gone, protected, drive away, too slow) come back in "error", not as exceptions
```
Rules of the search (each has a test in `tests/test_find_models.py`): it runs on its own daemon
thread and is bounded in time (`FIND_SECONDS`, plus `FIND_GRACE_SECONDS` for a disk that doesn't
answer: the caller then gets what was found so far), in folders opened (`FIND_MAX_DIRS`,
`FIND_ROOT_DIRS` below one starting point), in files noted and in headers read; it stops when
`cancel` is set. It never follows symlinks, junctions or other reparse points; skips the Windows
folder, program folders, `ProgramData`, `AppData` (other than the apps' own model folders), the
recycle bin, hidden and system folders, dot-folders, `skip_dirs`, and online-only cloud files; it
goes only a few levels below a drive or a user folder (deeper below a folder named like a place
for models) and never to network or removable drives. Only `.gguf` headers are read. Models are
grouped as the scan would see them (split sets as one, projectors and draft files not counted),
and a folder is offered at the level where adding it brings its models in (the scan depth).
Ollama's and Msty's stores are not offered (blobs in Ollama's own format, which llama.cpp can't
read by path); `ollama: true` tells the page to say so. Everything that asks the operating
system is a small function tests replace: `_home_dir`, `_user_places` (Desktop, Documents,
Downloads from the registry's "User Shell Folders"), `_drives` and `_drive_kind`
(`GetLogicalDrives`, `GetDriveTypeW`), `_app_model_dirs`, `_ollama_models_present`, `_entry_attrs`
and `_is_link`. Listings and searches wait on at most `FILE_THREADS` threads at a time (503 with
`MSG_FILES_BUSY` past that), so a drive that hangs can't use up the event loop's thread pool.
`Backend.find_models()` (one search at a time: later callers get the same answer),
`Backend.cancel_find_models()` and `Backend.list_folder(path)` are what the gateway calls.
Fit: needs ≈ size × 1.15 + 1 GiB of memory. "gpu" if the best GPU's VRAM ≥ that; "partial" if
VRAM + 70% of RAM ≥ that (MoE models get a friendlier text: experts run on the CPU, still
quick); "cpu" when there's no usable GPU but RAM is enough; else "too-big".

## oracle/llamasrv.py
```python
@dataclass class PresetEntry:
    id: str                      # section name
    model: str = ""              # absolute path of first shard; "" for cache models
    mmproj: str = ""
    args: dict[str, str] = field(default_factory=dict)  # long option names without dashes
def write_preset(path, global_args: dict[str, str], entries: list[PresetEntry]) -> None
    # atomic; "version = 1", "[*]", then sections sorted by id. Values must not contain ; # \r \n or
    # other control characters (llama.cpp's INI parser treats ; and # as comments); brackets are
    # fine in values, but a section name (model id) can't hold [ ] -> ValueError naming the entry.
def check_preset_entry(entry: PresetEntry) -> None
    # ValueError (plain English, naming the model) if write_preset() couldn't write this entry, so
    # the caller can leave out just that model instead of failing the whole file.
MAX_GPU_LAYERS = 9999          # build_args caps gpuLayers digits here (llama.cpp parses with std::stoi);
                               # the app refuses larger values in model settings
INT_MAX = 2 ** 31 - 1          # Supervisor caps sleep_idle_seconds here (llama.cpp reads ints with std::stoi)
def build_args(s: ModelSettings, backend: str, context_max: int, has_gpu: bool, auto_ctx: int) -> dict[str, str]
    # contextSize 0/None (Auto): GPU -> omit "c", set "fit-ctx" = str(min(16384, context_max or 16384));
    #                             CPU -> "c" = str(auto_ctx).  -1 -> "c" = "0". >0 -> that.
    # gpuLayers "", "auto" -> omit; "all"/digits -> "n-gpu-layers" (digits at most MAX_GPU_LAYERS).
    # thinking on/off -> "reasoning".
    # temperature/topP/topK/minP/presencePenalty -> "temp","top-p","top-k","min-p","presence-penalty".
    # vision False -> "no-mmproj" = "true" (and the caller omits mmproj).

class RingLog:                      # thread-safe last-N-lines buffer, optional file mirror (rotate 5 MB x 3)
    def __init__(self, lines: int = 2000, file_path: str | None = None)
    def write(self, line: str) -> None
    def tail(self, n: int = 500) -> str

class Supervisor:
    def __init__(self, server_path: str, preset_path: str, key_path: str, *, port: int = 0,
                 models_max: int = 1, sleep_idle_seconds: int = 0, extra_args: list[str] | None = None,
                 env: dict[str, str] | None = None, log: RingLog | None = None,
                 on_state: Callable[[str, str], None] | None = None)
    async def start(self) -> None    # spawn `llama-server --models-preset P --models-max N --host 127.0.0.1
                                     #   --port X --api-key-file K [--sleep-idle-seconds S] [extra]`, cwd = exe folder,
                                     #   own Job; return when GET /health == 200 (60 s timeout) or raise UserError with
                                     #   the last log lines if it exits. Key file: 32 random url-safe bytes, created once.
                                     #   Port 0: first free of 18080..18099 on 127.0.0.1, else any free port. No request
                                     #   carries the key until listener_owner() says the listener on the port is
                                     #   this llama-server; when it is another program and Oracle chose the port
                                     #   itself, it tries another one (up to 3), else the start fails ("Another
                                     #   program is using the port Oracle picked for llama.cpp. ...").
    async def stop(self) -> None     # best effort: unload loaded models, then terminate the Job, wait ≤ 10 s
    async def restart(self) -> None
    state: str; message: str         # stopped | starting | running | restarting | error
    base_url: str | None; api_key: str | None
    client: "RouterClient | None"
    # Crash handling: unexpected exit -> on_state("restarting") and restart after 1 s, 3 s, 10 s;
    # 3 crashes within 5 minutes -> on_state("error", "llama.cpp keeps stopping. ...").

@dataclass class RouterModel:
    id: str; path: str = ""; source: str = ""; status: str = ""   # downloading|incomplete|downloaded|unloaded|loading|loaded|sleeping
    failed: bool = False; exit_code: int | None = None; load_progress: float = 0.0
    download: dict[str, tuple[int, int]] = field(default_factory=dict)
    input_modalities: list[str] = field(default_factory=list); context_length: int = 0; can_remove: bool = False
@dataclass class RouterEvent:
    model: str; event: str; status: str = ""; progress: float = 0.0
    download: dict[str, tuple[int, int]] = field(default_factory=dict); failed: bool = False
    exit_code: int | None = None; raw: dict = field(default_factory=dict)

class RouterClient:
    def __init__(self, base_url: str, api_key: str, session: aiohttp.ClientSession | None = None)
    async def health(self) -> bool
    async def models(self, reload: bool = False) -> list[RouterModel]   # GET /models[?reload=1]
    suspended: bool                                   # True while llama-server starts, restarts or stops: requests
                                                      # that would carry the key raise UserError 503 instead
    async def load(self, model_id: str) -> bool      # POST /models/load. False: it was running already; raises
                                                      # ModelLimitReached (UserError 503) while llama.cpp has no room
    async def unload(self, model_id: str) -> bool    # False: it wasn't running; returns at once, the model stays
                                                      # "loaded" until its process exits (then an "unloaded" event)
    async def download(self, model_id: str) -> None  # POST /models {"model": id, "sidecars": ["mmproj"]}
    async def delete(self, model_id: str) -> None    # DELETE /models?model=
    async def events(self, on_open: Callable[[], None] | None = None) -> AsyncIterator[RouterEvent]
        # GET /models/sse, `data: {...}` lines; ends on disconnect; UserError if it can't be opened.
        # on_open() is called once the stream is open, before the first event (e.g. to refresh
        # state that changed while disconnected).
    async def chat_stream(self, model: str, messages: list[dict], *, options: dict | None = None,
                          on_delta: Callable[[str, str], None]) -> dict
        # POST /v1/chat/completions stream=true, stream_options.include_usage=true, timings_per_token=false.
        # on_delta(content, reasoning) with NEW text only (delta.content / delta.reasoning_content).
        # Handles ":" ping lines, "data: [DONE]", mid-stream {"error":...} (raise UserError),
        # HTTP errors (UserError with the server's message). Returns {"content","reasoning","finishReason",
        # "stats": MessageStats from the final timings/usage}. Cancellation (asyncio.CancelledError)
        # closes the HTTP response promptly.
    async def close(self) -> None
def listener_owner(port: int, pid: int, job=None) -> str
    # who listens on 127.0.0.1:port: LISTENER_OURS (process pid, or on Windows a process in the Job
    # Object job), LISTENER_OTHER, LISTENER_NONE or LISTENER_UNKNOWN (the system can't be asked).
    # Windows: GetExtendedTcpTable; Linux: /proc.
def listening_program(port: int) -> str
    # the file name ("notes.exe") of the program listening on this PC's port, or "" when it can't be
    # told (not Windows, a system process, no rights). Never raises. Used by oracle/remote.py to name
    # the program behind another Tailscale share. program_on_port(api, port) is the testable part.
```
Switching models (`oracle/app.py`): one switch runs at a time and a newer pick supersedes the one
in progress. With `--models-max 1` Oracle unloads the other models, waits until llama.cpp reports
them gone, then loads; `ModelLimitReached` is retried, not shown as a failure. The picked model is
reported as loading throughout.

## tools/mockllama.py
A fake llama-server router (aiohttp) for tests and UI work: `python tools/mockllama.py
--models-preset P --port N --api-key-file K ...` (accepts and ignores unknown flags; `--version`
prints `version: 1.1.1-dev (build 12939, commit mock)`; `--list-devices` prints `Available devices:\n  CPU: Mock CPU (16384 MiB, 8192 MiB free)`;
`--help` lists `--models-preset`). Reads sections from the preset INI as models (`source: "preset"`)
plus a fake cache model `ggml-org/tiny-mock-GGUF:Q4_K_M`. Implements with llama-server's auth rules
(`/health` public): `GET /health`, `GET /models` and `/v1/models` (router format), `POST /models/load`
(returns at once; "loading" ~1.2 s with SSE progress 0→1 then "loaded"; like the real router it
answers 500 "model limit reached, try again later" when `--models-max` models hold a slot and 400
when the model is already running), `POST /models/unload` (returns at once; the model keeps its
slot until its process has "exited", `MOCKLLAMA_UNLOAD_SECONDS`, default 0.3), `GET /models?reload=1`
(unloads models whose preset changed), `GET /models/sse`, `POST /models` (fake download ~2 s with
`download_progress` events, then it appears as a cache model), `DELETE /models`, `GET /props`,
`POST /v1/chat/completions` (stream + non-stream; streams a reply word by word ~40 words/s,
markdown-rich: a heading, a list, a code block, a table, depending on the prompt; streams
`reasoning_content` first if the request text contains "think"; honours disconnects; final chunk
`timings`, and `usage` when asked; routes by "model" and autoloads like the real router; 400 for
unknown models), `/v1/completions` minimal. `MOCKLLAMA_FAIL_LOAD=<id>` makes that model fail
(status unloaded + failed + exit_code 1). Also importable:
`create_app(preset_path, api_key, models_max, *, ..., unload_seconds=None) -> aiohttp.web.Application`.

## oracle/chats.py
```python
class ChatStore:
    def __init__(self, dir: Path)
    def list(self) -> list[ChatSummary]            # starred first? no: newest first (UI groups starred)
    def get(self, chat_id: str) -> Chat            # raises NotFound
    async def get_async(self, chat_id: str) -> Chat   # like get(), but a chat that isn't in memory is read
                                                   # and parsed in a worker thread (pictures are stored
                                                   # inline, so files can be big)
    def create(self, title: str = "", system_prompt: str = "") -> Chat
    def update(self, chat_id, title=None, system_prompt=None, starred=None) -> Chat
    async def update_async(self, chat_id, title=None, system_prompt=None, starred=None) -> Chat
        # like update(), but the file is read and written in a worker thread; the chat is held in
        # memory meanwhile, so a send or a reply in progress works on the same object
    def delete(self, chat_id: str) -> None
    def save(self, chat: Chat) -> None             # atomic write chats/<id>.json
Completer = Callable[[str, list[dict], Callable[[str, str], None]], Awaitable[dict]]
    # (model_id, openai_messages, on_delta) -> result dict like RouterClient.chat_stream returns
class ChatManager:
    def __init__(self, store: ChatStore, complete: Completer,
                 current_model: Callable[[], tuple[str, str]],      # (id, friendly name)
                 ensure_loaded: Callable[[], Awaitable[None]],      # waits for the model or raises UserError
                 *, sees_pictures: Callable[[str], bool] | None = None)  # can this model read pictures?
                    # None: every model. For one that can't, pictures of earlier messages are sent as
                    # a "[picture]" note, so a chat with a picture continues on a text-only model.
    async def send(self, chat_id, content: str, images: list[str] | None = None) -> tuple[Message, str]
    async def regenerate(self, chat_id) -> str
    async def stop(self, chat_id) -> None
    def stream(self, chat_id) -> AsyncIterator[StreamEvent]
    def generating(self, chat_id) -> bool
    def busy(self) -> bool                         # a reply is being written in any chat (main.wants_awake)
    async def shutdown(self) -> None
```
Chat ids: `uuid4().hex[:16]`; message ids `uuid4().hex[:12]`; validate ids (`^[a-f0-9]{8,32}$`) before
touching files. Send: content or images required; ≤ 8 images, each `data:image/(png|jpeg|gif);base64,`
≤ 8 MB (checked against the picture's first bytes; WebP is refused with a message that says to save
it as PNG or JPEG); appends the user message + a pending assistant message, saves, and generates in an
asyncio Task NOT tied to the HTTP request. Title = first line of the first user message (≤ 60 chars,
cut at a word) when empty. Deltas update the in-memory pending message; save every 2 s and at the
end. Subscribers (asyncio.Queue per stream, bounded; a full queue drops the subscriber's deltas and
sends it a fresh snapshot instead) get `snapshot`, `delta`s, then `done`/`error`. Stop keeps partial
text (`error: "Stopped"`). Failures keep partial text and set `error` (plain English). A reply
that ends because the model's context is full (`finishReason == "length"` with text) is kept as a
normal reply with `truncated: true`; clients show a note under it. OpenAI messages
= system prompt (chat's, else empty) + history (skip pending and empty errored assistant messages);
user images become `[{"type":"text",...},{"type":"image_url","image_url":{"url":...}}]` parts; trim the
oldest turns when the text exceeds ~400k characters. Regenerate drops the last assistant message
and generates again. On startup, any message left `pending` from a crash is marked
`error: "Interrupted"`.

## oracle/remote.py
```python
@dataclass class TSStatus:
    installed: bool = False; running: bool = False; logged_in: bool = False
    backend_state: str = ""; dns_name: str = ""   # no trailing dot
    ipv4: str = ""; https_available: bool = False; auth_url: str = ""; tailnet: str = ""
class ServeInfo:                      # what Tailscale Serve shares on one port of this PC's address
    proxy: str; other: str; funnel: bool; what: str; detail: str; via: str; foreground: bool
    used / target / replaceable        # target: what the page shows and "replace" names; replaceable:
                                       # Oracle can remove it itself (a "/" share or a TCP forward
                                       # in the background config, not an open `tailscale serve` window)
class Tailscale:
    def __init__(self, exe: str | None = None)       # None = find_tailscale()
    async def status(self) -> TSStatus                 # `tailscale status --json`
    async def serve_ports(self) -> dict[int, ServeInfo]   # every port in `tailscale serve status --json`, open windows ("Foreground") included
    async def serve_info(self, https_port: int = 443) -> ServeInfo
    async def serve_target(self) -> str | None         # proxy target on :443, if any
    async def enable_serve(self, port: int, https_port: int = 443) -> tuple[str, str]   # (url, action_url); `tailscale serve --bg --yes --https=<https_port> http://127.0.0.1:<port>`; 25 s timeout; parse "https://login.tailscale.com/f/serve..." consent URL; never funnel
    async def disable_serve(self, https_port: int = 443) -> None   # `tailscale serve --https=<https_port> --set-path=/ off`: only the "/" share, other paths on the port stay
    async def remove_share(self, https_port: int, target: str) -> bool   # reads the config again and removes what is on the port only if it is still exactly `target`; False = it changed, nothing removed
def find_tailscale() -> str | None   # PATH, C:\Program Files\Tailscale\tailscale.exe, /usr/bin/tailscale, /Applications/Tailscale.app/Contents/MacOS/Tailscale
def lan_addresses() -> list[str]     # private IPv4s (10/8, 172.16/12, 192.168/16) of this PC, excluding 100.64/10
def parse_serve_ports(data) -> dict[int, ServeInfo]; def tailnet_url(dns, https_port=443) -> str   # https://<dns>[:port]
def local_address(target) -> tuple[str, int] | None   # the loopback host and port a share points at, if it is one
def conflict_summary(info, listening=None, program="", https_port=443) -> str   # the plain sentences of RemoteConflict.summary
class RemoteManager:
    def __init__(self, ts: Tailscale, port: int, *, state_path: str | PathLike | None = None)
        # state_path (e.g. <data folder>/remote.json, {"servedPort": N, "httpsPort": 8443}) remembers
        # the port Oracle last shared: the share outlives Oracle, so after a port change (--port) the
        # old http://127.0.0.1:<old port> share is still known as Oracle's own (removed when remote
        # access is turned off, replaced when Tailscale is turned on). "httpsPort" is there only
        # after "keep both": the port of the PC's Tailscale address Oracle uses instead of 443.
    async def apply(self, mode: str) -> RemoteStatus   # see states in schema.RemoteStatus
    async def resolve(self, how: str, target: str = "") -> RemoteStatus   # settle a conflict: "replace" (needs the target the status showed) or "keep-both"; switches to Tailscale mode
    async def status(self) -> RemoteStatus             # cached ≤ 10 s
    async def urls(self) -> list[str]                  # best first: https://<dns>[:port], http://<lan>:<port> (LAN mode), http://127.0.0.1:<port>
    def bind_addrs(self) -> list[str]                  # extra gateway listeners: ["0.0.0.0"] in LAN mode, else []
```
States/messages: not installed → `needs-install` + actionUrl `https://tailscale.com/download/windows`;
NeedsLogin → `needs-login` + actionUrl = AuthURL (or "Open Tailscale and sign in"); HTTPS not enabled /
consent needed → `needs-https` + actionUrl from the CLI or `https://login.tailscale.com/admin/dns`;
success → `on` + url `https://<dns>` (`https://<dns>:8443` after "keep both"). Don't touch serve
config Oracle didn't create when turning off (compare the target; `_cleanup` looks at 443, 8443,
10000 and the remembered port, and removes only a "/" share that points at Oracle).

**Something else is already shared there** (Serve on Oracle's port points somewhere else, shows a
folder or text, forwards TCP, or Funnel is on): `error`, nothing overwritten, plus
`RemoteStatus.conflict` (`schema.RemoteConflict`): what is there (`target`), whether a program
answers at it (`listening`: one TCP connect to a loopback target, 1 s, `_is_listening`), which
program (`program`: Windows only, `llamasrv.listening_program`, 2 s, `_listening_program`; both are
module-level functions tests replace), the sentences for the page (`summary`), and what the PC may
do about it: `canReplace`, `keepBothUrl` (`""` when 443, 8443 and 10000 are all taken; the
gateway's own port is never used, `Auth.check_host` would refuse it), `command` (the terminal
command that removes the other share). `resolve("replace", target)` removes the other share only
if it is still exactly `target` (`Tailscale.remove_share`), then turns Tailscale on as usual;
`resolve("keep-both")` remembers the free port and shares Oracle there. Neither touches other
ports or paths, neither turns Funnel on, and a share held by an open `tailscale serve` window is
never removed (`canReplace` false). The choice of port outlives Off/On and restarts.

## oracle/gateway/  (aiohttp)
```python
def create_app(backend: Backend, *, port: int, devices_path: Path, web_dir: Path, version: str,
               auth: Auth | None = None, clock: Callable[[], float] = time.time) -> web.Application
def create_classic_app(backend: Backend, *, auth: Auth) -> web.Application
class Gateway:
    def __init__(self, backend: Backend, *, port: int, classic_port: int, devices_path: Path, web_dir: Path, version: str)
    async def start(self) -> None                    # binds 127.0.0.1:port (+ classic on 127.0.0.1:classic_port); raises OSError if taken
    async def set_extra_hosts(self, hosts: list[str]) -> None   # e.g. ["0.0.0.0"] for LAN mode; idempotent
    async def stop(self) -> None
    def local_url(self) -> str                       # "http://127.0.0.1:8484/"
    def new_pair_code(self, urls: list[str]) -> PairCode
```
Files: `oracle/gateway/__init__.py`, `server.py` (routes, static, SSE), `auth.py` (DeviceStore,
pairing codes, local trust with the same-user check, Host check, CSRF, rate limits), `proxy.py`
(`/v1/*` and classic UI). Implements every route in docs/API.md and the security model in
ARCHITECTURE.md, including the PC-only actions and API keys (devices of kind `"api"`: `/v1/*`,
`GET /api/models`, `POST /api/logout` only). `Auth.on_paired: Callable[[Device], None] | None`
is called on the event loop with a copy of the new Device after every successful pairing (e.g.
to tell the person at the PC); an exception in it is logged and the pairing still succeeds.
`Auth.pair(code, name, kind, ip, *, from_pc=False)`: a `browser` paired with `from_pc` is stored
with `localOnly: true`; `Auth.authenticate`/`still_valid` accept such a token only when
`AuthResult.from_pc` holds. `DeviceStore.add(..., local_only=False)`, `.local_only(id)`,
`.keep_on_this_pc(id)` (a `browser` paired on the PC by 1.0.0 is tied to it the first time its
cookie arrives from the PC). Only a `browser` pairing sets the cookie.
SSE JSON is written by `_json_bytes`, which escapes U+0085, U+2028 and U+2029 (some clients end a
line there).
SSE: `text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`, a `: ping` comment
every 20 s; it ends when the client's access is revoked. `/v1/*`: forward method, path, query and
body to `backend.upstream()` with `Authorization: Bearer <internal key>` (only allowlisted client
headers are passed on: never Authorization, Cookie or Origin), re-check access every 2 s while
streaming, rewrite the JSON `"model"` of POST bodies via
`backend.resolve_model_for_api`, stream responses chunk-by-chunk, 503 JSON error when not running.
Classic app: everything proxied to the upstream (including `/`, assets, `/v1/*`, `/models/*`), key
injected, requires local trust or a valid cookie. Static: serve `web_dir`; `index.html`, `sw.js`,
`manifest.webmanifest` with `Cache-Control: no-cache`; `/assets/*` + `/icons/*` cacheable;
unknown non-API GET paths → index.html. QR codes with `segno` (PNG data URL, scale ~8, border 2).
JSON errors: `{"error": "..."}`. `UserError` → its status + message; other exceptions → 500 with
"Something went wrong inside Oracle. Details are in the log." (logged with traceback).

## oracle/winsys.py
```python
def set_start_at_login(enabled: bool, command: str) -> None   # HKCU\Software\Microsoft\Windows\CurrentVersion\Run value "Oracle"
def start_at_login_enabled() -> bool
def app_command(autostart: bool = True) -> str  # quoted exe path (+ " --autostart"); frozen: sys.executable; source: pythonw -m oracle
def open_ui(url: str, as_app: bool = True) -> None   # Edge app window (msedge --app=URL --new-window), else webbrowser.open
def single_instance(name: str = "OracleLocalAI") -> bool   # True if we are the first; Windows named mutex (keep handle), else lock file
def refresh_start_at_login(command: str) -> bool     # at start-up (packaged app): point an existing Run value at this copy
def show_error(title: str, message: str) -> None     # MessageBoxW on Windows, stderr elsewhere
def show_info(title: str, message: str) -> None      # MessageBoxW (info icon) on Windows, stderr elsewhere (never the log)
def taskbar_is_light() -> bool                       # HKCU\...\Themes\Personalize SystemUsesLightTheme == 1; False on error/elsewhere
def is_frozen() -> bool
def quiet_error_boxes() -> None                      # SetErrorMode(0x8003) once at start; helper programs inherit it
def on_quit_request(name: str, callback) -> bool     # running Oracle: named event Local\<name>-quit, callback on its own thread
def request_quit(name: str = "OracleLocalAI", timeout: float = 20.0) -> bool  # Oracle.exe --quit: set it, wait for the mutex to go
def instance_running(name: str = "OracleLocalAI") -> bool
def on_battery() -> bool
class KeepAwake:                                     # PowerCreateRequest / PowerSetRequest(SystemRequired)
    def set(self, on: bool) -> bool; def close(self) -> None; active: bool
```

## oracle/main.py
Command line and startup (`python -m oracle`, `Oracle.exe`): `--autostart`, `--headless`,
`--no-window`, `--port`, `--home`, `--server-path`, `--verbose`, `--version` and `--quit` (asks the
running Oracle to quit through `winsys.request_quit`, waits until it has, exit code 0; Setup and the
uninstaller run it before touching files). `Runner` runs the app on its own thread and the tray on
the main thread; `Runner.quit()` is safe at any time, also before the app exists and after its loop
has closed. A start failure shows one plain message box: another Oracle on the port (asked through
`/api/ping`), another program on the port, a port Windows refuses, or anything else with the log's
path. `wants_awake(app, on_battery)` decides every 5 s whether `winsys.KeepAwake` is held: while a
reply is being written (`ChatManager.busy()`), and while remote access is on unless the PC runs on
battery or the `keepAwake` setting is off. `packaging/launcher.py` (the exe's entry point) also
handles `--cleanup-remote` for the uninstaller: it removes Oracle's Tailscale share and clears
`installedVersion` in `config.json`, so that installing the same version again registers "start
with Windows" as a first install does. It catches any unexpected error and shows one message box
instead of PyInstaller's traceback window.

## oracle/tray.py
```python
class Tray:
    def __init__(self, icon_path: Path, callbacks: TrayCallbacks, *,
                 light_icon_path: Optional[Path] = None,           # tray-light.png, for a light taskbar
                 light_taskbar: Optional[Callable[[], bool]] = None)  # e.g. winsys.taskbar_is_light
    def run(self) -> None              # blocks (main thread) until stop()
    def stop(self) -> None
    def set_status(self, tooltip: str) -> None
    def set_models(self, models: list[tuple[str, str, bool]]) -> None   # (id, name, current)
    def set_start_at_login(self, enabled: bool) -> None
    def update_theme(self) -> bool     # show the image for the taskbar colour now; run() re-checks every 60 s
@dataclass class TrayCallbacks:
    on_open, on_pair, on_classic, on_settings, on_unload, on_quit: Callable[[], None]
    on_select_model: Callable[[str], None]; on_toggle_start_at_login: Callable[[bool], None]
```
pystray menu (rebuilt on change via `icon.update_menu()`): **Open Oracle** (default, left click),
**Model ▸** (radio items, current checked; "No models yet" when empty), **Unload model (free GPU)**,
separator, **Connect iPhone…**, **Open classic Llama Chat**, **Settings…**, separator,
**Start with Windows** (checkbox), **Quit Oracle**. Callbacks may be called from pystray's thread;
the app marshals them onto its event loop. **Connect iPhone…** opens `#/settings/iphone`, except
when "Require pairing on this PC too" is on (the page itself would need a code): then a pairing code
is made with `Gateway.new_pair_code()` on the app's loop (`asyncio.run_coroutine_threadsafe`,
from a separate thread, 15-second limit) and shown with `winsys.show_info` (one box at a time).

## oracle/web/  (the web app)
Plain HTML/CSS/JS, no build step, no CDN, no external fonts; works offline. See
docs/dev/WEB_UI.md. `assets/ui/downloads.js` holds what Settings → Models and first-run setup share
about model downloads: rows with progress written in place, a stopped download with its reason and
"Continue download" / "Delete partial files", and the toast raised anywhere in the app when a
download stops. `assets/ui/paircode.js` formats the pairing code as it is typed and places the
caret (no DOM; `tests/web/paircode.test.mjs`). `assets/ui/folderpicker.js` is the folder dialog
(`openFolderPicker({start}) -> Promise<{path, models} | null>`): it only shows folders
(`POST /api/folders/list`) and resolves the one chosen; the caller adds it with `addModelFolder(path)`
from `ui/settings.js`, the one place that changes `modelFolders` and asks for a rescan.

## tools/ui_preview.py
Serves `oracle/web` and fakes the whole HTTP API in memory (`--first-run`, `--unauth`, `--remote`;
see its docstring for the prompts that produce special replies). Pages get the gateway's own
security headers (`oracle.gateway.auth.add_security_headers`). Test helpers, all POST, under
`/__preview/`: `drop-events?seconds=N`, `finish-setup`, `delay?what=send|chat|create&seconds=N`,
`stall-streams`, `restart`, `fail-downloads`, `engine-problem?kind=install|vc|fixed` (`fixed`: what
kept llama.cpp from starting was put right, so the next `POST /api/server/restart` starts it),
`finish-setup?models=0` (only llama.cpp gets installed: setup stays open at the model step),
`find?kind=found|none|ollama|partial|busy&seconds=N` (what the next `POST /api/models/find`
answers and how long it takes; the preview has a small fake PC with drives and folders for
`POST /api/folders/list`, among them a protected folder `D:\Private` and a network drive `Z:\`
that doesn't answer; a folder added to `modelFolders` brings its models into `/api/models` half a
second later),
`remote-conflict?kind=leftover|running|other|window|full|refuse|changed` (Tailscale mode with
something else already shared on the PC's address, in the real `oracle.remote` words; also
`--remote-conflict KIND` at start. `POST /api/remote` with `resolve` then behaves like the gateway:
takes a moment, 403 for a paired device, a refusal for `refuse`, the conflict again for `changed`).
`tests/web/smoke.mjs`
drives it with Playwright, and runs one part against the real `oracle.app.App` with
`tools/mockllama.py`.

## ios/
Native SwiftUI app; see docs/dev/IOS.md.
