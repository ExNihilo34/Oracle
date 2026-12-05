"""The JSON shapes shared by the Oracle server, the web app and the iPhone app.

Everything that crosses HTTP is a plain ``dict`` with camelCase keys. The
TypedDicts below document those dicts (and give editors type hints); they are
the contract described in docs/API.md. Keep both in sync.

Dependency rule: this module imports only the standard library, and every
other Oracle module may import it.
"""

from __future__ import annotations

from typing import Any, Literal, Optional, Protocol, TypedDict
from collections.abc import AsyncIterator

# ---------------------------------------------------------------------------
# States
# ---------------------------------------------------------------------------

EngineState = Literal["missing", "installing", "ready", "error"]
ServerState = Literal["stopped", "starting", "running", "restarting", "error"]
# Mirrors llama-server router model status values (plus "failed").
ModelState = Literal["unloaded", "loading", "loaded", "sleeping", "failed", "downloading"]
RemoteMode = Literal["off", "tailscale", "lan"]
# off | needs-install | needs-login | needs-https | starting | on | error
RemoteStateName = str
Fit = Literal["gpu", "partial", "cpu", "too-big", "unknown"]

BACKENDS = ("cuda", "vulkan", "cpu", "hip", "sycl")


# ---------------------------------------------------------------------------
# Status (GET /api/status, and event "status" on GET /api/events)
# ---------------------------------------------------------------------------


class AppInfo(TypedDict):
    name: str  # "Oracle"
    version: str  # "1.0.1"
    os: str  # sys.platform: "win32" | "linux" | "darwin"


class EngineStatus(TypedDict, total=False):
    state: EngineState
    version: str  # llama.cpp release tag, e.g. "b12939"
    backend: str  # cuda | vulkan | cpu | hip | sycl | custom
    path: str  # full path to llama-server(.exe)
    progress: float  # 0..1 while installing
    message: str  # plain English
    updateAvailable: str  # newer tag, when one was found


class ServerStatus(TypedDict, total=False):
    state: ServerState
    message: str


class CurrentModel(TypedDict, total=False):
    id: str
    name: str
    state: ModelState
    progress: float  # 0..1 while loading
    message: str  # e.g. why loading failed
    vision: bool  # accepts images


class DownloadStatus(TypedDict, total=False):
    id: str  # e.g. "unsloth/gemma-4-12b-it-GGUF:Q4_K_M"
    name: str
    done: int  # bytes
    total: int  # bytes, 0 if unknown
    state: Literal["downloading", "done", "failed", "cancelled"]
    error: str


class RemoteConflict(TypedDict, total=False):
    """Something else is already shared on the PC's Tailscale address (RemoteStatus.conflict)."""

    target: str  # what is shared there now, e.g. "http://127.0.0.1:8765" ("replace" names it)
    listening: Optional[bool]  # a program answers there: True / False; None: not on this PC, or unknown
    program: str  # file name of that program ("example.exe"), "" when unknown
    summary: str  # the explanation alone, plain English (message = summary + what to do)
    address: str  # the address in question (Oracle's after "replace"), https://<pc>.<tailnet>.ts.net
    canReplace: bool  # False for a share only its own program can end
    keepBothUrl: str  # Oracle's address after "keep-both" (https://…ts.net:8443); "" when no port is free
    command: str  # terminal command that removes the other share; "" when there is none


class RemoteStatus(TypedDict, total=False):
    mode: RemoteMode
    state: RemoteStateName
    url: str  # best URL for other devices
    message: str  # plain-English next step
    actionUrl: str  # link the user must open to finish setup
    conflict: RemoteConflict  # only with state "error", when something else uses the Tailscale address


class Status(TypedDict):
    app: AppInfo
    engine: EngineStatus
    server: ServerStatus
    model: CurrentModel
    downloads: list[DownloadStatus]
    remote: RemoteStatus
    hardware: dict  # {"text": "NVIDIA GeForce RTX 4070 (12 GB) · 32 GB RAM"}
    firstRun: bool  # true until llama.cpp is installed and a model exists


# ---------------------------------------------------------------------------
# Hardware
# ---------------------------------------------------------------------------


class GPU(TypedDict, total=False):
    name: str
    vendor: Literal["nvidia", "amd", "intel", "apple", "other"]
    vramBytes: int
    freeBytes: int  # 0 if unknown
    driver: str
    cuda: str  # highest CUDA version the driver supports, e.g. "13.0"
    computeCap: str  # NVIDIA compute capability, e.g. "8.9"
    integrated: bool


class Hardware(TypedDict, total=False):
    os: str
    cpu: str
    cores: int
    threads: int
    ramBytes: int
    ramFreeBytes: int
    gpus: list[GPU]
    recommendedBackend: str  # cuda | vulkan | cpu | hip | sycl
    detectedAt: str  # ISO 8601


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ModelSettings(TypedDict, total=False):
    """Per-model knobs. Missing keys mean "let Oracle / llama.cpp decide"."""

    contextSize: int  # 0 = Auto, -1 = model maximum, >0 = exact
    gpuLayers: str  # "" | "auto" | "all" | "<number>"
    thinking: str  # "" | "auto" | "on" | "off"
    temperature: float
    topP: float
    topK: int
    minP: float
    presencePenalty: float
    vision: bool  # use the image projector when available (default True)
    systemPrompt: str  # used for new chats with this model


class Model(TypedDict, total=False):
    id: str  # router model id (unique)
    name: str  # friendly, e.g. "Gemma 4 12B"
    quant: str
    params: str  # "12B", "35B-A3B"
    arch: str
    sizeBytes: int
    contextMax: int
    vision: bool
    source: Literal["folder", "cache"]
    path: str
    state: ModelState
    progress: float
    current: bool
    settings: ModelSettings
    fit: Fit
    fitText: str
    usable: bool  # False when Oracle cannot load it (see problem)
    problem: str


class CatalogEntry(TypedDict, total=False):
    id: str  # Hugging Face "user/repo:QUANT" (what llama-server -hf accepts)
    name: str
    description: str
    sizeBytes: int
    params: str
    tags: list[str]  # fast, smart, vision, small, coding, ...
    defaults: ModelSettings
    fit: Fit
    fitText: str
    installed: bool


class FoundFolder(TypedDict, total=False):
    """A folder on this PC with models Oracle doesn't read yet (POST /api/models/find)."""
    path: str
    name: str
    app: str  # "LM Studio", "Jan", ...; "" for a folder of the user's own
    models: int
    sizeBytes: int
    names: list[str]  # a few of the models, for display


class ModelSearch(TypedDict, total=False):
    folders: list[FoundFolder]
    complete: bool  # False: the search ran out of time or was cancelled
    ollama: bool  # Ollama has models here (its own format: Oracle can't read them)


class FolderEntry(TypedDict, total=False):
    name: str
    path: str
    models: int  # left out when there was no time to look
    kind: str  # "place" | "drive" (only in the list of places)


class FolderListing(TypedDict, total=False):
    """One folder for the folder dialog (POST /api/folders/list). Names only."""
    path: str  # "" = the list of places and drives
    name: str
    parent: Optional[str]  # "" for a drive, None for the list of places
    folders: list[FolderEntry]
    models: int
    truncated: bool
    usable: bool  # can be added as a model folder
    error: str  # plain English; "" when the folder could be read


# ---------------------------------------------------------------------------
# Chats (stored on the PC; every device sees the same history)
# ---------------------------------------------------------------------------


class MessageStats(TypedDict, total=False):
    promptTokens: int
    completionTokens: int
    tokensPerSecond: float
    durationMs: int
    thinkingMs: int


class Message(TypedDict, total=False):
    id: str
    role: Literal["user", "assistant", "system"]
    content: str
    images: list[str]  # data: URLs (user messages)
    reasoning: str  # the model's "thinking" text
    modelId: str
    modelName: str
    createdAt: str  # ISO 8601
    stats: MessageStats
    pending: bool  # assistant reply still being written
    error: str  # set when generation failed or was stopped
    truncated: bool  # True: the reply was cut off because the model's context filled up while it was written


class Chat(TypedDict, total=False):
    id: str
    title: str
    systemPrompt: str
    createdAt: str
    updatedAt: str
    messages: list[Message]
    generating: bool
    starred: bool


class ChatSummary(TypedDict, total=False):
    id: str
    title: str
    updatedAt: str
    preview: str
    generating: bool
    messages: int
    starred: bool


class StreamEvent(TypedDict, total=False):
    """One event of GET /api/chats/{id}/stream. type: snapshot|delta|done|error|idle"""

    type: str
    messageId: str
    content: str  # delta: new text only
    reasoning: str  # delta: new thinking text only
    message: Message  # snapshot/done: the full message
    error: str


# ---------------------------------------------------------------------------
# Settings, devices, engine
# ---------------------------------------------------------------------------


# The answer (409) to a PUT /api/settings from a revision that is no longer known. Shared by
# oracle.app and the gateway, which checks paired devices against the same revisions.
MSG_SETTINGS_STALE = ("These settings were changed somewhere else (another device or the tray icon) since this "
                      "page loaded them. Reload the page and try again.")


class Settings(TypedDict, total=False):
    userName: str  # used in the greeting ("Good evening, Alex")
    startAtLogin: bool
    openChatOnStartup: bool
    openAs: Literal["app", "browser"]  # app = chromeless Edge window
    autoLoadLastModel: bool
    modelFolders: list[str]
    remoteMode: RemoteMode
    keepAwake: bool  # keep the PC from going to sleep by itself while remote access is on (default True)
    requireLoginOnPC: bool  # False: the PC's own browser is trusted without pairing
    idleUnloadMinutes: int  # free GPU memory after idle minutes (0 = never)
    engineBackend: str  # auto | cuda | vulkan | cpu | hip | sycl | custom
    enginePath: str  # used when engineBackend == "custom"
    checkUpdates: bool
    digitalRain: bool  # faint falling-glyph animation on the sign-in and setup screens
    sendWithEnter: bool  # Enter sends, Shift+Enter = new line (default True)
    # Changes whenever the settings change (on any device, the tray icon or Oracle itself).
    # GET returns it; a PUT of the whole object sends back the revision it loaded, and then
    # only the fields that page changed are applied (an unknown revision gets 409).
    revision: int


class Device(TypedDict, total=False):
    id: str
    name: str
    kind: Literal["browser", "app", "api"]
    createdAt: str
    lastSeen: str
    lastIp: str
    current: bool


class PairCode(TypedDict, total=False):
    code: str  # "ABCD-EFGH"
    expiresAt: str
    url: str  # opens the web app on another device and pairs it
    qr: str  # data:image/png;base64 QR code of url (or of the code)
    serverUrl: str  # what to type into the native iPhone app


class EngineInfo(TypedDict, total=False):
    status: EngineStatus
    latest: str
    backends: list[str]  # backends offered for this PC, best first
    installed: list[str]  # e.g. ["b12939-cuda"]
    devices: list[str]  # llama-server --list-devices lines
    vcRuntimeOk: bool  # Windows: Microsoft Visual C++ runtime present
    classicUrl: str  # llama.cpp's own chat page on this PC ("http://127.0.0.1:8485/"); "" when it isn't being served


# ---------------------------------------------------------------------------
# What the HTTP gateway needs from the rest of the app. oracle.app.App
# implements it; tests use fakes. Errors that should reach the user are raised
# as UserError (message is shown as-is).
# ---------------------------------------------------------------------------


class UserError(Exception):
    """An error whose message is safe and helpful to show to the user."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class NotFound(UserError):
    def __init__(self, message: str = "Not found."):
        super().__init__(message, 404)


class Busy(UserError):
    def __init__(self, message: str = "Oracle is still writing a reply in this chat."):
        super().__init__(message, 409)


class Backend(Protocol):
    def status(self) -> Status: ...
    def subscribe(self) -> Subscription: ...

    async def hardware(self) -> Hardware: ...

    async def models(self) -> list[Model]: ...
    async def select_model(self, model_id: str) -> None: ...
    async def unload_model(self) -> None: ...
    async def set_model_settings(self, model_id: str, settings: ModelSettings) -> Model: ...
    async def rescan_models(self) -> None: ...
    async def find_models(self) -> ModelSearch:
        """Look on this PC for folders with models Oracle doesn't read yet. Bounded in time; one
        search at a time (a second caller waits for the same result). PC-only in the gateway."""
    async def cancel_find_models(self) -> None: ...
    async def list_folder(self, path: str) -> FolderListing:
        """The sub-folders of ``path`` ("" = places and drives), names only. PC-only in the gateway."""
    async def catalog(self) -> list[CatalogEntry]: ...
    async def download_model(self, model_id: str) -> None: ...
    async def cancel_download(self, model_id: str) -> None: ...
    async def delete_model(self, model_id: str) -> None: ...

    async def chats(self) -> list[ChatSummary]: ...
    async def create_chat(self, title: str = "", system_prompt: str = "") -> Chat: ...
    async def get_chat(self, chat_id: str) -> Chat: ...
    async def update_chat(self, chat_id: str, title: Optional[str] = None,
                          system_prompt: Optional[str] = None,
                          starred: Optional[bool] = None) -> Chat: ...
    async def delete_chat(self, chat_id: str) -> None: ...
    async def send_message(self, chat_id: str, content: str,
                           images: Optional[list[str]] = None) -> tuple[Message, str]: ...
    async def regenerate(self, chat_id: str) -> str: ...
    async def stop_generation(self, chat_id: str) -> None: ...
    def stream_chat(self, chat_id: str) -> AsyncIterator[StreamEvent]: ...

    def settings(self) -> Settings: ...
    async def update_settings(self, settings: Settings) -> Settings: ...

    async def engine(self) -> EngineInfo: ...
    async def install_engine(self, backend: str = "auto") -> None: ...
    async def restart_server(self) -> None: ...

    async def remote_status(self) -> RemoteStatus: ...
    async def set_remote_mode(self, mode: RemoteMode) -> RemoteStatus: ...
    async def resolve_remote(self, how: str, target: str = "") -> RemoteStatus:
        """Settle a RemoteStatus.conflict as the person at the PC chose: ``"replace"`` (remove the
        share named by ``target`` and put Oracle there) or ``"keep-both"`` (Oracle gets its own port)."""
    async def remote_urls(self) -> list[str]: ...

    def logs(self, source: str, tail: int) -> str: ...

    def upstream(self) -> Optional[tuple[str, str]]:
        """(base_url, api_key) of the running llama-server router, or None (also while it starts,
        restarts or stops, when the key must not be sent to its port)."""

    def resolve_model_for_api(self, requested: str) -> str:
        """Map an OpenAI request's "model" to a router model id (unknown -> current)."""

    def quit(self) -> None: ...


class Subscription(Protocol):
    """Returned by Backend.subscribe(): async-iterate to get fresh Status dicts."""

    def __aiter__(self) -> AsyncIterator[Status]: ...
    def close(self) -> None: ...


JSON = dict[str, Any]
