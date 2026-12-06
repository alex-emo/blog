# 部署指南

适用于 Debian 12 / Ubuntu 22.04+，1 核 1G 就能跑。默认方案：nginx + HTTPS + systemd 单 worker + SQLite WAL。

## 0. 准备

- 一台有 root 的服务器（Alibaba Cloud / Tencent Cloud / Vultr / 搬瓦工 都行）
- 一个域名，A 记录指向服务器 IP（用 Cloudflare Tunnel 时不需要 A 记录）
- 安全组放行 22；用 nginx 方案还要放行 80/443

## 1. 最快路径

```bash
apt-get update && apt-get install -y git
git clone <本仓库地址> /srv/blog
cd /srv/blog
DOMAIN=blog.example.com ADMIN_USER=admin LETSENCRYPT_EMAIL=you@example.com \
  bash deploy/install-server.sh
```

脚本做的事（可重复执行，已完成的步骤会跳过）：

1. 安装 python3 / venv / sqlite3 / nginx / certbot / ufw 等
2. 内存 < 2G 时创建 2G swap
3. 创建系统用户 `blog`，目录 `/srv/blog`
4. 建 venv 并安装 `requirements.txt`
5. 生成 `.env`（随机 `SECRET_KEY`、`SITE_URL=https://$DOMAIN`、`COOKIE_SECURE=1`）
6. `scripts.manage migrate` 初始化数据库
7. 创建管理员（用户名 `ADMIN_USER`，密码交互输入）
8. 安装 `blog.service`（uvicorn 127.0.0.1:8010，单 worker）
9. 安装 nginx 配置 + 自签证书占位 + certbot 申请证书，装备份定时器

完成后打开 `https://blog.example.com/admin` 登录。

### 没有域名 / 没备案 / 80 端口被拦？

大陆地区未备案域名的 80 端口常被运营商或云厂商拦截，HTTPS 证书签不下来。用 Cloudflare Tunnel：

```bash
DOMAIN=blog.example.com MODE=tunnel ADMIN_USER=admin bash deploy/install-server.sh
```

脚本只装应用（不装 nginx、不开 80/443）。然后：

1. 安装 cloudflared：<https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/>
2. 在 Cloudflare 控制台建隧道，复制 token：`cloudflared service install <token>`
3. 隧道 → 添加公共主机名：`blog.example.com` → `http://127.0.0.1:8010`
4. 确认 `.env` 的 `SITE_URL=https://blog.example.com`，`systemctl restart blog`

源站只主动出站，不需要公网 80/443，也不需要源站证书。

## 2. 手动部署（不想用脚本）

```bash
# 依赖
apt install -y python3 python3-venv nginx sqlite3
useradd --system --home /srv/blog --shell /usr/sbin/nologin blog
mkdir -p /srv/blog && chown -R blog:blog /srv/blog

# 代码
cd /srv/blog && git clone <本仓库地址> .
sudo -u blog python3 -m venv venv
sudo -u blog venv/bin/pip install -r requirements.txt

# 配置
cp .env.example .env && vim .env       # SECRET_KEY、SITE_URL、COOKIE_SECURE=1
chown blog:blog .env && chmod 600 .env

# 数据库 + 管理员
sudo -u blog venv/bin/python -m scripts.manage migrate
sudo -u blog venv/bin/python -m scripts.manage create-admin admin

# systemd：把模板里的 __APP_DIR__ / __APP_USER__ 换掉
sed -e 's|__APP_DIR__|/srv/blog|g' -e 's|__APP_USER__|blog|g' \
  deploy/blog.service.template > /etc/systemd/system/blog.service
systemctl daemon-reload && systemctl enable --now blog

# nginx
sed -e 's|__DOMAIN__|blog.example.com|g' -e 's|__APP_DIR__|/srv/blog|g' \
  deploy/nginx-blog.conf.template > /etc/nginx/sites-available/blog
ln -sf /etc/nginx/sites-available/blog /etc/nginx/sites-enabled/blog
rm -f /etc/nginx/sites-enabled/default
# 先放个自签证书让 nginx -t 过，再 certbot
mkdir -p /etc/letsencrypt/live/blog.example.com
openssl req -x509 -nodes -newkey rsa:2048 -days 1 -subj "/CN=blog.example.com" \
  -keyout /etc/letsencrypt/live/blog.example.com/privkey.pem \
  -out /etc/letsencrypt/live/blog.example.com/fullchain.pem
nginx -t && systemctl reload nginx
certbot certonly --webroot -w /var/www/html -d blog.example.com -m you@example.com \
  --agree-tos --no-eff-email --non-interactive
systemctl reload nginx

# 让 nginx 能读 media（systemd UMask=0027 生成 640）
usermod -aG blog www-data && systemctl restart nginx
```

## 3. 更新代码

```bash
cd /srv/blog
git pull
sudo -u blog venv/bin/pip install -r requirements.txt
sudo -u blog venv/bin/python -m scripts.manage migrate
systemctl restart blog
```

或者本地：`./deploy/deploy.sh root@你的服务器`（rsync + 迁移 + 重启）。

改了 Markdown 渲染器（例如新增扩展）后，历史文章要重渲染：

```bash
sudo -u blog venv/bin/python -m scripts.manage rerender
```

## 4. 备份与恢复

`blog-backup.timer` 每天 03:30 执行 `scripts.backup --keep 14`，输出到 `/srv/blog/backups/`：
`blog-YYYYmmdd-HHMMSS.db`（SQLite 在线备份 API，WAL 下也一致）+ `media-YYYYmmdd-HHMMSS.tar.gz`。

手动备份 / 恢复：

```bash
cd /srv/blog
sudo -u blog venv/bin/python -m scripts.backup --keep 14
# 恢复数据库（先停服务）
systemctl stop blog
cp backups/blog-20260101-033000.db blog.db
chown blog:blog blog.db
systemctl start blog
```

## 5. 重置成空白模板

```bash
sudo -u blog venv/bin/python -m scripts.reset_site              # 清文章/标签/评论/设置
sudo -u blog venv/bin/python -m scripts.reset_site --purge-media --yes
```

会保留管理员账号；加 `--purge-admin` 连管理员一起删。

## 6. 排障

| 现象 | 排查 |
| --- | --- |
| 502 / 522（nginx 模式） | `systemctl status blog`、`journalctl -u blog -n 100`；确认 uvicorn 在 8010 |
| 525（Cloudflare 回源失败） | 源站证书不是 Cloudflare 认可的；Tunnel 模式下不会出现 |
| 后台登录后立刻掉线 | `COOKIE_SECURE=1` 但站点是 http；改成 0 或用 https |
| 图片 403 | `usermod -aG blog www-data && systemctl restart nginx` |
| 评论提示验证码错误 | 检查系统时间；验证码 5 分钟过期 |
| 搜索/分页 404 | 正常：页码超过总页数返回 404 |
| 改了标题但旧链接打不开 | slug 不会自动变；在编辑器里手动改「URL 别名」 |

查看访问日志：`journalctl -u blog -f`（日志形如 `ip=… method=GET path=/… status=200 ms=… ua="…" cf_country=CN`）。

## 7. 安全清单

- `SECRET_KEY` 必须随机（脚本已处理），泄露等于后台可被伪造会话
- `.env` 权限 600，不要提交进 git
- `DEBUG=0`，关闭 `/api/docs`
- 后台路径可被扫描，但只有密码登录；建议强密码
- 只放行必要端口：nginx 方案 22/80/443，Tunnel 方案只放行 22
- 定期 `apt upgrade`，`unattended-upgrades` 可选
