"""Phase 28 · 统一配置入口（纯数据，不产生导入副作用）。

原则：
- 只读取显式传入的 env 或 os.environ，不自动 load_dotenv；
- 不在这里连接数据库/Redis/Provider；
- 测试环境必须显式通过隔离校验。
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import os
import re
from typing import Mapping, Optional

PRODUCTION_HOSTS = {"81.70.25.72"}

_SENSITIVE = re.compile(
    r"(password|passwd|token|secret|api_key|apikey|authorization|private_key)",
    re.I)


def redact_value(name, value):
    """按字段名脱敏；空值保持为空。"""
    if _SENSITIVE.search(name or ""):
        return "***" if value not in (None, "", b"") else ""
    return value


class RedactedDataclass:
    """所有配置对象的 repr 默认脱敏，避免日志泄露凭据。"""

    def __repr__(self):
        parts = []
        for f in fields(self):
            if f.name == "provenance":
                continue
            parts.append(f"{f.name}={redact_value(f.name, getattr(self, f.name))!r}")
        return f"{type(self).__name__}({', '.join(parts)})"


@dataclass(frozen=True, repr=False)
class DatabaseSettings(RedactedDataclass):
    host: str = "127.0.0.1"
    port: int = 3306
    name: str = ""
    user: str = ""
    password: str = ""


@dataclass(frozen=True, repr=False)
class RedisSettings(RedactedDataclass):
    host: str = "127.0.0.1"
    port: int = 6379
    password: str = ""
    db: int = 0
    auth_disabled: bool = False


@dataclass(frozen=True, repr=False)
class CRMSettings(RedactedDataclass):
    base_url: str = "http://127.0.0.1:6101"
    internal_token: str = ""
    follower_base_url: str = ""


@dataclass(frozen=True, repr=False)
class MessageSettings(RedactedDataclass):
    mode: str = "DRY_RUN"
    whitelist_phone: str = "8619926823167"
    send_mode: str = "inline"
    send_dry_run: bool = False
    send_permission_strict: bool = True
    outbox_send_only: bool = False
    outbox_send_only_chats: str = ""
    outbox_send_only_recipients: str = ""
    outbound_send_disabled: bool = False
    outbound_disabled_recipients: str = ""
    split_gap_sec: int = 5


@dataclass(frozen=True, repr=False)
class OutboxSettings(RedactedDataclass):
    track_sends: bool = True
    suppress_duplicates: bool = False
    dispatch_mode: str = "inline"
    dispatch_mode_overrides: dict = field(default_factory=dict)


@dataclass(frozen=True, repr=False)
class RuntimeSettings(RedactedDataclass):
    sam_business_image_url: str = ""
    post_deal_silent_wait: float = 5.0
    allowed_chats: str = ""
    allowed_recipients: str = ""
    global_disabled: bool = False
    disabled_recipients: str = ""
    # Phase 34.7：多实例部署开关（默认关 = 进程级单例，保持既有行为）。
    isolated_ports: bool = False


@dataclass(frozen=True, repr=False)
class GreetingSettings(RedactedDataclass):
    autosend: bool = True
    delay_seconds: int = 120
    max_age_minutes: int = 10
    scan_seconds: int = 20
    grace_seconds: int = 20
    outbox_send_only: bool = False
    outbox_send_only_phones: str = ""
    outbox_send_only_recipients: str = ""


@dataclass(frozen=True, repr=False)
class DurableSettings(RedactedDataclass):
    worker_enabled: bool = True
    worker_poll_seconds: float = 1.0
    worker_lease_seconds: int = 60
    worker_max_attempts: int = 5
    worker_retry_base: int = 5
    worker_retry_max: int = 300
    spool_enabled: bool = True
    spool_max_attempts: int = 8
    spool_retry_base: int = 5
    spool_retry_max: int = 600
    spool_lease_seconds: int = 120
    spool_poll_seconds: float = 2.0
    spool_dir: str = ""


@dataclass(frozen=True, repr=False)
class ReconcileSettings(RedactedDataclass):
    enabled: bool = True
    interval: int = 300
    max_age_hours: int = 48
    max_chats: int = 40
    limit: int = 60
    tolerance_sec: int = 30
    max_pages_per_run: int = 5
    max_chat_pages: int = 5
    rate_sleep: float = 0.2
    pause_flag: str = ""
    paused: bool = False


@dataclass(frozen=True, repr=False)
class BackfillSettings(RedactedDataclass):
    enabled: bool = True
    interval: int = 600
    min_msgs: int = 10
    max_per_run: int = 3
    lookback_hours: int = 72


@dataclass(frozen=True, repr=False)
class FollowupScheduleSettings(RedactedDataclass):
    enabled: bool = True
    interval: int = 30
    idle_hours: float = 4.0
    cooldown_hours: float = 20.0
    # 计划步骤迟到超过这么多分钟就不再补发（定时器停摆恢复后避免补发几天前的消息）
    max_late_minutes: int = 120


@dataclass(frozen=True, repr=False)
class QuoteFixSettings(RedactedDataclass):
    enabled: bool = True
    check_seconds: int = 60
    lookback_minutes: int = 240
    max_chats: int = 20


@dataclass(frozen=True, repr=False)
class WebSettings(RedactedDataclass):
    jwt_secret_6001: str = ""
    cors_allow_origins: str = ""
    video_dir: str = ""
    brochure_dir: str = ""


@dataclass(frozen=True, repr=False)
class KickoffSettings(RedactedDataclass):
    enabled: bool = True
    cooldown_seconds: int = 60
    history_limit: int = 30


@dataclass(frozen=True, repr=False)
class PdfAlertSettings(RedactedDataclass):
    enabled: bool = True
    check_seconds: int = 60
    lookback_minutes: int = 30


@dataclass(frozen=True, repr=False)
class DebounceSettings(RedactedDataclass):
    quiet_seconds: float = 4.0
    max_wait_seconds: float = 20.0
    stale_seconds: float = 90.0


@dataclass(frozen=True, repr=False)
class FollowupQuotaSettings(RedactedDataclass):
    enabled: bool = True
    max_per_window: int = 2
    window_hours: int = 36


@dataclass(frozen=True, repr=False)
class ReliabilitySettings(RedactedDataclass):
    enabled: bool = True
    lease_seconds: int = 120
    lock_wait_seconds: float = 20.0


@dataclass(frozen=True, repr=False)
class RagSettings(RedactedDataclass):
    retrieval_url: str = ""
    api_token: str = ""


@dataclass(frozen=True, repr=False)
class UploadSettings(RedactedDataclass):
    max_mb: int = 100
    strict_mime: bool = False


@dataclass(frozen=True, repr=False)
class DedupeSettings(RedactedDataclass):
    window_sec: int = 120
    similarity: float = 0.85


@dataclass(frozen=True, repr=False)
class TestimonialSettings(RedactedDataclass):
    video_url: str = ""
    outbox_send_only: bool = False
    outbox_send_only_phones: str = ""
    outbox_send_only_recipients: str = ""
    # 不允许发「客户见证视频」的业务员（逗号分隔）。
    # 成交后 AI 的见证视频是一个独立能力，按账号开关，不和主业务流程绑死。
    disabled_recipients: str = ""


@dataclass(frozen=True, repr=False)
class IngestSettings(RedactedDataclass):
    profile_analyze_url: str = ""
    profile_analyze_on_message: bool = True


@dataclass(frozen=True, repr=False)
class MediaSendOnlySettings(RedactedDataclass):
    image: bool = False
    image_phones: str = ""
    image_recipients: str = ""
    document: bool = False
    document_phones: str = ""
    document_recipients: str = ""
    video: bool = False
    video_phones: str = ""
    video_recipients: str = ""


@dataclass(frozen=True, repr=False)
class MiscSettings(RedactedDataclass):
    agent_mode_source: str = ""
    auto_start_really_send: bool = False
    mail_storage_base: str = ""
    frontend_port: int = 6003
    cors_origins: str = ""
    offline_lease_seconds: int = 120
    archive_instance_column: str = ""
    receipt_dedupe_recheck_seconds: int = 60
    send_audit_file: str = ""
    media_proxy_max_bytes: int = 0
    outbox_gate_strict: bool = True
    ai_state_audit_enabled: bool = True
    silicon_asr_model: str = ""
    # 「转为成交客户」时是否自动切到成交后 AI（以前需要业务员再点一下，
    # 导致成交客户永远走不到售后流程）；=0 可退回人工选择。
    post_deal_auto_on_close: bool = True


@dataclass(frozen=True, repr=False)
class WorkerSettings(RedactedDataclass):
    max_attempts: int = 5
    retry_base_seconds: int = 30
    retry_max_seconds: int = 900
    enabled: bool = False
    poll_seconds: float = 2.0
    lease_seconds: int = 300
    reaper_grace_seconds: int = 300
    allow_chats: str = ""
    allow_recipients: str = ""


@dataclass(frozen=True, repr=False)
class StorageSettings(RedactedDataclass):
    images_dir: str = ""
    public_base: str = ""


@dataclass(frozen=True, repr=False)
class N8NSettings(RedactedDataclass):
    base_url: str = ""
    internal_token: str = ""


@dataclass(frozen=True, repr=False)
class WebhookSecuritySettings(RedactedDataclass):
    enforce: bool = False
    timestamp_tolerance_seconds: int = 300
    replay_ttl_seconds: int = 600
    rate_limit_per_minute: int = 0


@dataclass(frozen=True, repr=False)
class SecuritySettings(RedactedDataclass):
    approval_action_required: bool = True
    internal_token_required: bool = False
    phase18_test_mode: bool = False
    allow_media_upload: bool = False
    crm_internal_token: str = ""
    crm_internal_token_required: bool = False
    crm_internal_auth_strict: bool = False
    auth_secret_key: str = ""
    agent_internal_token: str = ""
    test_provider_credentials_allowed: bool = False


@dataclass(frozen=True, repr=False)
class CrmStateSettings(RedactedDataclass):
    source: str = "db"
    fallback: str = "fail_closed"
    fallback_errors: str = "timeout,unavailable"
    gate_mode: str = "db"


@dataclass(frozen=True, repr=False)
class IfpSettings(RedactedDataclass):
    recipients: str = "sam"
    default_recipient: str = "sam"


@dataclass(frozen=True, repr=False)
class AgentCrmSettings(RedactedDataclass):
    source: str = "auto"
    write_source: str = "crm"


@dataclass(frozen=True, repr=False)
class ResearchSettings(RedactedDataclass):
    tavily_api_key: str = ""
    tavily_search_url: str = "https://tavily.sharyuke.com/api/proxy/search"
    tavily_auth_prefix: str = ""
    openai_api_base: str = ""
    openai_api_key: str = ""
    ark_api_key: str = ""
    async_enabled: bool = True
    summary_model: str = "deepseek-v4-flash"


@dataclass(frozen=True, repr=False)
class FollowupSettings(RedactedDataclass):
    model: str = "deepseek-v4-flash"
    min_minutes: int = 30
    max_hours: int = 48
    default_hours: float = 6.0
    bootstrap_hours: float = 3.0
    content_match_ratio: float = 0.92
    step_min_gap_min: int = 30
    purge_keep_days: int = 7
    purge_every_days: int = 7


@dataclass(frozen=True, repr=False)
class IfpVideoSettings(RedactedDataclass):
    url: str = "http://127.0.0.1:8080/video/sent_case.mp4"
    text: str = "Here is a short video so you can see who we are and what we do."
    greeting_mark: str = "reaching out to OMNIAI"
    max_age_hours: float = 24.0
    reply_max_minutes: float = 30.0


@dataclass(frozen=True, repr=False)
class ImageSettings(RedactedDataclass):
    api_key: str = ""
    dir: str = ""
    public_base: str = ""
    base_url: str = "https://api.siliconflow.cn/v1"


@dataclass(frozen=True, repr=False)
class AgentModelSettings(RedactedDataclass):
    timeout_seconds: float = 180.0
    retries: int = 0
    model: str = ""
    max_turns: int = 25


@dataclass(frozen=True, repr=False)
class MediaSettings(RedactedDataclass):
    case_video_led_url: str = ""
    case_video_lcd_url: str = ""
    ifp_pdf_base: str = ""
    brochure_base: str = ""
    brochure_local_dir: str = ""
    brochure_local_base: str = "http://127.0.0.1:6003/pdf"
    parse_global_limit: int = 4
    parse_per_chat_limit: int = 2
    vlm_poll_attempts: int = 12
    vlm_poll_delay: float = 3.0
    video_public_base: str = "http://127.0.0.1:8080/video"


@dataclass(frozen=True, repr=False)
class WhatsAppSettings(RedactedDataclass):
    token_elian: str = ""
    token_johnny: str = ""
    token_flori: str = ""
    token_ethan: str = ""
    token_sam: str = ""
    base_url: str = "https://api.ultramsg.com"
    disabled_instances: str = ""
    default_account: str = "ethan.dai"


@dataclass(frozen=True, repr=False)
class SkillSettings(RedactedDataclass):
    model: str = "deepseek-v4-flash"
    max_tokens: int = 3000
    silence_minutes: int = 60


@dataclass(frozen=True, repr=False)
class AppSettings(RedactedDataclass):
    env: str = "development"
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    crm: CRMSettings = CRMSettings()
    message: MessageSettings = MessageSettings()
    outbox: OutboxSettings = OutboxSettings()
    runtime: RuntimeSettings = RuntimeSettings()
    greeting: GreetingSettings = GreetingSettings()
    durable: DurableSettings = DurableSettings()
    reconcile: ReconcileSettings = ReconcileSettings()
    backfill: BackfillSettings = BackfillSettings()
    followup_schedule: FollowupScheduleSettings = FollowupScheduleSettings()
    quote_fix: QuoteFixSettings = QuoteFixSettings()
    web: WebSettings = WebSettings()
    kickoff: KickoffSettings = KickoffSettings()
    pdf_alert: PdfAlertSettings = PdfAlertSettings()
    debounce: DebounceSettings = DebounceSettings()
    followup_quota: FollowupQuotaSettings = FollowupQuotaSettings()
    reliability: ReliabilitySettings = ReliabilitySettings()
    rag: RagSettings = RagSettings()
    upload: UploadSettings = UploadSettings()
    dedupe: DedupeSettings = DedupeSettings()
    testimonial: TestimonialSettings = TestimonialSettings()
    ingest: IngestSettings = IngestSettings()
    media_send_only: MediaSendOnlySettings = MediaSendOnlySettings()
    misc: MiscSettings = MiscSettings()
    worker: WorkerSettings = WorkerSettings()
    storage: StorageSettings = StorageSettings()
    n8n: N8NSettings = N8NSettings()
    webhook: WebhookSecuritySettings = WebhookSecuritySettings()
    security: SecuritySettings = SecuritySettings()
    crm_state: CrmStateSettings = CrmStateSettings()
    ifp: IfpSettings = IfpSettings()
    agent_crm: AgentCrmSettings = AgentCrmSettings()
    research: ResearchSettings = ResearchSettings()
    followup: FollowupSettings = FollowupSettings()
    ifp_video: IfpVideoSettings = IfpVideoSettings()
    image: ImageSettings = ImageSettings()
    model: AgentModelSettings = AgentModelSettings()
    media: MediaSettings = MediaSettings()
    whatsapp: WhatsAppSettings = WhatsAppSettings()
    skill: SkillSettings = SkillSettings()
    provenance: dict = field(default_factory=dict, compare=False, repr=False)


def _int(value: Optional[str], default: int) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return default



class _TrackedEnv(Mapping):
    """记录每个配置键的来源：env（显式存在）或 default（回退）。"""

    def __init__(self, data):
        self._data = data
        self.provenance = {}

    def get(self, key, default=None):
        if key in self._data:
            self.provenance[key] = "env"
            return self._data[key]
        self.provenance[key] = "default"
        return default

    def __getitem__(self, key):
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)


def load_settings(env: Optional[Mapping[str, str]] = None) -> AppSettings:
    e = _TrackedEnv(os.environ if env is None else env)
    return AppSettings(
        env=(e.get("APP_ENV") or "development").strip().lower(),
        database=DatabaseSettings(
            host=(e.get("WORKFLOW_DB_HOST") or e.get("WHATSAPP_DB_HOST") or "127.0.0.1").strip(),
            port=_int(e.get("WORKFLOW_DB_PORT") or e.get("WHATSAPP_DB_PORT"), 3306),
            name=(e.get("WORKFLOW_DB_NAME") or e.get("WHATSAPP_DB_NAME") or "").strip(),
            user=(e.get("WORKFLOW_DB_USER") or e.get("WHATSAPP_DB_USER") or "").strip(),
            password=(e.get("WORKFLOW_DB_PASSWORD") or e.get("WHATSAPP_DB_PASSWORD") or ""),
        ),
        redis=RedisSettings(
            host=(e.get("REDIS_HOST") or "127.0.0.1").strip(),
            port=_int(e.get("REDIS_PORT"), 6379),
            password=e.get("REDIS_PASSWORD") or "",
            db=_int(e.get("REDIS_DB"), 0),
            auth_disabled=(e.get("REDIS_AUTH_DISABLED") or "0").strip() == "1",
        ),
        crm=CRMSettings(
            base_url=(e.get("CRM_BASE_URL") or "http://127.0.0.1:6101").rstrip("/"),
            internal_token=e.get("CRM_INTERNAL_TOKEN") or "",
            follower_base_url=(e.get("FOLLOWER_BASE_URL") or "").rstrip("/"),
        ),
        message=MessageSettings(
            mode=(e.get("MESSAGE_MODE") or "DRY_RUN").strip().upper(),
            whitelist_phone=(e.get("REAL_SEND_WHITELIST_PHONE") or "8619926823167").strip(),
            send_mode=(e.get("MESSAGE_SEND_MODE") or "inline").strip().lower(),
            send_dry_run=(e.get("MESSAGE_SEND_DRY_RUN") or "0").strip() == "1",
            send_permission_strict=(e.get("SEND_PERMISSION_STRICT") or "1").strip() != "0",
            outbox_send_only=(e.get("OUTBOX_SEND_ONLY") or "0").strip() == "1",
            outbox_send_only_chats=(e.get("OUTBOX_SEND_ONLY_CHATS") or "").strip(),
            outbox_send_only_recipients=(e.get("OUTBOX_SEND_ONLY_RECIPIENTS") or "").strip(),
            outbound_send_disabled=(e.get("OUTBOUND_SEND_DISABLED") or "0").strip() == "1",
            outbound_disabled_recipients=(e.get("OUTBOUND_DISABLED_RECIPIENTS") or "").strip(),
            split_gap_sec=_int(e.get("OUTGOING_SPLIT_GAP_SEC"), 5),
        ),
        outbox=OutboxSettings(
            track_sends=(e.get("OUTBOX_TRACK_SENDS") or "1").strip() == "1",
            suppress_duplicates=(e.get("OUTBOX_SUPPRESS_DUPLICATES") or "0").strip() == "1",
            dispatch_mode=(e.get("OUTBOX_DISPATCH_MODE") or "inline").strip().lower(),
            dispatch_mode_overrides={
                k[len("OUTBOX_DISPATCH_MODE_"):].lower(): (v or "").strip().lower()
                for k, v in e.items()
                if k.startswith("OUTBOX_DISPATCH_MODE_") and (v or "").strip()
            },
        ),
        runtime=RuntimeSettings(
            sam_business_image_url=(e.get("SAM_BUSINESS_IMAGE_URL") or "").strip(),
            post_deal_silent_wait=float(e.get("POST_DEAL_SILENT_WAIT") or 5),
            allowed_chats=(e.get("AI_ALLOWED_CHATS") or "").strip(),
            allowed_recipients=(e.get("AI_ALLOWED_RECIPIENTS") or "").strip(),
            global_disabled=(e.get("AI_GLOBAL_DISABLED") or "0").strip() == "1",
            disabled_recipients=(e.get("AI_DISABLED_RECIPIENTS") or "").strip(),
            isolated_ports=(e.get("RUNTIME_ISOLATED_PORTS") or "0").strip().lower()
            in ("1", "true", "yes", "on"),
        ),
        greeting=GreetingSettings(
            autosend=(e.get("GREETING_VIDEO_AUTOSEND") or "1").strip() == "1",
            delay_seconds=_int(e.get("GREETING_VIDEO_DELAY_SECONDS"), 120),
            max_age_minutes=_int(e.get("GREETING_VIDEO_MAX_AGE_MINUTES"), 10),
            scan_seconds=_int(e.get("GREETING_VIDEO_SCAN_SECONDS"), 20),
            grace_seconds=_int(e.get("GREETING_VIDEO_GRACE_SECONDS"), 20),
            outbox_send_only=(e.get("OUTBOX_GREETING_SEND_ONLY") or "0").strip() == "1",
            outbox_send_only_phones=(e.get("OUTBOX_GREETING_SEND_ONLY_PHONES") or "").strip(),
            outbox_send_only_recipients=(e.get("OUTBOX_GREETING_SEND_ONLY_RECIPIENTS") or "").strip(),
        ),
        durable=DurableSettings(
            worker_enabled=(e.get("DURABLE_WORKER_ENABLED") or "1").strip() == "1",
            worker_poll_seconds=float(e.get("DURABLE_WORKER_POLL_SECONDS") or 1.0),
            worker_lease_seconds=_int(e.get("DURABLE_WORKER_LEASE_SECONDS"), 60),
            worker_max_attempts=_int(e.get("DURABLE_WORKER_MAX_ATTEMPTS"), 5),
            worker_retry_base=_int(e.get("DURABLE_WORKER_RETRY_BASE_SECONDS"), 5),
            worker_retry_max=_int(e.get("DURABLE_WORKER_RETRY_MAX_SECONDS"), 300),
            spool_enabled=(e.get("DURABLE_SPOOL_ENABLED") or "1").strip() == "1",
            spool_max_attempts=_int(e.get("DURABLE_SPOOL_MAX_ATTEMPTS"), 8),
            spool_retry_base=_int(e.get("DURABLE_SPOOL_RETRY_BASE_SECONDS"), 5),
            spool_retry_max=_int(e.get("DURABLE_SPOOL_RETRY_MAX_SECONDS"), 600),
            spool_lease_seconds=_int(e.get("DURABLE_SPOOL_LEASE_SECONDS"), 120),
            spool_poll_seconds=float(e.get("DURABLE_SPOOL_POLL_SECONDS") or 2.0),
            spool_dir=(e.get("DURABLE_SPOOL_DIR") or "").strip(),
        ),
        reconcile=ReconcileSettings(
            enabled=(e.get("MSG_RECONCILE_ENABLED") or "1").strip() == "1",
            interval=_int(e.get("MSG_RECONCILE_INTERVAL"), 300),
            max_age_hours=_int(e.get("MSG_RECONCILE_MAX_AGE_HOURS"), 48),
            max_chats=_int(e.get("MSG_RECONCILE_MAX_CHATS"), 40),
            limit=_int(e.get("MSG_RECONCILE_LIMIT"), 60),
            tolerance_sec=_int(e.get("MSG_RECONCILE_TOLERANCE_SEC"), 30),
            max_pages_per_run=_int(e.get("MSG_RECONCILE_MAX_PAGES_PER_RUN"), 5),
            max_chat_pages=_int(e.get("MSG_RECONCILE_MAX_CHAT_PAGES"), 5),
            rate_sleep=float(e.get("MSG_RECONCILE_RATE_SLEEP") or 0.2),
            pause_flag=(e.get("MSG_RECONCILE_PAUSE_FLAG") or "").strip(),
            paused=(e.get("MSG_RECONCILE_PAUSED") or "0").strip() == "1",
        ),
        backfill=BackfillSettings(
            enabled=(e.get("PROJECT_BACKFILL_ENABLED") or "1").strip() == "1",
            interval=_int(e.get("PROJECT_BACKFILL_INTERVAL"), 600),
            min_msgs=_int(e.get("PROJECT_BACKFILL_MIN_MSGS"), 10),
            max_per_run=_int(e.get("PROJECT_BACKFILL_MAX_PER_RUN"), 3),
            lookback_hours=_int(e.get("PROJECT_BACKFILL_LOOKBACK_HOURS"), 72),
        ),
        followup_schedule=FollowupScheduleSettings(
            enabled=(e.get("FOLLOWUP_SCHED_ENABLED") or "1").strip() == "1",
            interval=_int(e.get("FOLLOWUP_SCHED_INTERVAL"), 30),
            idle_hours=float(e.get("FOLLOWUP_IDLE_HOURS") or 4),
            cooldown_hours=float(e.get("FOLLOWUP_COOLDOWN_HOURS") or 20),
            max_late_minutes=_int(e.get("FOLLOWUP_MAX_LATE_MINUTES"), 120),
        ),
        quote_fix=QuoteFixSettings(
            enabled=(e.get("QUOTE_FIX_ENABLED") or "1").strip() == "1",
            check_seconds=_int(e.get("QUOTE_FIX_CHECK_SECONDS"), 60),
            lookback_minutes=_int(e.get("QUOTE_FIX_LOOKBACK_MINUTES"), 240),
            max_chats=_int(e.get("QUOTE_FIX_MAX_CHATS"), 20),
        ),
        web=WebSettings(
            jwt_secret_6001=(e.get("JWT_SECRET_6001") or "").strip(),
            cors_allow_origins=(e.get("CORS_ALLOW_ORIGINS") or "").strip(),
            video_dir=(e.get("VIDEO_DIR") or "").strip(),
            brochure_dir=(e.get("BROCHURE_LOCAL_DIR") or "").strip(),
        ),
        kickoff=KickoffSettings(
            enabled=(e.get("KICKOFF_ON_SWITCH") or "1").strip() == "1",
            cooldown_seconds=_int(e.get("KICKOFF_COOLDOWN_SECONDS"), 60),
            history_limit=_int(e.get("KICKOFF_HISTORY_LIMIT"), 30),
        ),
        pdf_alert=PdfAlertSettings(
            enabled=(e.get("PDF_ALERT_ENABLED") or "1").strip() == "1",
            check_seconds=_int(e.get("PDF_ALERT_CHECK_SECONDS"), 60),
            lookback_minutes=_int(e.get("PDF_ALERT_LOOKBACK_MINUTES"), 30),
        ),
        debounce=DebounceSettings(
            quiet_seconds=float(e.get("REPLY_QUIET_SECONDS") or 4),
            max_wait_seconds=float(e.get("REPLY_MAX_WAIT_SECONDS") or 20),
            stale_seconds=float(e.get("REPLY_STALE_SECONDS") or 90),
        ),
        followup_quota=FollowupQuotaSettings(
            enabled=(e.get("FOLLOWUP_QUOTA_ENABLED") or "1").strip() == "1",
            max_per_window=_int(e.get("FOLLOWUP_QUOTA_MAX"), 2),
            window_hours=_int(e.get("FOLLOWUP_QUOTA_HOURS"), 36),
        ),
        reliability=ReliabilitySettings(
            enabled=(e.get("AI_RELIABILITY_ENABLED") or "1").strip() == "1",
            lease_seconds=_int(e.get("AI_RELIABILITY_LEASE_SECONDS"), 120),
            lock_wait_seconds=float(e.get("AI_RELIABILITY_LOCK_WAIT_SECONDS") or 20),
        ),
        rag=RagSettings(
            retrieval_url=(e.get("RAGFLOW_RETRIEVAL_URL")
                           or e.get("RAGFLOW_BASE_URL") or "").strip(),
            api_token=(e.get("RAGFLOW_API_TOKEN") or "").strip(),
        ),
        upload=UploadSettings(
            max_mb=_int(e.get("MAX_UPLOAD_MB"), 100),
            strict_mime=(e.get("UPLOAD_STRICT_MIME") or "0").strip() == "1",
        ),
        dedupe=DedupeSettings(
            window_sec=_int(e.get("REPLY_DEDUPE_WINDOW"), 120),
            similarity=float(e.get("REPLY_DEDUPE_SIMILARITY") or 0.85),
        ),
        testimonial=TestimonialSettings(
            video_url=(e.get("TESTIMONIAL_VIDEO_URL") or "").strip(),
            outbox_send_only=(e.get("OUTBOX_TESTIMONIAL_SEND_ONLY") or "0").strip() == "1",
            outbox_send_only_phones=(e.get("OUTBOX_TESTIMONIAL_SEND_ONLY_PHONES") or "").strip(),
            outbox_send_only_recipients=(e.get("OUTBOX_TESTIMONIAL_SEND_ONLY_RECIPIENTS") or "").strip(),
            disabled_recipients=(e.get("TESTIMONIAL_DISABLED_RECIPIENTS") or "").strip(),
        ),
        ingest=IngestSettings(
            profile_analyze_url=(e.get("PROFILE_ANALYZE_URL") or "").strip(),
            profile_analyze_on_message=(
                e.get("PROFILE_ANALYZE_ON_MESSAGE") or "1").strip() == "1",
        ),
        media_send_only=MediaSendOnlySettings(
            image=(e.get("OUTBOX_IMAGE_SEND_ONLY") or "0").strip() == "1",
            image_phones=(e.get("OUTBOX_IMAGE_SEND_ONLY_PHONES") or "").strip(),
            image_recipients=(e.get("OUTBOX_IMAGE_SEND_ONLY_RECIPIENTS") or "").strip(),
            document=(e.get("OUTBOX_DOCUMENT_SEND_ONLY") or "0").strip() == "1",
            document_phones=(e.get("OUTBOX_DOCUMENT_SEND_ONLY_PHONES") or "").strip(),
            document_recipients=(e.get("OUTBOX_DOCUMENT_SEND_ONLY_RECIPIENTS") or "").strip(),
            video=(e.get("OUTBOX_VIDEO_SEND_ONLY") or "0").strip() == "1",
            video_phones=(e.get("OUTBOX_VIDEO_SEND_ONLY_PHONES") or "").strip(),
            video_recipients=(e.get("OUTBOX_VIDEO_SEND_ONLY_RECIPIENTS") or "").strip(),
        ),
        misc=MiscSettings(
            agent_mode_source=(e.get("AGENT_MODE_SOURCE") or "").strip(),
            auto_start_really_send=(e.get("AUTO_START_REALLY_SEND") or "0").strip() == "1",
            mail_storage_base=(e.get("MAIL_STORAGE_BASE") or "").strip(),
            frontend_port=_int(e.get("FRONTEND_PORT"), 6003),
            cors_origins=(e.get("CORS_ALLOW_ORIGINS") or "").strip(),
            offline_lease_seconds=_int(e.get("OFFLINE_LEASE_SECONDS"), 120),
            archive_instance_column=(e.get("ARCHIVE_INSTANCE_COLUMN") or "").strip(),
            receipt_dedupe_recheck_seconds=_int(e.get("RECEIPT_DEDUPE_RECHECK_SECONDS"), 60),
            send_audit_file=(e.get("SEND_AUDIT_FILE") or "").strip(),
            media_proxy_max_bytes=_int(e.get("MEDIA_PROXY_MAX_BYTES"), 0),
            outbox_gate_strict=(e.get("OUTBOX_GATE_STRICT") or "1").strip() != "0",
            ai_state_audit_enabled=(e.get("AI_STATE_AUDIT_ENABLED") or "1").strip() != "0",
            silicon_asr_model=(e.get("SILICON_ASR_MODEL") or "").strip(),
            post_deal_auto_on_close=(e.get("POST_DEAL_AUTO_ON_CLOSE") or "1").strip() == "1",
        ),
        worker=WorkerSettings(
            max_attempts=_int(e.get("OUTBOX_WORKER_MAX_ATTEMPTS"), 5),
            retry_base_seconds=_int(e.get("OUTBOX_RETRY_BASE_SECONDS"), 30),
            retry_max_seconds=_int(e.get("OUTBOX_RETRY_MAX_SECONDS"), 900),
            enabled=(e.get("OUTBOX_WORKER_ENABLED") or "0").strip() == "1",
            poll_seconds=float(e.get("OUTBOX_WORKER_POLL_SECONDS") or 2),
            lease_seconds=_int(e.get("OUTBOX_WORKER_LEASE_SECONDS"), 300),
            reaper_grace_seconds=_int(e.get("OUTBOX_REAPER_GRACE_SECONDS"), 300),
            allow_chats=(e.get("OUTBOX_WORKER_ALLOW_CHATS") or "").strip(),
            allow_recipients=(e.get("OUTBOX_WORKER_ALLOW_RECIPIENTS") or "").strip(),
        ),
        storage=StorageSettings(
            images_dir=(e.get("NGINX_IMAGES_DIR") or "").strip(),
            public_base=(e.get("IMAGE_PUBLIC_BASE") or "").strip(),
        ),
        n8n=N8NSettings(
            base_url=(e.get("N8N_BASE_URL") or "").rstrip("/"),
            internal_token=e.get("N8N_INTERNAL_TOKEN") or "",
        ),
        webhook=WebhookSecuritySettings(
            enforce=(e.get("WEBHOOK_GUARD_ENFORCE") or "0").strip() == "1",
            timestamp_tolerance_seconds=_int(e.get("WEBHOOK_TS_TOLERANCE"), 300),
            replay_ttl_seconds=_int(e.get("WEBHOOK_REPLAY_TTL"), 600),
            rate_limit_per_minute=_int(e.get("WEBHOOK_RATE_LIMIT"), 0),
        ),
        security=SecuritySettings(
            approval_action_required=(
                e.get("SECURITY_APPROVAL_ACTION_REQUIRED") or "1"
            ).strip() == "1",
            internal_token_required=(
                e.get("SECURITY_INTERNAL_TOKEN_REQUIRED") or "0"
            ).strip() == "1",
            phase18_test_mode=(e.get("PHASE18_TEST_MODE") or "0").strip() == "1",
            allow_media_upload=(e.get("PHASE27_ALLOW_MEDIA_UPLOAD") or "0").strip() == "1",
            crm_internal_token=(e.get("CRM_INTERNAL_TOKEN") or "").strip(),
            crm_internal_token_required=(
                e.get("CRM_INTERNAL_TOKEN_REQUIRED") or "0").strip() == "1",
            crm_internal_auth_strict=(
                e.get("CRM_INTERNAL_AUTH_STRICT") or "0").strip() == "1",
            auth_secret_key=(e.get("AUTH_SECRET_KEY") or "").strip(),
            agent_internal_token=(e.get("AGENT_INTERNAL_TOKEN") or "").strip(),
            test_provider_credentials_allowed=(
                e.get("SECURITY_TEST_PROVIDER_OK") or "0").strip() == "1",
        ),
        crm_state=CrmStateSettings(
            source=(e.get("CRM_STATE_SOURCE") or "db").strip().lower(),
            fallback=(e.get("CRM_STATE_FALLBACK") or "fail_closed").strip().lower(),
            fallback_errors=(e.get("CRM_STATE_FALLBACK_ERRORS")
                             or "timeout,unavailable").strip(),
            gate_mode=(e.get("CRM_GATE_MODE") or "db").strip().lower(),
        ),
        ifp=IfpSettings(
            recipients=(e.get("IFP_RECIPIENTS") or "sam").strip(),
            default_recipient=(e.get("IFP_DEFAULT_RECIPIENT") or "sam").strip().lower(),
        ),
        agent_crm=AgentCrmSettings(
            source=(e.get("AGENT_CRM_SOURCE") or "auto").strip().lower(),
            write_source=(e.get("AGENT_CRM_WRITE_SOURCE") or "crm").strip().lower(),
        ),
        research=ResearchSettings(
            tavily_api_key=e.get("TAVILY_API_KEY") or "",
            tavily_search_url=(e.get("TAVILY_SEARCH_URL")
                               or "https://tavily.sharyuke.com/api/proxy/search"),
            tavily_auth_prefix=e.get("TAVILY_AUTH_PREFIX") or "",
            openai_api_base=e.get("OPENAI_API_BASE") or "",
            openai_api_key=e.get("OPENAI_API_KEY") or "",
            ark_api_key=e.get("ARK_API_KEY") or "",
            summary_model=(e.get("SUMMARY_MODEL") or "deepseek-v4-flash"),
            async_enabled=(e.get("COMPANY_RESEARCH_ASYNC", "true").strip().lower()
                           not in ("0", "false", "no")),
        ),
        followup=FollowupSettings(
            model=(e.get("FOLLOWUP_PLAN_MODEL") or "deepseek-v4-flash").strip(),
            min_minutes=_int(e.get("FOLLOWUP_MIN_MINUTES"), 30),
            max_hours=_int(e.get("FOLLOWUP_MAX_HOURS"), 48),
            default_hours=float(e.get("FOLLOWUP_DEFAULT_HOURS") or 6),
            bootstrap_hours=float(e.get("FOLLOWUP_BOOTSTRAP_HOURS") or 3),
            content_match_ratio=float(e.get("FOLLOWUP_CONTENT_MATCH_RATIO") or 0.92),
            step_min_gap_min=_int(e.get("FOLLOWUP_STEP_MIN_GAP_MIN"), 30),
            purge_keep_days=_int(e.get("FOLLOWUP_PURGE_KEEP_DAYS"), 7),
            purge_every_days=_int(e.get("FOLLOWUP_PURGE_EVERY_DAYS"), 7),
        ),
        ifp_video=IfpVideoSettings(
            url=(e.get("IFP_VIDEO_URL")
                 or "http://127.0.0.1:8080/video/sent_case.mp4"),
            text=(e.get("IFP_VIDEO_TEXT")
                  or "Here is a short video so you can see who we are and what we do."),
            greeting_mark=(e.get("IFP_GREETING_MARK")
                           or "reaching out to OMNIAI"),
            max_age_hours=float(e.get("IFP_VIDEO_MAX_AGE_HOURS") or 24),
            reply_max_minutes=float(e.get("IFP_REPLY_VIDEO_MAX_MINUTES") or 30),
        ),
        image=ImageSettings(
            api_key=(e.get("SILICONFLOW_API_KEY") or e.get("silicon_api_key") or ""),
            dir=(e.get("NGINX_IMAGES_DIR") or "").strip(),
            public_base=(e.get("IMAGE_PUBLIC_BASE") or "").strip(),
            base_url=(e.get("SILICONFLOW_BASE_URL")
                      or "https://api.siliconflow.cn/v1").rstrip("/"),
        ),
        model=AgentModelSettings(
            timeout_seconds=float(e.get("AGENT_MODEL_TIMEOUT_SEC") or 180),
            retries=_int(e.get("AGENT_MODEL_RETRIES"), 0),
            model=(e.get("AGENT_MODEL_NAME") or "").strip(),
            max_turns=_int(e.get("AGENT_MAX_TURNS"), 25),
        ),
        media=MediaSettings(
            case_video_led_url=e.get("CASE_VIDEO_LED_URL") or "",
            case_video_lcd_url=e.get("CASE_VIDEO_LCD_URL") or "",
            ifp_pdf_base=e.get("IFP_PDF_BASE") or "",
            brochure_base=e.get("BROCHURE_BASE") or "",
            brochure_local_dir=e.get("BROCHURE_LOCAL_DIR") or "",
            brochure_local_base=(e.get("BROCHURE_LOCAL_BASE")
                                 or "http://127.0.0.1:6003/pdf"),
            parse_global_limit=_int(e.get("MEDIA_PARSE_GLOBAL"), 4),
            parse_per_chat_limit=_int(e.get("MEDIA_PARSE_PER_CHAT"), 2),
            vlm_poll_attempts=_int(e.get("VLM_POLL_ATTEMPTS"), 12),
            vlm_poll_delay=float(e.get("VLM_POLL_DELAY") or 3),
            video_public_base=(e.get("VIDEO_PUBLIC_BASE")
                               or "http://127.0.0.1:8080/video"),
        ),
        whatsapp=WhatsAppSettings(
            token_elian=e.get("ULTRAMSG_TOKEN_ELIAN") or "",
            token_johnny=e.get("ULTRAMSG_TOKEN_JOHNNY") or "",
            token_flori=e.get("ULTRAMSG_TOKEN_FLORI") or "",
            token_ethan=e.get("ULTRAMSG_TOKEN_ETHAN") or "",
            token_sam=e.get("ULTRAMSG_TOKEN_SAM") or "",
            base_url=(e.get("ULTRAMSG_BASE_URL") or "https://api.ultramsg.com").rstrip("/"),
            disabled_instances=(e.get("OUTBOUND_DISABLED_INSTANCES") or "").strip(),
            default_account=(e.get("AGENT_TOOL_SEND_ACCOUNT") or "ethan.dai").strip(),
        ),
        skill=SkillSettings(
            model=(e.get("SKILL_MODEL") or e.get("MODEL_NAME")
                   or "deepseek-v4-flash"),
            max_tokens=_int(e.get("SKILL_MAX_TOKENS"), 3000),
            silence_minutes=_int(e.get("PROFILE_SILENCE_MINUTES"), 60),
        ),
        provenance=dict(e.provenance),
    )


def validate_test_isolation(s: AppSettings) -> None:
    """测试环境 fail-closed 校验；不通过直接抛异常。"""
    if s.env not in ("test", "testing"):
        raise ValueError("APP_ENV must be test/testing for isolated tests")

    def _is_prod(value: str) -> bool:
        text = (value or "").strip()
        host = text
        if "://" in text:
            try:
                from urllib.parse import urlparse
                host = urlparse(text).hostname or ""
            except Exception:
                host = ""
        return bool(host) and (host in PRODUCTION_HOSTS
                               or any(h in host for h in PRODUCTION_HOSTS))

    if _is_prod(s.database.host):
        raise ValueError("test database must not point to production host")
    if _is_prod(s.redis.host):
        raise ValueError("test Redis must not point to production host")
    if _is_prod(s.crm.base_url):
        raise ValueError("test CRM must not point to production host")
    if not s.crm.base_url.endswith((":6101", ":6103")):
        raise ValueError("test CRM base_url must point to 6101/6103")
    if s.message.mode != "DRY_RUN":
        raise ValueError("test message mode must be DRY_RUN")
    if s.database.port == 3306 or not s.database.name.endswith("_test"):
        raise ValueError("test database must use an isolated port and *_test name")
    if s.redis.port != 6380:
        raise ValueError("test Redis must use isolated port 6380")
    if not s.n8n.base_url or ":5679" not in s.n8n.base_url:
        raise ValueError("test N8N must point to 5679")
    if _is_prod(s.n8n.base_url):
        raise ValueError("test N8N must not point to production host")
    for _path in (s.media.brochure_local_dir, s.image.dir,
                  s.web.video_dir, s.media.brochure_base,
                  s.storage.images_dir, s.storage.public_base,
                  s.image.public_base, s.misc.mail_storage_base):
        if _path and any(marker in _path for marker in
                         ("/opt/nginx", "/var/www", "81.70.25.72")):
            raise ValueError("test file storage must not use production path")
    _provider_keys = (
        s.whatsapp.token_elian, s.whatsapp.token_johnny,
        s.whatsapp.token_flori, s.whatsapp.token_ethan,
        s.whatsapp.token_sam, s.research.openai_api_key,
        s.research.ark_api_key, s.image.api_key,
    )
    if any(_provider_keys) and not s.security.test_provider_credentials_allowed:
        raise ValueError("test Provider credentials require SECURITY_TEST_PROVIDER_OK=1")
    if s.worker.enabled or s.durable.worker_enabled:
        raise ValueError("test workers/consumers must be disabled")
