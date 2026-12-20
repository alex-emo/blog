# blog

一个开箱即用的个人博客模板：FastAPI + SQLite + Jinja2 服务端渲染，单进程即可跑在 1G 内存的小服务器上。

- **前台**：两栏布局（个人名片 + 文章卡片）、标签、搜索（FTS5）、RSS、sitemap、深浅色三态主题、Markdown（表格 / 代码高亮 / 数学公式 / 删除线）、文章封面、评论（验证码 + 限流）
- **后台**：仪表盘、文章编辑器（实时预览、粘贴 / 拖拽上传图片、上传封面）、评论管理、站点设置、**后台设备白名单**（一次性设备码绑定）
- **外观**：后台填一个主体色（`#RRGGBB`）即可自动推导整套浅色 / 深色配色并校验 WCAG 对比度；圆角、字号、版面宽度、透明度等设计变量也可在后台“样式”分组调整
- **部署**：一条命令装好 systemd 服务、nginx + HTTPS（或 Cloudflare Tunnel）、每日备份；SQLite WAL + 单 worker，内置公开页面缓存与过载保护
- **模板**：`scripts/reset_site.py` 一键清空示例内容，改完设置就能用

## 本地跑起来

需要 Python 3.11+。

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp .env.example .env
# 编辑 .env：至少改 SECRET_KEY（openssl rand -hex 32）
venv/bin/python -m scripts.manage migrate
venv/bin/python -m scripts.manage create-admin admin   # 交互式设置密码
venv/bin/uvicorn app.main:app --port 8010
```

打开 <http://127.0.0.1:8010>，后台在 `/admin`。

> `ADMIN_USERNAME` / `ADMIN_PASSWORD` 只在数据库里没有管理员时用于自动创建，之后可以删掉。
> 后台设备白名单默认开启：首次部署需在服务器执行 `venv/bin/python -m scripts.manage device-add "我的电脑"`，再到 `/admin/device` 输入设备码绑定本机；本地调试可设 `ADMIN_DEVICE_WHITELIST=0` 关闭。

## 部署到服务器（Debian 12 / Ubuntu）

需要一台有 root 权限的机器和域名。把代码放到 `/srv/blog`（其它目录也行，传 `APP_DIR=`）：

```bash
git clone <本仓库地址> /srv/blog
cd /srv/blog
DOMAIN=blog.example.com ADMIN_USER=admin LETSENCRYPT_EMAIL=you@example.com \
  bash deploy/install-server.sh
```

脚本会：装依赖 → 加 swap → 建 `blog` 用户 → venv → 生成带随机 `SECRET_KEY` 的 `.env` → 迁移数据库 → 创建管理员 → systemd → nginx + 自签占位证书 → Let's Encrypt → 备份定时器。

**没有备案 / 80 端口被封？** 用 Cloudflare Tunnel（源站只出站，不需要开 80/443）：

```bash
DOMAIN=blog.example.com MODE=tunnel ADMIN_USER=admin bash deploy/install-server.sh
# 然后按脚本最后打印的步骤安装 cloudflared 并在 Cloudflare 控制台加公共主机名
```

详细步骤、更新、备份恢复、排障见 [deploy/DEPLOY.md](deploy/DEPLOY.md)。

## 后台设置

登录 `/admin/settings` 可改（保存到数据库 `site_settings` 表，**优先级高于 `.env`**，重启后仍然生效）：

- **基础信息**：站点名称、描述、作者、个性签名、站点地址、时区
- **联系方式**：头像、邮箱、X、Telegram、GitHub（留空不显示对应链接）
- **外观**：主体色（如 `#2f6fed` / `#68D391`，自动生成整套配色并做对比度校验，极端色自动回退黑白版）
- **样式**：圆角、正文字号、行高、内容 / 版面宽度、页眉高度、透明度、焦点环、页眉模糊等设计变量（`tokens.css` 由这些设置派生）
- **显示**：每页文章数
- **评论**：是否审核、评论间隔、每小时尝试次数
- **上传**：图片最大宽度

## 常用命令

```bash
venv/bin/python -m scripts.manage migrate            # 执行数据库迁移
venv/bin/python -m scripts.manage create-admin 名字  # 新建管理员
venv/bin/python -m scripts.manage reset-password 名字
venv/bin/python -m scripts.manage rerender          # 用当前渲染器重渲染全部文章
venv/bin/python -m scripts.manage build-palette      # 按主体色重新生成全站配色 CSS
venv/bin/python -m scripts.manage export-css app/static/css/pygments.css
venv/bin/python -m scripts.manage device-add "我的电脑"   # 生成后台绑定设备码
venv/bin/python -m scripts.manage device-list
venv/bin/python -m scripts.manage device-remove "我的电脑"
venv/bin/python -m scripts.backup --keep 14          # 备份数据库 + media
venv/bin/python -m scripts.reset_site                # 清空内容，变回空白模板
```

还有两个运维脚本：`deploy/restart-all.sh`（重启后一键拉起 nginx / blog / cloudflared / 备份定时器）、`deploy/deploy.sh <user@host>`（本地 rsync 到服务器并迁移 + 重启）。

## 目录结构

```
app/
  main.py             应用组装、路由顺序、异常处理、访问日志中间件
  config.py           Settings：全部从环境变量读，默认值适合本地开发
  database.py         SQLAlchemy engine（SQLite PRAGMA WAL）+ get_db
  models.py           Post / Tag / Comment / AdminUser / SiteSetting / AdminDevice
  schemas.py          Pydantic 入出参
  deps.py             客户端 IP、管理员会话、CSRF
  security.py         argon2 哈希、签名 cookie / 设备 cookie、CSRF token
  devices.py          后台设备白名单（设备码登记、可信设备校验）
  markdown_render.py  Markdown → HTML（fenced_code/codehilite/toc/表格/公式）
  captcha.py          自建图片验证码（Pillow）
  ratelimit.py        滑动窗口限流
  media.py            图片校验、EXIF 摆正、转 WebP
  fonts.py            按文章用字生成字体子集
  site_settings.py    后台可改的站点参数（DB 覆盖 .env）
  page_registry.py    页面 / 导航 / 缓存白名单 / sitemap 的唯一登记表
  pagecache.py        公开页面缓存、统计缓存、过载保护
  palette.py          主体色 → 浅/深配色推导与对比度校验
  tokens.py           设计变量 → tokens.css
  views.py            阅读量内存累计与批量写库
  accesslog.py        访问日志中间件（含 CF-Connecting-IP）
  services/           文章、评论、统计业务逻辑
  routers/            公开页 / 公开 API / 后台页 / 后台 API / RSS
  templates/          Jinja2 模板
  static/             CSS / JS / 图片 / KaTeX
  migrations/         轻量迁移（m0001_*.py …）
scripts/              manage / backup / smoke_test / reset_site
tests/                关键链路 pytest
deploy/               systemd、nginx、安装脚本、部署文档
```

**扩展页面**：新增独立页或调整导航、缓存路径、sitemap 时只需改 `app/page_registry.py`，路由、页头导航、sitemap、页面缓存白名单会一起生效。公开页面与文章的缓存失效统一走 `pagecache.invalidate_public_cache()`。友链数据在 `app/data/links.json`（默认空列表），头像图片放在 `media/links/`。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SITE_NAME` | 我的博客 | 站点名 |
| `SITE_DESCRIPTION` | 记录技术与生活。 | SEO 描述 |
| `SITE_URL` | http://localhost:8000 | 带协议，用于 RSS / sitemap / 分享链接 |
| `SITE_AUTHOR` | 站长 | 页脚版权、文章作者 |
| `SITE_SIGNATURE` | 空 | 名片签名 |
| `SITE_AVATAR` | /static/img/avatar.png | 头像路径 |
| `SITE_EMAIL` / `SITE_X` / `SITE_TELEGRAM` / `SITE_GITHUB` | 空 | 名片联系方式，留空不显示 |
| `SITE_LANGUAGE` | zh-CN | 站点语言（HTML lang / JSON-LD / RSS / security.txt） |
| `SITE_TIMEZONE` | Asia/Shanghai | 展示用时区 |
| `ABOUT_SIGNOFF` | 空 | 关于页落款，如 `She / Her` |
| `PRIDE_WINDOW_START` / `PRIDE_WINDOW_END` | 空 | 彩蛋时间窗（`MM-DD`，留空关闭） |
| `ARTICLE_LICENSE_NAME` / `ARTICLE_LICENSE_URL` | CC BY-NC-ND 4.0 / CC 链接 | 文章许可展示与链接 |
| `CODE_LICENSE_NAME` / `CODE_LICENSE_URL` | GPL-3.0 / GPL 链接 | 代码许可展示与链接 |
| `SECRET_KEY` | 无 | **必填**，cookie / 设备 cookie 签名密钥 |
| `DATABASE_URL` | sqlite:///./blog.db | SQLite 路径 |
| `MEDIA_DIR` | ./media | 图片目录 |
| `COOKIE_SECURE` | 1 | HTTPS 部署设 1，本地调试设 0 |
| `DEBUG` | 0 | 1 时开启 `/api/docs` |
| `ACCESS_LOG` | 1 | 访问日志（systemd 下用 journalctl 看） |
| `PAGE_SIZE` | 10 | 每页文章数 |
| `COMMENT_REQUIRE_APPROVAL` | 1 | 1 = 评论需审核 |
| `COMMENT_RATE_SECONDS` | 30 | 同一 IP 两条评论最小间隔 |
| `COMMENT_ATTEMPTS_PER_HOUR` | 40 | 同一 IP 每小时最多尝试 |
| `UPLOAD_IMAGE_MAX_WIDTH` | 1920 | 上传图片压缩到该宽度 |
| `ACCENT_COLOR` | #2f6fed | 主体色（后台“外观”可覆盖） |
| `ADMIN_DEVICE_WHITELIST` | 1 | 后台设备白名单开关 |
| `DEVICE_ENROLL_TTL` | 1800 | 一次性设备码有效期（秒） |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT` | 30 / 30 / 5 | 数据库连接池 |
| `THREADPOOL_TOKENS` | 24 | 同步任务线程池上限 |
| `PAGE_CACHE_SECONDS` | 20 | 公开页面进程内缓存秒数 |
| `MAX_INFLIGHT_REQUESTS` | 128 | 同时处理请求上限，超过立即 503 |
| `VIEWS_FLUSH_SECONDS` | 5 | 阅读量批量写库间隔（0=同步写） |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 空 | 首次启动自动建管理员 |

部分项在后台「设置」里改更方便，且优先级更高。

## 缓存与抗突发

- 公开页面（`/`、`/page/N`、`/tag/*`、`/tags`、`/links` 及 `page_registry.py` 登记的独立页）进程内缓存 `PAGE_CACHE_SECONDS` 秒，同 key 并发只渲染一次；文章详情页与后台 / 评论 / API 不缓存。
- 阅读数在内存累计，每 `VIEWS_FLUSH_SECONDS` 秒批量写库。
- 连接池等待超时或同时在途请求过多时快速返回 503 + `Retry-After`。
- 可在 Cloudflare 上用 Cache Rules 对公开 HTML 做边缘缓存（绕过 `/admin`、`/api`）。

## 测试

```bash
venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m pytest               # 关键链路、原子化与抗突发测试
venv/bin/python -m scripts.smoke_test   # 对运行中的实例做冒烟
```

## 许可

- **项目代码**（`app/`、`scripts/`、`deploy/` 等）：[GNU General Public License v3.0](LICENSE)。
- **博客文章与页面内容**（站内原创文字与插图）：[Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International](https://creativecommons.org/licenses/by-nc-nd/4.0/)，完整条款见 [`LICENSE-CC-BY-NC-ND-4.0`](LICENSE-CC-BY-NC-ND-4.0)。署名、非商业性使用、禁止演绎；转载须注明作者与来源。
- 站点页脚同时标注文章与代码许可，均可通过环境变量替换文案与链接。

## 排版特性

- **中文字体**：阅读页从 Noto Serif CJK 现场生成只含本文用字的 woff2 子集（约 150KB/字重），与系统字体无关；服务器需装 `fonts-noto-cjk`（`deploy/install-server.sh` 已包含），路径不同发行版自动适配。
- **中文排印**：`static/js/typeset.js` 在字体加载完成后按真实字宽重新断行，实现避头尾（标点不落行首/行尾）、中西文 1/4 字空隙、行尾标点压缩与强制两端对齐；没 JS 时退回浏览器默认折行。
- **数学公式**：KaTeX 仅在含公式的页面加载，支持行内 `\(...\)`、块级 `$$...$$`（块内空行会自动清理）以及标题中的行内公式。
- 正文宽度、字号、行高由后台“样式”设置控制；无 JS 时仍可正常阅读。
