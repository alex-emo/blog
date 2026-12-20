"""全局配置：全部从环境变量 / .env 读取，集中在一处方便部署。"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录（app/ 的上一级）
BASE_DIR = Path(__file__).resolve().parent.parent

# 先加载 .env，再读环境变量，这样 .env 里的值可以被真实环境变量覆盖
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


class Settings:
    """运行时配置。部署时通过 systemd EnvironmentFile 注入。"""

    def __init__(self) -> None:
        # ---- 站点信息 ----
        self.site_name: str = os.getenv("SITE_NAME", "我的博客")
        self.site_description: str = os.getenv("SITE_DESCRIPTION", "记录技术与生活。")
        self.site_url: str = os.getenv("SITE_URL", "http://localhost:8000").rstrip("/")
        self.site_author: str = os.getenv("SITE_AUTHOR", "站长")
        self.site_signature: str = os.getenv("SITE_SIGNATURE", "")
        self.site_avatar: str = os.getenv("SITE_AVATAR", "/static/img/avatar.png")
        self.site_email: str = os.getenv("SITE_EMAIL", "")
        self.site_x: str = os.getenv("SITE_X", "")  # X / Twitter 用户名
        self.site_telegram: str = os.getenv("SITE_TELEGRAM", "")
        self.site_github: str = os.getenv("SITE_GITHUB", "")  # GitHub 用户名
        self.site_timezone: str = os.getenv("SITE_TIMEZONE", "Asia/Shanghai")
        self.site_language: str = os.getenv("SITE_LANGUAGE", "zh-CN")

        # ---- 版权 / 许可 / 关于 ----
        self.article_license_name: str = os.getenv(
            "ARTICLE_LICENSE_NAME", "CC BY-NC-ND 4.0"
        )
        self.article_license_url: str = os.getenv(
            "ARTICLE_LICENSE_URL",
            "https://creativecommons.org/licenses/by-nc-nd/4.0/",
        )
        self.code_license_name: str = os.getenv("CODE_LICENSE_NAME", "GPL-3.0")
        self.code_license_url: str = os.getenv(
            "CODE_LICENSE_URL", "https://www.gnu.org/licenses/gpl-3.0.html"
        )
        self.about_signoff: str = os.getenv("ABOUT_SIGNOFF", "")

        # ---- 纪念日彩蛋动画窗口（MM-DD；留空关闭） ----
        self.pride_window_start: str = os.getenv("PRIDE_WINDOW_START", "")
        self.pride_window_end: str = os.getenv("PRIDE_WINDOW_END", "")

        # ---- 数据库 / 媒体 ----
        default_db = BASE_DIR / "blog.db"
        self.database_url: str = os.getenv(
            "DATABASE_URL", f"sqlite:///{default_db.as_posix()}"
        )
        self.media_dir: Path = Path(os.getenv("MEDIA_DIR") or (BASE_DIR / "media"))
        self.media_url_prefix: str = "/media"

        # ---- 正文字体（按文章生成子集用） ----
        self.font_regular: str = os.getenv(
            "FONT_REGULAR", "/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc"
        )
        self.font_bold: str = os.getenv(
            "FONT_BOLD", "/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc"
        )
        self.font_regular_index: int = _int("FONT_REGULAR_INDEX", 2)
        self.font_bold_index: int = _int("FONT_BOLD_INDEX", 2)

        # ---- 安全 ----
        self.secret_key: str = os.getenv("SECRET_KEY") or ""
        if not self.secret_key:
            # 开发环境兜底：进程重启后所有登录态失效（生产必须显式配置）
            self.secret_key = secrets.token_hex(32)
            self.secret_key_is_temporary = True
        else:
            self.secret_key_is_temporary = False

        self.session_cookie: str = os.getenv("SESSION_COOKIE", "blog_admin_session")
        self.session_max_age: int = _int("SESSION_MAX_AGE", 14 * 24 * 3600)  # 14 天
        # 后台设备白名单（可信设备 Cookie）
        self.admin_device_whitelist: bool = _bool("ADMIN_DEVICE_WHITELIST", True)
        self.device_cookie: str = os.getenv("DEVICE_COOKIE", "blog_admin_device")
        self.device_cookie_max_age: int = _int("DEVICE_COOKIE_MAX_AGE", 365 * 24 * 3600)
        self.device_enroll_ttl: int = _int("DEVICE_ENROLL_TTL", 1800)  # 设备码 30 分钟

        # ---- 站点行为 ----
        self.page_size: int = _int("PAGE_SIZE", 10)
        self.comment_require_approval: bool = _bool("COMMENT_REQUIRE_APPROVAL", True)
        self.comment_rate_seconds: int = _int("COMMENT_RATE_SECONDS", 30)
        self.comment_rate_per_hour: int = _int("COMMENT_RATE_PER_HOUR", 10)
        self.comment_attempts_per_hour: int = _int("COMMENT_ATTEMPTS_PER_HOUR", 40)
        self.upload_max_bytes: int = _int("UPLOAD_MAX_BYTES", 10 * 1024 * 1024)
        self.upload_image_max_width: int = _int("UPLOAD_IMAGE_MAX_WIDTH", 1920)
        self.upload_thumb_width: int = _int("UPLOAD_THUMB_WIDTH", 480)
        self.debug: bool = _bool("DEBUG", False)
        # 访问日志（IP / UA / 路径 / 状态码）输出到 stdout，journal 可查
        self.access_log: bool = _bool("ACCESS_LOG", True)

        # ---- 抗突发：连接池、线程池、公开页面缓存与并发上限 ----
        # 每个请求最多占用 1 个数据库连接；线程池略小于连接池上限，避免在池上排队
        self.db_pool_size: int = max(1, _int("DB_POOL_SIZE", 10))
        self.db_max_overflow: int = max(0, _int("DB_MAX_OVERFLOW", 20))
        self.db_pool_timeout: float = max(0.5, _float("DB_POOL_TIMEOUT", 5.0))
        self.threadpool_tokens: int = max(4, _int("THREADPOOL_TOKENS", 24))
        # 公开页面（首页/标签页等）进程内缓存秒数；0 关闭
        self.page_cache_seconds: int = max(0, _int("PAGE_CACHE_SECONDS", 20))
        self.page_cache_max_entries: int = max(1, _int("PAGE_CACHE_MAX_ENTRIES", 64))
        # 同时在途请求超过该值时立即 503（0 关闭）；缓存命中的请求不计数
        self.max_inflight_requests: int = max(0, _int("MAX_INFLIGHT_REQUESTS", 128))
        # 阅读量内存计数批量写回间隔（秒）；0 表示请求内同步写（旧行为）
        self.views_flush_seconds: int = max(0, _int("VIEWS_FLUSH_SECONDS", 5))
        # 主题色覆盖（后台可改）；空串表示用 DEFAULT_SEED（默认蓝 #2f6fed）
        self.accent_color: str = os.getenv("ACCENT_COLOR", "#2f6fed")

        # ---- 样式变量（后台「设置 → 样式」可改；tokens.css 由 app/tokens.py 生成） ----
        self.radius_xs: int = _int("RADIUS_XS", 4)
        self.radius_sm: int = _int("RADIUS_SM", 8)
        self.radius: int = _int("RADIUS", 14)
        self.radius_lg: int = _int("RADIUS_LG", 16)
        self.text_base: int = _int("TEXT_BASE", 16)
        self.line_height_base: float = _float("LINE_HEIGHT_BASE", 1.75)
        self.line_height_prose: float = _float("LINE_HEIGHT_PROSE", 1.9)
        self.content_width: int = _int("CONTENT_WIDTH", 800)
        self.wrap_width: int = _int("WRAP_WIDTH", 1180)
        self.wrap_post: int = _int("WRAP_POST", 1320)
        self.sidebar_width: int = _int("SIDEBAR_WIDTH", 250)
        self.links_width: int = _int("LINKS_WIDTH", 960)
        self.about_portrait_width: int = _int("ABOUT_PORTRAIT_WIDTH", 420)
        self.header_h: int = _int("HEADER_H", 64)
        self.opacity_disabled: float = _float("OPACITY_DISABLED", 0.55)
        self.opacity_weak: float = _float("OPACITY_WEAK", 0.4)
        self.opacity_pending: float = _float("OPACITY_PENDING", 0.72)
        self.opacity_pager_disabled: float = _float("OPACITY_PAGER_DISABLED", 0.45)
        self.opacity_canvas: float = _float("OPACITY_CANVAS", 0.85)
        self.focus_ring_width: int = _int("FOCUS_RING_WIDTH", 2)
        self.focus_ring_offset: int = _int("FOCUS_RING_OFFSET", 2)
        self.header_blur: int = _int("HEADER_BLUR", 12)

        # HTTPS 部署时置 1，本地开发置 0（否则浏览器不发送 cookie）
        self.cookie_secure: bool = _bool("COOKIE_SECURE", False)

        self.app_dir: Path = BASE_DIR / "app"
        self.templates_dir: Path = self.app_dir / "templates"
        self.static_dir: Path = self.app_dir / "static"


settings = Settings()
