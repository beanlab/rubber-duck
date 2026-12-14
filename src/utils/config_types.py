from typing import NotRequired, Literal

from openai.types.responses import ResponseInputItemParam
from typing_extensions import TypedDict

CHANNEL_ID = int
DUCK_WEIGHT = float
DUCK_NAME = str

DUCK_DISPLAY_NAMES = {
    "standard-rubber-duck": "Standard Rubber Duck",
    "stats-duck": "Stats Duck",
}


class FileData(TypedDict):
    filename: str
    bytes: bytes


class AgentMessage(TypedDict):
    content: NotRequired[str]
    file: NotRequired[FileData]
    agent_name: str


HistoryType = ResponseInputItemParam


class FeedbackConfig(TypedDict):
    ta_review_channel_id: int
    reviewer_role_id: int | None
    allow_self_feedback: bool | None
    feedback_timeout: int | None


class RolePattern(TypedDict):
    pattern: str
    description: str


class RolesSettings(TypedDict):
    patterns: dict[str, RolePattern]


class RegistrationSettings(TypedDict):
    authenticated_user_role_name: str
    roles: NotRequired[RolesSettings | None]
    ta_channel_id: int


class SingleAgentSettings(TypedDict):
    name: str
    engine: str
    tools: list[str]
    prompt: NotRequired[str]
    prompt_files: NotRequired[list[str]]
    tool_required: NotRequired[str]
    output_format: NotRequired[dict]
    reasoning: NotRequired[str]


class Gradable(TypedDict):
    rubric_path: list[str]
    message: NotRequired[str]


class AssignmentFeedbackSettings(TypedDict):
    initial_instructions: str
    gradable_assignments: dict[str, Gradable]
    single_rubric_item_grader: SingleAgentSettings
    project_scanner_agent: SingleAgentSettings


class DebuggingPracticeDuckSettings(TypedDict):
    assessors: dict[str, SingleAgentSettings]
    incomplete_subprocess: NotRequired[SingleAgentSettings]
    incorrect_subprocess: NotRequired[SingleAgentSettings]
    unrelated_subprocess: NotRequired[SingleAgentSettings]
    first_message: str
    feedback_message: str
    rubric_path: str | list[str]


class RubricItemResponse(TypedDict):
    rubric_item: str
    justification: str
    satisfactory: bool


class AgentAsToolSettings(TypedDict):
    doc_string: str
    agent: SingleAgentSettings


class MultiAgentSettings(TypedDict):
    agent: SingleAgentSettings
    agents_as_tools: dict[str, AgentAsToolSettings]


class AgentConversationSettings(TypedDict):
    agent: SingleAgentSettings
    introduction: NotRequired[str]
    file_size_limit: int
    file_type_ext: list[str]


class DuckFactoryConfig(TypedDict):
    builder: str  # module:class path to a DuckFactory


class DuckConfig(TypedDict):
    duck_factory: str
    settings: dict


class ChannelConfig(TypedDict):
    channel_id: int
    duck: DUCK_NAME | DuckConfig
    timeout: int
    channel_name: NotRequired[str]


class ServerConfig(TypedDict):
    server_id: int
    channels: dict[str, ChannelConfig]


class SQLConfig(TypedDict):
    db_type: str
    username: str
    password: str
    host: str
    port: str
    database: str


class RetryProtocol(TypedDict):
    max_retries: int
    delay: int
    backoff: int


class AdminSettings(TypedDict):
    admin_channel_id: int
    admin_role_id: int
    log_level: str
    # This is the log level for the admin channel. It can be 'DEBUG', 'INFO', 'WARNING', 'ERROR', or 'CRITICAL'.


class ReporterConfig(TypedDict):
    gpt_pricing: dict[str, list[float]]


class ResourceConfig(TypedDict):
    source: str
    target: str


class ContainerSettings(TypedDict, total=False):
    timeout: int
    working_dir: str
    network_mode: str
    memory: str
    memory_swap: str
    cpus: int
    pids_limit: int
    read_only_root: bool


class ContainerConfig(TypedDict):
    image: str
    resources: list[ResourceConfig]
    settings: ContainerSettings


class CacheSettings(TypedDict):
    backend: NotRequired[Literal["memory", "database"]]
    prompt: NotRequired[str]
    prompt_files: NotRequired[list[str]]
    engine: NotRequired[str]
    reasoning: NotRequired[str]


class CacheCleanupSettings(TypedDict):
    cleanup_hour: NotRequired[int]
    cleanup_minute: NotRequired[int]


class ContainerTool(TypedDict):
    type: Literal["container_exec"]
    container: str
    description: NotRequired[str]
    cache: NotRequired[CacheSettings]


ToolConfig = ContainerTool


class Config(TypedDict):
    duck_factories: NotRequired[dict[str, DuckFactoryConfig]]  # YAML key: duck-factories
    ducks: dict[DUCK_NAME, DuckConfig]
    servers: dict[str, ServerConfig]
    sql: SQLConfig
    containers: dict[str, ContainerConfig]
    tools: NotRequired[dict[str, ToolConfig]]
    cache_cleanup_settings: NotRequired[CacheCleanupSettings]
    agents_as_tools: NotRequired[dict[str, AgentAsToolSettings]]
    admin_settings: AdminSettings
    ai_completion_retry_protocol: RetryProtocol
    reporter_settings: ReporterConfig
    sender_email: NotRequired[str]
    bot_friends: NotRequired[list[int]]
