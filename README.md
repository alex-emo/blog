# blog

一个开箱即用的个人博客模板：FastAPI + SQLite + Jinja2 服务端渲染，单进程即可跑在 1G 内存的小服务器上。

- **前台**：两栏布局（个人名片 + 文章卡片）、标签、搜索、RSS、sitemap、深浅色三态主题、Markdown（表格 / 代码高亮 / 数学公式 / 删除线）、文章封面、评论（验证码 + 限流）
- **后台**：仪表盘、文章编辑器（实时预览、粘贴 / 拖拽上传图片、上传封面）、评论管理、**站点设置**（站名 / 描述 / 签名 / 头像 / 联系方式 / 主题色 / 分页 / 评论策略）
- **部署**：一条命令装好 systemd 服务、nginx + HTTPS（或 Cloudflare Tunnel）、每日备份；SQLite WAL + 单 worker，内存占用低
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

登录 `/admin/settings` 可改：站点名称、描述、作者、个性签名、站点地址、时区、头像、邮箱、X、Telegram、主题色（如 `#2f6fed`）、每页文章数、评论是否审核、评论频率限制、上传图片最大宽度。

设置保存到数据库 `site_settings` 表，**优先级高于 `.env`**，重启后仍然生效。

## 常用命令

```bash
venv/bin/python -m scripts.manage migrate            # 执行数据库迁移
venv/bin/python -m scripts.manage create-admin 名字  # 新建管理员
venv/bin/python -m scripts.manage reset-password 名字
venv/bin/python -m scripts.manage rerender          # 用当前渲染器重渲染全部文章
venv/bin/python -m scripts.manage export-css app/static/css/pygments.css
venv/bin/python -m scripts.backup --keep 14         # 备份数据库 + media
venv/bin/python -m scripts.reset_site               # 清空内容，变回空白模板
```

还有两个运维脚本：`deploy/restart-all.sh`（重启后一键拉起 nginx / blog / cloudflared / 备份定时器）、`deploy/deploy.sh <user@host>`（本地 rsync 到服务器并迁移 + 重启）。

## 目录结构

```
app/
  main.py            应用组装、路由顺序、异常处理、访问日志中间件
  config.py          Settings：全部从环境变量读，默认值适合本地开发
  database.py        SQLAlchemy engine（SQLite PRAGMA WAL）+ get_db
  models.py          Post / Tag / Comment / AdminUser / SiteSetting
  schemas.py         Pydantic 入出参
  deps.py            客户端 IP、管理员会话、CSRF
  security.py        argon2 哈希、签名 cookie、CSRF token
  markdown_render.py Markdown → HTML（fenced_code/codehilite/toc/表格/公式）
  captcha.py         自建图片验证码（Pillow）
  ratelimit.py       滑动窗口限流
  media.py           图片校验、EXIF 摆正、转 WebP、缩略图
  site_settings.py   后台可改的站点参数（DB 覆盖 .env）
  accesslog.py       访问日志中间件（含 CF-Connecting-IP）
  services/          文章、评论业务逻辑
  routers/           公开页 / 公开 API / 后台页 / 后台 API / RSS
  templates/         Jinja2 模板
  static/            CSS / JS / 图片 / MathJax
  migrations/        轻量迁移（m0001_*.py …）
scripts/             manage / backup / smoke_test / reset_site
tests/               关键链路 pytest
deploy/              systemd、nginx、安装脚本、部署文档
```

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SITE_NAME` | 我的博客 | 站点名 |
| `SITE_DESCRIPTION` | 记录技术与生活。 | SEO 描述 |
| `SITE_URL` | http://localhost:8000 | 带协议，用于 RSS / sitemap / 分享链接 |
| `SITE_AUTHOR` | 站长 | 页脚版权、文章作者 |
| `SITE_SIGNATURE` | 记录技术与生活。 | 名片签名 |
| `SITE_AVATAR` | /static/img/avatar.png | 头像路径 |
| `SITE_EMAIL` / `SITE_X` / `SITE_TELEGRAM` | 空 | 名片联系方式，留空不显示 |
| `SITE_TIMEZONE` | Asia/Shanghai | 展示用时区 |
| `SECRET_KEY` | 无 | **必填**，cookie 签名密钥 |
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
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 空 | 首次启动自动建管理员 |
| `ACCENT_COLOR` | 空 | 主题色覆盖，如 `#2f6fed` |

部分项在后台「设置」里改更方便，且优先级更高。

## 测试

```bash
venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m pytest               # 关键链路十几项，几秒钟
venv/bin/python -m scripts.smoke_test   # 对运行中的实例做冒烟
```

## License

GPL-3.0，见 [LICENSE](LICENSE)。

## 排版特性

- **中文字体**：阅读页从 Noto Serif CJK 现场生成只含本文用字的 woff2 子集（约 150KB/字重），与系统字体无关；服务器需装 `fonts-noto-cjk`（`deploy/install-server.sh` 已包含），路径不同发行版自动适配。
- **中文排印**：`static/js/typeset.js` 在字体加载完成后按真实字宽重新断行，实现避头尾（标点不落行首/行尾）、中西文 1/4 字空隙、行尾标点压缩与强制两端对齐；截图里的效果都来自这里，没 JS 时退回浏览器默认折行。
- 正文宽度 800px、字号 17px、行高 1.75；无 JS 时仍可正常阅读。
