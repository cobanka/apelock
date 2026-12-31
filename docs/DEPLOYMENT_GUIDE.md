# ApeLock 打包工厂部署与运营完整指南

> 本文档覆盖打包分发中心从零到生产的**全部步骤**：资源清单 → 部署 →
> 运营 → 客户管理 → MCP/SKILL 发布。技术 API 详见 `PACKAGING_CENTER.md`。

---

## 一、资源清单

### 1.1 硬件

| 项目 | 最低 | 推荐 | 说明 |
|---|---|---|---|
| CPU | 2 核 | 4 核+ | 构建并发 × 2 |
| 内存 | 4 GB | 8 GB+ | Docker 构建需额外 2 GB/并发 |
| 磁盘 | 20 GB | 100 GB SSD | 构建产物 + 审计 + 备份 |
| 网络 | 100 Mbps | 稳定公网 | HTTPS 反代 + 支付回调 |

### 1.2 软件

| 软件 | 版本 | 用途 |
|---|---|---|
| Python | 3.9+（推荐 3.11） | 中心服务 |
| Docker | 20+ | 构建沙箱（--build-sandbox docker） |
| cryptography | 最新 | Ed25519 签发 / RSA2 支付验签 |
| Rust 1.75+ | 仅开发时 | ApeBox 编译（生产用 CI 预编译件） |
| Nginx/Caddy | 最新 | HTTPS 反代 |

### 1.3 凭据与密钥

| 项目 | 获取方式 | 用途 |
|---|---|---|
| keys/private.pem | apelock genkeys -d keys | 许可证签发根（**绝不分发**） |
| keys/public.pem | 同上自动生成 | 验签（随产物分发） |
| ci_key.bin | 随机 32B | CI 计数 MAC 密钥 |
| APELOCK_WEBHOOK_SECRET | 随机 32B | 支付回调 HMAC 验签 |
| API Token | 随机字符串 | REST 调用令牌 |
| Admin Password | 强口令 | 初始管理员 |
| SMTP 账号 | 邮箱服务商 | 通知/续费提醒 |

---

## 二、部署步骤

### 步骤 1：准备环境

```bash
sudo useradd -m -s /bin/bash apelock
sudo -u apelock mkdir -p /opt/apelock/{keys,data,venv}
sudo -u apelock python3 -m venv /opt/apelock/venv
sudo -u apelock /opt/apelock/venv/bin/pip install /path/to/apelock cryptography
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker apelock
```

### 步骤 2：生成密钥

```bash
sudo -u apelock apelock genkeys -d /opt/apelock/keys
chmod 0600 /opt/apelock/keys/private.pem
chown apelock:apelock /opt/apelock/keys/*
head -c 32 /dev/urandom > /opt/apelock/keys/ci_key.bin
```

### 步骤 3：启动服务

**不要**把 token/口令写在命令行（`ps`、`/proc/<pid>/cmdline`、
`docker inspect` 都能看到）。二选一：

```bash
# 方式 A：环境变量
export APELOCK_API_TOKEN=$(head -c 32 /dev/urandom | xxd -p)
export APELOCK_ADMIN_PASS=$(head -c 24 /dev/urandom | xxd -p)
export APELOCK_WEBHOOK_SECRET=$(head -c 32 /dev/urandom | xxd -p)
python -m apelock.cli center \
    --host 0.0.0.0 --port 8911 \
    --keys-dir /opt/apelock/keys \
    --data-dir /opt/apelock/data \
    --build-sandbox docker \
    --build-workers 4 \
    --multi-tenant
```

```bash
# 方式 B：systemd（凭据放 EnvironmentFile）
sudo mkdir -p /etc/apelock
sudo cp deploy/center.env.example /etc/apelock/center.env
sudo chmod 0600 /etc/apelock/center.env
sudo vi /etc/apelock/center.env          # 替换三个 replace-* 值
sudo cp deploy/apelock-center.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now apelock-center
```

`EnvironmentFile` 缺失或未替换占位值时，服务应视为**未完成配置**，
不要上线。

> ⚠️ **PrivateTmp 与 Docker 沙箱（v1.11.51）**：构建临时目录会作为
> `docker run -v` 的 source，由 docker daemon 在宿主命名空间解析。
> 若目录落在 `PrivateTmp=true` 的 unit 私有 `/tmp` 里，daemon 看不到，
> 沙箱构建全部失败。仓库自带 unit 用 `StateDirectory=apelock` +
> `Environment=APELOCK_BUILD_TMP=/var/lib/apelock/tmp` 解决（宿主
> 可见），`PrivateTmp=true` 得以保留；自建 unit 请照抄该组合。
>
> ⚠️ **docker.sock 等价宿主 root**：center 被攻破即可借 socket 起特权
> 容器。生产建议 rootless Docker、socket proxy（只放行 run/rm/inspect）
> 或独立 builder 主机。

Docker Compose：

```bash
cat > .env <<'EOF'
API_TOKEN=replace-with-strong-random-token
ADMIN_PASS=replace-with-strong-random-admin-password
WEBHOOK_SECRET=replace-with-strong-random-webhook-secret
DOCKER_GID=999          # stat -c '%g' /var/run/docker.sock
APELOCK_DATA_DIR=/opt/apelock/data
APELOCK_KEYS_DIR=/opt/apelock/keys
TRUSTED_PROXIES=172.17.0.0/16   # 宿主反代访问容器时的 Docker 网桥
AUDIT_HMAC_KEY=replace-with-long-random-audit-key
EOF
sudo mkdir -p /opt/apelock/{data,keys}
sudo chown -R 10001:10001 /opt/apelock/{data,keys}
docker compose up --build -d
```

> **Docker 沙箱路径要求**：center 通过宿主 `docker.sock` 启动 builder
> 容器，bind mount 的 source 由**宿主机**解析。因此数据/密钥目录必须是
> 宿主机上的**同一绝对路径**（如上 `/opt/apelock/data`、`/opt/apelock/keys`），
> 不能使用 named volume；否则 builder 看到的目录为空，构建会失败。
> ⚠️ 该要求意味着**宿主必须是 Linux**（或 Windows/macOS 上在 WSL2 内
> 运行 daemon，并把数据目录放在 WSL 的 POSIX 路径如 `/opt/apelock/data`）。
> Windows 盘符路径（`C:\...`）即使能通过 compose 解析，也不能作为
> Linux 容器的挂载 target——不要用。
>
> `Dockerfile.center` 默认以 uid 10001 的非 root 用户运行，并加入宿主
> docker 组（`--build-arg DOCKER_GID=...`）。root + docker.sock 等价于
> 宿主 root，不要改回 root 运行。若需要更强隔离，使用 rootless Docker、
> socket proxy（仅开放 build/exec 所需 API）或独立 builder 主机；
> **不要把 `/var/run/docker.sock` 挂进直接面向公网的容器**。纯代码无法
> 把该 socket 降权到非宿主 root 等价，必须靠部署边界。

### 环境变量参考（v1.11.51）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `APELOCK_API_TOKEN` / `APELOCK_ADMIN_PASS` | 空 | REST 凭据（CLI 自动从环境读取；不要放命令行） |
| `APELOCK_AUDIT_HMAC_KEY` | 空 | 审计链 HMAC 密钥，建议与数据盘分离 |
| `APELOCK_REPORT_EMAIL_ALLOWLIST` | 空 | `/api/reports/email` 收件人白名单（逗号分隔）；不配置该端点直接 403 |
| `APELOCK_BUILD_TMP` | `/tmp` | 构建临时目录（inputs/deps/license），必须让 docker daemon 在宿主命名空间可见；systemd unit 已用 `StateDirectory=apelock` 固定到 `/var/lib/apelock/tmp` |
| `APELOCK_DEPS_NETWORK` | `bridge` | deps 容器网络；建议自建 egress 网络并只放行 PyPI |
| `APELOCK_PIP_INDEX_URL` | PyPI | deps 容器 pip 源（强制 https；随 deps_job.json 传入，不进环境/inspect） |
| `APELOCK_ARTIFACT_MAX_FILE` / `APELOCK_ARTIFACT_MAX_TOTAL` | 2GiB / 8GiB | 产物单文件/总量上限（容器 `--ulimit fsize` + 构建期间轮询 + 事后校验三道） |
| `APELOCK_CONTAINER_OUTPUT_CAP` | 8MiB | 容器 stdout/stderr 每流上限，超过即终止容器 |
| `APELOCK_WATCH_INTERVAL` | 5 秒 | 构建期间产物目录大小轮询间隔 |
| `APELOCK_STATUS_JSON_MAX_BYTES` / `APELOCK_MAX_ARTIFACT_ENTRIES` | 4MiB / 10000 | 启动恢复/懒加载时对单个构建目录元数据的边界 |
| `APELOCK_WALK_NODE_LIMIT` | 条目上限×2+1000 | 单构建目录 os.walk 的节点（目录+文件）预算，洪泛时读侧快速放弃 |
| `APELOCK_MAX_BUILDS` / `APELOCK_MAX_PENDING_BUILDS` / `APELOCK_MAX_PENDING_BUILDS_GLOBAL` | 500 / 16 / 64 | 内存台账上限 / 每租户在途构建 / 全局在途构建 |
| `APELOCK_UPLOAD_MIN_FREE_BYTES` / `APELOCK_UPLOAD_TENANT_TOTAL_MAX` | 2GiB / 5GiB | 上传磁盘余量 / 每租户在盘上传总量 |
| `APELOCK_TIME_SOURCE` | `system` | 设 `ntp`/`http` 启用外部时间源（License 校验防回拨）；取不到即 fail-closed（全部判过期），状态见 `/api/health` 的 `time_source_*` 字段。**防回拨属软约束**：状态文件在用户可写文件系统里，删除/改写即可重置；要根治需服务端在线校验 |
| `APELOCK_CLOCK_STATE` | `~/.apelock/clock.state` | 防回拨状态文件用户副本路径（系统副本固定在 /var/lib/apelock 或 %ProgramData%） |
| `APELOCK_TIME_URL_ALLOWLIST` | 空 | http 时间源主机名白名单（内网时间服务；默认拒绝内网/本机地址） |
| `APELOCK_PAYMENT_ALLOW_UNVERIFIED_AMOUNT` | 关 | 设 `1` 才允许"回调取不到可验证金额"时入账（微信未配 APIv3 key）；默认 fail-closed 拒绝 |

**CI 的盐**：`.github/workflows/docker-build.yml` 的 "Reproducible build"
需要 repo secret `APELOCK_SALT`（高熵随机串），通过 BuildKit secret 注入；
未配置时该 job 按设计失败（不使用公开盐）。本地构建同 理：
`APELOCK_SALT=<随机串> docker build --secret id=apelock_salt,env=APELOCK_SALT -t apelock-build .`

**Windows 平台差异**：代码里的 POSIX 权限位（0600/0700）在 Windows/NTFS
上不生效——文件访问由 ACL 继承决定。Windows 部署必须把数据目录放在仅
服务账号可访问的 NTFS 路径（或用 share/组策略限制），不要依赖 0600
语义。另：Windows 创建符号链接需要特权，`O_NOFOLLOW` 防护在 Windows 上
退化为 islink 预检（TOCTOU 窗口更大），不作为安全兜底；生产建议 Linux。

### 步骤 4：HTTPS 反代

```nginx
server {
    listen 443 ssl;
    server_name center.example.com;
    location / {
        proxy_pass http://127.0.0.1:8911;
        client_max_body_size 256m;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

启动 center 时把反代地址加入可信列表（Nginx 与 center 同机时通常是
`127.0.0.1/32`）：`--trusted-proxy 127.0.0.1/32`，或环境变量
`APELOCK_TRUSTED_PROXIES=127.0.0.1/32`。只有直连对端命中白名单才会
解析 `X-Forwarded-For`，**不要配置 `0.0.0.0/0`**，否则客户端可伪造该头
绕过按 IP 限流并污染审计记录。Compose 部署时反代来自 Docker 网桥，
应填网桥 CIDR（如 `172.17.0.0/16`）而不是回环地址。

反代必须转发 `X-Forwarded-Proto`（或直接终止 TLS 后只允许 HTTPS 访问）。
只有可信反代声明 `https` 时，登录 cookie 才会带 `Secure`；建议同时在
Nginx 加 HSTS，并把 80 端口 301 到 443。安全组/防火墙只放行反代端口，
不要直接暴露 center 的明文 HTTP 端口。

### 步骤 5：初始化配置

```bash
TOKEN="X-ApeLock-Token: YOUR_API_TOKEN"
H="https://center.example.com"

# SMTP 通知
curl -X POST $H/api/notify/config -H "$TOKEN" -H "Content-Type: application/json" \
    -d '{"enabled":true,"smtp_host":"smtp.qq.com","smtp_port":465,...}'

# SMTP 测试
curl -X POST $H/api/notify/test -H "$TOKEN" -d '{"to":"admin@example.com"}'

# 品牌
curl -X POST $H/api/branding -H "$TOKEN" \
    -d '{"site_name":"MyBrand","logo_emoji":"🔒","primary_color":"#2563eb"}'

# 支付渠道
curl -X POST $H/api/payment/config -H "$TOKEN" \
    -d '{"generic":{"secret":"..."},"stripe":{"secret":"whsec_..."}}'
```

### 步骤 6：验证

```bash
curl $H/api/health
curl $H/api/stats -H "$TOKEN"
```

---

## 三、日常运营

### 每日
```bash
curl $H/api/reports/expiring?days=7 -H "$TOKEN"     # 到期提醒
curl $H/api/stats -H "$TOKEN"                        # 构建状态
```

### 每周
```bash
ls /opt/apelock/data/packaging/backups/              # 备份检查
curl $H/api/audit?kind=revoke -H "$TOKEN"             # 异常审计
curl $H/api/audit/verify?full=1 -H "$TOKEN"           # 审计 HMAC 链校验
```

### 每月
```bash
curl $H/api/reports/monthly -H "$TOKEN"               # 月度报表
curl -OJ $H/api/reports/export.csv -H "$TOKEN"        # CSV 导出
```

### 客户全生命周期

```bash
# 开通
curl -X POST $H/api/customer -H "$TOK" \
    -d '{"username":"custA","password":"...","plan":"pro","email":"a@b.com"}'

# 发 API key
curl -X POST $H/api/customer/key -H "$TOK" -d '{"username":"custA"}'

# 构建（客户 key 调用——配额自动绑定）
curl -X POST $H/api/build -H "X-ApeLock-Key: sk_..." \
    -d '{"source_code":"...","level":"S2","product":"APP"}'

# 签发许可
curl -X POST $H/api/license -H "$TOK" \
    -d '{"product":"APP","machine_fp":"FP","customer":"custA"}'

# 发版 + 交付
curl -X POST $H/api/release -H "$TOK" \
    -d '{"product":"APP","version":"1.0","build_id":"..."}'
curl -X POST $H/api/deliver -H "$TOK" \
    -d '{"release_id":"rel_APP-1.0","customer":"custA"}'

# 续费
curl -X POST $H/api/renew -H "$TOK" \
    -d '{"license_id":"L-1","extend_days":365}'
```

---

## 四、MCP 发布

### Claude Desktop
```json
{"mcpServers":{"apelock":{"command":"python","args":["-m","apelock.mcp_server"],
  "env":{"APELOCK_CENTER_URL":"https://center.example.com",
         "APELOCK_CENTER_TOKEN":"YOUR_TOKEN"}}}}
```

### Cursor IDE
```json
{"mcpServers":{"apelock":{"command":"python","args":["-m","apelock.mcp_server"],
  "env":{"APELOCK_CENTER_URL":"https://center.example.com",
         "APELOCK_CENTER_TOKEN":"YOUR_TOKEN"}}}}
```

### SKILL 文件
保存为 `.claude/skills/apelock-pack.md`（Markdown 工具卡，含安全等级选择指南）。

### MCP 双模式
| 模式 | 环境变量 | 行为 |
|---|---|---|
| 代理 | APELOCK_CENTER_URL + TOKEN | 走中心 HTTP API |
| 本地 | 不设 URL | 直连本地存储 |

---

## 五、监控

### Prometheus scrape config

`/metrics` 与其它管理端点一样需要 API token。Prometheus 用 Bearer
形式提供（服务端同时接受 `X-ApeLock-Token` 与 `Authorization: Bearer`）：

```yaml
scrape_configs:
  - job_name: 'apelock-center'
    static_configs:
      - targets: ['center-host:8911']
    metrics_path: '/metrics'
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/apelock-token   # chmod 600
```

### 指标
apelock_builds_total / completed / failed
apelock_licenses_issued / revoked
apelock_releases_total / deliveries_total / downloads_total

---

## 六、故障恢复

| 场景 | 处置 |
|---|---|
| 服务重启 | 队列自动恢复 |
| 数据损坏 | backups/*.zip 解包恢复；账户/支付/通知/会话/`audit_hmac.key` 需另行备份 |
| 审计链告警 | `/api/audit/verify?full=1` 定位异常记录，保留现场并检查数据盘写入权限 |
| 私钥泄露 | genkeys 换根 + 吊销全部旧证 |
| 令牌泄露 | 删 tokens.json 条目 |
| Docker 不可用 | --build-sandbox local 降级 |
