#!/usr/bin/env bash
# 一键部署到 Debian 12 / Ubuntu（root 执行）
#
#   git clone <本仓库> /srv/blog
#   DOMAIN=blog.example.com ADMIN_USER=admin bash /srv/blog/deploy/install-server.sh
#
# 必填：
#   DOMAIN                     站点域名，例如 blog.example.com
#
# 可选：
#   APP_DIR=/srv/blog          代码目录
#   APP_USER=blog              运行用户
#   ADMIN_USER=admin           后台管理员用户名
#   SITE_NAME / SITE_DESCRIPTION / SITE_AUTHOR / SITE_SIGNATURE
#   LETSENCRYPT_EMAIL=         证书通知邮箱（nginx 模式且启用 HTTPS 时必填）
#   ENABLE_HTTPS=1             1=申请 Let's Encrypt 证书；0=只用 HTTP
#   MODE=nginx                 nginx=本机反代并开 80/443；tunnel=Cloudflare Tunnel（不装 nginx 配置）
set -euo pipefail

DOMAIN="${DOMAIN:-}"
APP_DIR="${APP_DIR:-/srv/blog}"
APP_USER="${APP_USER:-blog}"
ADMIN_USER="${ADMIN_USER:-admin}"
SITE_NAME="${SITE_NAME:-我的博客}"
SITE_DESCRIPTION="${SITE_DESCRIPTION:-记录技术与生活。}"
SITE_AUTHOR="${SITE_AUTHOR:-站长}"
SITE_SIGNATURE="${SITE_SIGNATURE:-}"
LETSENCRYPT_EMAIL="${LETSENCRYPT_EMAIL:-}"
ENABLE_HTTPS="${ENABLE_HTTPS:-1}"
MODE="${MODE:-nginx}"

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m提示: %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m错误: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行"
[ -n "$DOMAIN" ] || die "必须设置 DOMAIN，例如：DOMAIN=blog.example.com bash deploy/install-server.sh"
case "$MODE" in
  nginx|tunnel) ;;
  *) die "MODE 只能是 nginx 或 tunnel" ;;
esac

# 部分精简镜像 root 的 PATH 不含 /usr/sbin、/sbin（useradd/swapon 找不到）
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

[ -f "$APP_DIR/app/main.py" ] || die "代码不在 $APP_DIR，请先 git clone 到该目录"
command -v apt-get >/dev/null || die "只支持 Debian/Ubuntu"

say "1/9 安装系统依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip sqlite3 rsync ufw curl sudo util-linux passwd fonts-noto-cjk
if [ "$MODE" = "nginx" ]; then
  apt-get install -y -qq nginx certbot openssl
fi

say "2/9 内存不足 2G 时加 swap"
if ! swapon --show | grep -q .; then
  if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    echo "已创建 2G swap"
  fi
else
  echo "已有 swap，跳过"
fi

say "3/9 建运行用户与目录"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR/media" "$APP_DIR/backups"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

say "4/9 创建 venv 并安装依赖"
if [ ! -x "$APP_DIR/venv/bin/python" ]; then
  sudo -u "$APP_USER" python3 -m venv "$APP_DIR/venv"
fi
sudo -u "$APP_USER" "$APP_DIR/venv/bin/pip" install -q --upgrade pip
sudo -u "$APP_USER" "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

say "5/9 生成 .env"
if [ -f "$APP_DIR/.env" ]; then
  echo ".env 已存在，跳过（如需重建请先备份后删除）"
else
  SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
  COOKIE_SECURE=1
  if [ "$MODE" = "nginx" ] && [ "$ENABLE_HTTPS" = "0" ]; then COOKIE_SECURE=0; fi
  cat > "$APP_DIR/.env" <<EOF
SITE_NAME=$SITE_NAME
SITE_DESCRIPTION=$SITE_DESCRIPTION
SITE_URL=https://$DOMAIN
SITE_AUTHOR=$SITE_AUTHOR
SITE_SIGNATURE=$SITE_SIGNATURE
SITE_AVATAR=/static/img/avatar.png
SITE_EMAIL=
SITE_X=
SITE_TELEGRAM=
SITE_GITHUB=
SITE_TIMEZONE=Asia/Shanghai
SITE_LANGUAGE=zh-CN
SECRET_KEY=$SECRET_KEY
COOKIE_SECURE=$COOKIE_SECURE
DEBUG=0
ACCESS_LOG=1
PAGE_SIZE=10
COMMENT_REQUIRE_APPROVAL=0
COMMENT_RATE_SECONDS=30
COMMENT_ATTEMPTS_PER_HOUR=40
EOF
  chown "$APP_USER:$APP_USER" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo "已写入 $APP_DIR/.env（SECRET_KEY 随机生成，取件可改）"
fi

say "6/9 初始化数据库"
sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && venv/bin/python -m scripts.manage migrate"

say "7/9 创建管理员（已存在则跳过）"
HAS_ADMIN="$(sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && venv/bin/python - <<'PY'
from sqlalchemy import select
from app.database import SessionLocal
from app.models import AdminUser
with SessionLocal() as db:
    print(1 if db.execute(select(AdminUser.id).limit(1)).first() else 0)
PY
")"
if [ "$HAS_ADMIN" = "1" ]; then
  echo "已有管理员，跳过。改密码：cd $APP_DIR && sudo -u $APP_USER venv/bin/python -m scripts.manage reset-password <用户名>"
else
  echo "为管理员 $ADMIN_USER 设置密码（至少 8 位）"
  sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && venv/bin/python -m scripts.manage create-admin '$ADMIN_USER'"
fi

say "8/9 systemd 服务"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_USER__|$APP_USER|g" \
  "$APP_DIR/deploy/blog.service.template" > /etc/systemd/system/blog.service
chmod 644 /etc/systemd/system/blog.service
systemctl daemon-reload
systemctl enable --now blog
systemctl is-active blog >/dev/null || die "blog 服务没起来，看 journalctl -u blog -n 100"
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8010/api/health >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS http://127.0.0.1:8010/api/health >/dev/null || die "健康检查失败，看 journalctl -u blog -n 100"
echo "uvicorn 已在 127.0.0.1:8010 运行"

git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true

say "9/9 备份定时器"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_USER__|$APP_USER|g" \
  "$APP_DIR/deploy/blog-backup.service.template" > /etc/systemd/system/blog-backup.service
chmod 644 /etc/systemd/system/blog-backup.service
install -m 644 "$APP_DIR/deploy/blog-backup.timer" /etc/systemd/system/blog-backup.timer
systemctl daemon-reload
systemctl enable --now blog-backup.timer

if [ "$MODE" = "nginx" ]; then
  say "nginx + HTTPS"
  mkdir -p /var/www/html /etc/letsencrypt/live/"$DOMAIN"
  sed -e "s|__DOMAIN__|$DOMAIN|g" -e "s|__APP_DIR__|$APP_DIR|g" \
    "$APP_DIR/deploy/nginx-blog.conf.template" > /etc/nginx/sites-available/blog
  ln -sf /etc/nginx/sites-available/blog /etc/nginx/sites-enabled/blog
  rm -f /etc/nginx/sites-enabled/default

  if [ ! -f /etc/letsencrypt/live/"$DOMAIN"/fullchain.pem ]; then
    openssl req -x509 -nodes -newkey rsa:2048 -days 1 -subj "/CN=$DOMAIN" \
      -keyout /etc/letsencrypt/live/"$DOMAIN"/privkey.pem \
      -out /etc/letsencrypt/live/"$DOMAIN"/fullchain.pem 2>/dev/null
  fi
  nginx -t
  systemctl reload nginx
  usermod -aG "$APP_USER" www-data   # nginx 读 media（UMask=0027 生成 640 文件）
  ufw allow OpenSSH >/dev/null 2>&1 || true
  ufw allow 'Nginx Full' >/dev/null 2>&1 || true
  ufw --force enable >/dev/null 2>&1 || true

  if [ "$ENABLE_HTTPS" = "1" ] && [ -n "$LETSENCRYPT_EMAIL" ] && getent hosts "$DOMAIN" >/dev/null; then
    echo "申请 Let's Encrypt 证书：$DOMAIN"
    certbot certonly --webroot -w /var/www/html -d "$DOMAIN" \
      -m "$LETSENCRYPT_EMAIL" --agree-tos --no-eff-email --non-interactive || \
      warn "certbot 失败（DNS 未生效或 80 端口不通最常见），HTTP 仍可访问"
    nginx -t && systemctl reload nginx
    mkdir -p /etc/letsencrypt/renewal-hooks/deploy
    printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
    chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
  else
    warn "跳过证书签发（ENABLE_HTTPS=0、没给 LETSENCRYPT_EMAIL，或 $DOMAIN 未解析到本机）"
    echo "之后可重跑：DOMAIN=$DOMAIN LETSENCRYPT_EMAIL=you@example.com bash $APP_DIR/deploy/install-server.sh"
  fi
else
  say "Cloudflare Tunnel 模式"
  echo "应用只监听 127.0.0.1:8010，未配置 nginx、未开 80/443。"
  echo "下一步："
  echo "  1) 安装 cloudflared：https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
  echo "  2) cloudflared service install <你的隧道 token>"
  echo "  3) Cloudflare 控制台给隧道加「公共主机名」：$DOMAIN → http://127.0.0.1:8010"
  echo "  4) 把 .env 的 SITE_URL 改成 https://$DOMAIN 并 systemctl restart blog"
  ufw allow OpenSSH >/dev/null 2>&1 || true
  ufw --force enable >/dev/null 2>&1 || true
fi

say "部署完成"
cat <<EOF

  站点：     https://$DOMAIN（或 http://$DOMAIN）
  本地检查： curl -I http://127.0.0.1:8010/api/health
  后台：     https://$DOMAIN/admin
  日志：     journalctl -u blog -f
  更新：     cd $APP_DIR && git pull && sudo -u $APP_USER venv/bin/pip install -r requirements.txt \\
              && sudo -u $APP_USER venv/bin/python -m scripts.manage migrate && systemctl restart blog
  备份：     $APP_DIR/backups/（每天 03:30，保留 14 天）

  首次登录后台后，可在「设置」里改站名、签名、头像、联系方式、主题色、分页大小等。

EOF
