"""Prakta plugin SDK: the only package plugins import besides public noeta.

Stability contract: ``API`` is bumped only on a breaking change. Plugins
declare the API they target in ``.noeta-plugin/plugin.json``.
"""

from importlib.metadata import version

from .channels import (
    CallbackEvent,
    CallbackResult,
    Channel,
    ChannelHost,
    InboundFile,
    InboundMessage,
    OutboundExtension,
    OutboundMessage,
    callback,
    get_host,
    inbound,
    outbound,
    set_host,
)
from .codec import event_from_json, shape_from_json, to_json
from .context import BotInfo, PluginContext, SecretAccessor
from .contributions import (
    ActionResult,
    Check,
    ConnectedModel,
    Job,
    ModelSource,
    OpenedFile,
    ShowLink,
    SignedIn,
    SourceModel,
    ViewTarget,
)
from .events import (
    Asked,
    AskOption,
    AskQuestion,
    Ended,
    EventEnvelope,
    QuotaReset,
    Said,
    Thought,
    Tool,
    Usage,
)
from .machine import (
    NEUTRAL_CWD,
    FileEntry,
    GitResult,
    Line,
    Machine,
    MachineInfo,
    Process,
    ask_engine,
    capture,
    home_path,
)
from .shapes import (
    Agenda,
    AgendaItem,
    Button,
    Diff,
    DiffFile,
    Fact,
    Facts,
    FileNode,
    FileTree,
    Form,
    Markdown,
    Metric,
    Metrics,
    Number,
    Page,
    Pages,
    Row,
    Rows,
    Shape,
    Spot,
    Tone,
    Url,
)
from .skills import SERVER_ONLY_SKILLS, install_skill_plugin, install_skills, skill_folders
from .stream_json import ControlAnswer, StreamJsonClient, StreamSpec
from .vocab import ActorRef, Ask, Place, Session, SessionEntry, Thing, ThingTrace, TreeNode
from .worker import (
    EFFORTS,
    BufferedRun,
    CheckResult,
    ModelInfo,
    Run,
    RunEvent,
    StartOptions,
    TerminalSession,
    Worker,
)

__version__ = version("prakta-sdk")

#: Bumped only on a breaking change to the plugin interface; a plugin declares
#: the one it targets as "api" in its .noeta-plugin/plugin.json.
API = 2
#: The web shell UI API a plugin's manifest may declare as "ui_api"
#: (Decision 27: plugins hand the shell data shapes, never code).
UI_API = 2

#: Entry-point group constants (Decision 25); these mirror the groups noeta's
#: registry loads and are declared in a plugin distribution's pyproject.
ENTRY_WORKERS = "prakta.workers"
ENTRY_JOBS = "prakta.jobs"
#: Marks a distribution as a Prakta plugin when all it has is declared in its
#: manifest; the value is the package holding the manifest.
ENTRY_PLUGINS = "prakta.plugins"
#: Channels use noeta's own group so noeta's channel machinery discovers them.
ENTRY_CHANNELS = "noeta.channels"

__all__ = [
    "API",
    "EFFORTS",
    "ENTRY_CHANNELS",
    "ENTRY_JOBS",
    "ENTRY_PLUGINS",
    "ENTRY_WORKERS",
    "NEUTRAL_CWD",
    "SERVER_ONLY_SKILLS",
    "UI_API",
    "ActionResult",
    "ActorRef",
    "Agenda",
    "AgendaItem",
    "Ask",
    "AskOption",
    "AskQuestion",
    "Asked",
    "BotInfo",
    "BufferedRun",
    "Button",
    "CallbackEvent",
    "CallbackResult",
    "Channel",
    "ChannelHost",
    "Check",
    "CheckResult",
    "ConnectedModel",
    "ControlAnswer",
    "Diff",
    "DiffFile",
    "Ended",
    "EventEnvelope",
    "Fact",
    "Facts",
    "FileEntry",
    "FileNode",
    "FileTree",
    "Form",
    "GitResult",
    "InboundFile",
    "InboundMessage",
    "Job",
    "Line",
    "Machine",
    "MachineInfo",
    "Markdown",
    "Metric",
    "Metrics",
    "ModelInfo",
    "ModelSource",
    "Number",
    "OpenedFile",
    "OutboundExtension",
    "OutboundMessage",
    "Page",
    "Pages",
    "Place",
    "PluginContext",
    "Process",
    "QuotaReset",
    "Row",
    "Rows",
    "Run",
    "RunEvent",
    "Said",
    "SecretAccessor",
    "Session",
    "SessionEntry",
    "Shape",
    "ShowLink",
    "SignedIn",
    "SourceModel",
    "Spot",
    "StartOptions",
    "StreamJsonClient",
    "StreamSpec",
    "TerminalSession",
    "Thing",
    "ThingTrace",
    "Thought",
    "Tone",
    "Tool",
    "TreeNode",
    "Url",
    "Usage",
    "ViewTarget",
    "Worker",
    "ask_engine",
    "callback",
    "capture",
    "event_from_json",
    "get_host",
    "home_path",
    "inbound",
    "install_skill_plugin",
    "install_skills",
    "outbound",
    "set_host",
    "shape_from_json",
    "skill_folders",
    "to_json",
]
