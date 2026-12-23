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
from .context import PluginContext, SecretAccessor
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
    Card,
    Diff,
    DiffFile,
    FileNode,
    FileTree,
    Job,
    Markdown,
    Number,
    Panel,
    PanelTarget,
    Row,
    Rows,
    Shape,
    Url,
)
from .skills import SERVER_ONLY_SKILLS, install_skill_plugin, install_skills, skill_folders
from .stream_json import ControlAnswer, StreamJsonClient, StreamSpec
from .vocab import ActorRef, Ask, Place, Session, SessionEntry, Thing, ThingTrace, TreeNode
from .worker import (
    EFFORTS,
    TIERS,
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
API = 1
#: The web shell UI API a plugin's manifest may declare as "ui_api"
#: (Decision 27: plugins hand the shell data shapes, never code).
UI_API = 1

#: Entry-point group constants (Decision 25); these mirror the groups noeta's
#: registry loads and are declared in a plugin distribution's pyproject.
ENTRY_WORKERS = "prakta.workers"
ENTRY_CARDS = "prakta.cards"
ENTRY_PANELS = "prakta.panels"
ENTRY_JOBS = "prakta.jobs"
#: Channels use noeta's own group so noeta's channel machinery discovers them.
ENTRY_CHANNELS = "noeta.channels"

__all__ = [
    "API",
    "EFFORTS",
    "ENTRY_CARDS",
    "ENTRY_CHANNELS",
    "ENTRY_JOBS",
    "ENTRY_PANELS",
    "ENTRY_WORKERS",
    "NEUTRAL_CWD",
    "SERVER_ONLY_SKILLS",
    "TIERS",
    "UI_API",
    "ActorRef",
    "Ask",
    "AskOption",
    "AskQuestion",
    "Asked",
    "BufferedRun",
    "CallbackEvent",
    "CallbackResult",
    "Card",
    "Channel",
    "ChannelHost",
    "CheckResult",
    "ControlAnswer",
    "Diff",
    "DiffFile",
    "Ended",
    "EventEnvelope",
    "FileEntry",
    "FileNode",
    "FileTree",
    "GitResult",
    "InboundMessage",
    "Job",
    "Line",
    "Machine",
    "MachineInfo",
    "Markdown",
    "ModelInfo",
    "Number",
    "OutboundExtension",
    "OutboundMessage",
    "Panel",
    "PanelTarget",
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
    "StartOptions",
    "StreamJsonClient",
    "StreamSpec",
    "TerminalSession",
    "Thing",
    "ThingTrace",
    "Thought",
    "Tool",
    "TreeNode",
    "Url",
    "Usage",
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
