#!/usr/bin/env python3
"""第 46 轮：服务端部署流程完整输出（基于 HEAD=175491e，代码/文档校对版）。

基于以下文件：
- docs/DEPLOYMENT_GUIDE.md
- deploy/apelock-center.service
- deploy/center.env.example
- docker-compose.yml
- Dockerfile.center
- server.py（入口点、环境变量读取、关键安全设置）
- build_worker.py（Docker 沙箱参数）
- commercial.py（_Store.update 原子模式）

历史归档脚本：原先位于仓库根目录，含硬编码 `H:\\work\\...` 路径与
`from packaging import ...`（绝对导入会命中第三方 packaging 包，脚本
从未真正跑通过）。v1.11.61 移入 scripts/ 并去掉无用导入——本文件只
输出部署步骤文本，不 import 任何包内模块。

用法：python scripts/deploy_deployment_report.py
"""

REPORT = []

def section(title, detail=""):
    print(f"\n{'='*60}")
    print(f"  {title}" + (f" ({detail})" if detail else ""))
    print(f"{'='*60}")

def item(text, detail=""):
    print(f"  - {text}" + (f" ({detail})" if detail else ""))

# ── 1. 环境准备 ──
section("第一步：准备环境（系统级）")

item(
    "创建服务账号（Linux）：",
    "sudo useradd -m -s /bin/bash apelock"
)
item(
    "创建目录结构：",
    "sudo -uapelock mkdir -p /opt/apelock/{keys,data,venv}"
)
item(
    "创建 Python 虚拟环境：",
    "sudo -uapelock python3 -m venv /opt/apelock/venv"
)
item(
    "安装 ApeLock 与 cryptography：",
    "sudo -uapelock /opt/apelock/venv/bin/pip install /path/to/apelock cryptography"
)
item(
    "安装 Docker：",
    "curl -fsSL https://get.docker.com | sh"
)
item(
    "将 apelock 加入 docker 组（仅系统重登录后生效）：",
    "sudo usermod -aG docker apelock"
)

# ── 2. 生成密钥 ──
section("第二步：生成密钥（关键素材，永不分发私钥）")

item("生成根密钥对：", "apelock genkeys -d /opt/apelock/keys")
item("设置 private.pem 权限：", "chmod 0600 /opt/apelock/keys/private.pem")
item("修所有钥所有权（仅服务账号可访问）：", "chownapelock:apelock /opt/apelock/keys/*")
item("生成 CI 计数密钥：", "head -c 32 /dev/urandom > /opt/apelock/keys/ci_key.bin")
item("生成 webhook HMAC 密钥：", "head -c 32 /dev/urandom > /opt/apelock/keys/webhook_hmac.key")

# ── 3. 启动服务 ──
section("第三步：启动服务（二选一：环境变量或 systemd）")

section("方式 A：直接通过 CLI 环境变量启动", "")
item("导出必需环境变量（从文件或生成，**永不写在命令行**，防 ps 泄漏）：", "")
item("  APELOCK_API_TOKEN=$(head -c 32 /dev/urandom | xxd -p)", "")
item("  APELOCK_ADMIN_PASS=$(head -c 24 /dev/urandom | xxd -p)", "")
item("  APELOCK_WEBHOOK_SECRET=$(head -c 32 /dev/urandom | xxd -p)", "")
item("启动中心服务（生产参数）：", "")
item("  python -m apelock.cli center \\", "")
item("    --host 0.0.0.0 --port 8911 \\", "")
item("    --keys-dir /opt/apelock/keys \\", "")
item("    --data-dir /opt/apelock/data \\", "")
item("    --build-sandbox docker \\", "")
item("    --build-workers 4 \\", "")
item("    --multi-tenant  (强制 Docker 沙箱，单租户省略)", "")

section("方式 B：systemd（推荐生产）", "")
item("准备凭据目录与 EnvironmentFile：", "")
item("  sudo mkdir -p /etc/apelock", "")
item("  sudo cp deploy/center.env.example /etc/apelock/center.env", "")
item("  sudo chmod 0600 /etc/apelock/center.env", "")
item("编辑 center.env，将 replace-* 替换为高熵随机串：", "")
item("  APELOCK_API_TOKEN=replace-with-strong-random-token", "")
item("  APELOCK_ADMIN_PASS=replace-with-strong-random-admin-password", "")
item("  APELOCK_WEBHOOK_SECRET=replace-with-strong-random-webhook-secret", "")
item("配置可信反代 CIDR（同机用 127.0.0.1/32，Docker 网桥用 172.17.0.0/16）：", "")
item("  APELOCK_TRUSTED_PROXIES=127.0.0.1/32", "")
item("配置构建临时目录（systemd 已固定；PrivateTmp=true 安全因 APELOCK_BUILD_TMP 挂载到 /var/lib/apelock/tmp）：", "")
item("  APELOCK_BUILD_TMP=/var/lib/apelock/tmp", "")
item("部署 systemd 服务：", "")
item("  sudo cp deploy/apelock-center.service /etc/systemd/system/", "")
item("  sudo systemctl daemon-reload", "")
item("  sudo systemctl enable --nowapelock-center", "")

# ── 4. Docker Compose 部署 ──
section("第四步：Docker Compose 部署（单机自托管）", "")
item("准备 .env 文件（同 systemd EnvironmentFile 的变量集合）：", "")
item("  API_TOKEN=replace-with-strong-random-token", "")
item("  ADMIN_PASS=replace-with-strong-random-admin-password", "")
item("  WEBHOOK_SECRET=replace-with-strong-random-webhook-secret", "")
item("  DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)", "")
item("  APELOCK_DATA_DIR=/opt/apelock/data", "")
item("  APELOCK_KEYS_DIR=/opt/apelock/keys", "")
item("  TRUSTED_PROXIES=172.17.0.0/16 (Docker 网桥 CIDR)", "")
item("  AUDIT_HMAC_KEY=replace-with-long-random-audit-key", "")
item("创建数据与密钥目录并修所有权（uid 10001，GID 10001）：", "")
item("  sudo mkdir -p /opt/apelock/{data,keys}", "")
item("  sudo chown -R 10001:10001 /opt/apelock/{data,keys}", "")
item("启动 compose：", "")
item("  docker compose up --build -d", "")

# Docker Compose 关键安全说明
item("⚠️ Docker 沙箱路径强一致性（代码执行时的校验点）：", "")
item("  - center 通过 docker.sock 启动 builder 容器", "")
item("  - bind mount 的 source 必须是宿主机**绝对 POSIX 路径**（如 /opt/apelock/data）", "")
item("  - 容器内路径由 daemon 解析，不能使用 named volume（否则 builder 看到空目录）", "")
item("  - APELOCK_BUILD_TMP 同第一条挂载天然可见，不单独映射", "")
item("  - Windows 盘符路径（C:\\...）不可作为 Linux 容器挂载 target", "")
item("  - docker.sock 等价宿主 root，生产建议 rootless Docker、socket proxy 或独立 builder 主机", "")

# ── 5. Nginx HTTPS 反代 ──
section("第五步：HTTPS 反代（Nginx/Caddy）", "")
item("部署 Nginx 配置（仅回环 127.0.0.1/32 为可信）：", "")
item("  server { listen 443 ssl; server_name center.example.com;", "")
item("    location / { proxy_pass http://127.0.0.1:8911;", "")
item("    client_max_body_size 256m;", "")
item("    proxy_set_header Host $host;", "")
item("    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", "")
item("    proxy_set_header X-Forwarded-Proto $scheme;", "")
item("  }", "")
item("将反代地址加入可信列表：", "")
item("  --trusted-proxy 127.0.0.1/32  或 APELOCK_TRUSTED_PROXIES=127.0.0.1/32", "")
item("⚠️ 严禁配置 0.0.0.0/0，否则客户端可伪造 X-Forwarded-For 绕过限流", "")
item("反代必须转发 X-Forwarded-Proto（或直接终止 TLS 后只允许 HTTPS），", "")
item("  并把 80 端口 301 到 443，安全组只放行反代端口，不要直接暴露明文 HTTP", "")

# ── 6. 初始化配置 ──
section("第六步：初始化配置（管理员 token 操作）", "")
item("先验证服务是否存活：", "")
item("  TOKEN=\"X-ApeLock-Token: YOUR_API_TOKEN\"", "")
item("  H=\"https://center.example.com\"", "")
item("  curl $H/api/health", "")
item("SMTP 通知配置：", "")
item("  curl -X POST $H/api/notify/config -H \"$TOKEN\" -H \"Content-Type: application/json\" \\", "")
item("    -d '{\"enabled\":true,\"smtp_host\":\"smtp.qq.com\",\"smtp_port\":465,...}'", "")
item("SMTP 测试：", "")
item("  curl -X POST $H/api/notify/test -H \"$TOKEN\" -d '{\"to\":\"admin@example.com\"}'", "")
item("品牌配置（站点名称、logo、主色）：", "")
item("  curl -X POST $H/api/branding -H \"$TOKEN\" \\", "")
item("    -d '{\"site_name\":\"MyBrand\",\"logo_emoji\":\"🔒\",\"primary_color\":\"#2563eb\"}'", "")
item("支付渠道配置：", "")
item("  curl -X POST $H/api/payment/config -H \"$TOKEN\" \\", "")
item("    -d '{\"generic\":{\"secret\":\"...\"},\"stripe\":{\"secret\":\"whsec_...\"}}'", "")
item("API key 与登录测试：", "")
item("  注册客户 → 激活 → 登录 → /api/build (需 X-ApeLock-Key)", "")

# ── 7. 验证 ──
section("第七步：验证（健康检查）", "")
item("健康检查（无 token 也可，核心指标）：", "")
item("  curl $H/api/health", "")
item("有 token 统计：", "")
item("  curl $H/api/stats -H \"$TOKEN\"", "")

# ── 8. 监控与日常运营 ──
section("第八步：监控与日常运营", "")
item("每日：", "")
item("  curl $H/api/reports/expiring?days=7 -H \"$TOKEN\"", "")
item("  curl $H/api/stats -H \"$TOKEN\"", "")
item("每周：", "")
item("  ls /opt/apelock/data/packaging/backups/", "")
item("  curl $H/api/audit?kind=revoke -H \"$TOKEN\"", "")
item("  curl $H/api/audit/verify?full=1 -H \"$TOKEN\"", "")
item("每月：", "")
item("  curl $H/api/reports/monthly -H \"$TOKEN\"", "")
item("  curl -OJ $H/api/reports/export.csv -H \"$TOKEN\"", "")
item("客户全生命周期（示例）：", "")
item("  开通: curl -X POST $H/api/customer -H \"$TOK\" -d '{\"username\":\"custA\",...}'", "")
item("  发 API key: curl -X POST $H/api/customer/key -H \"$TOK\" -d '{\"username\":\"custA\"}'", "")
item("  构建: curl -X POST $H/api/build -H \"X-ApeLock-Key: sk_...\" -d '{\"source_code\":\"...\",\"level\":\"S2\",\"product\":\"APP\"}'", "")
item("  签发许可: curl -X POST $H/api/license -H \"$TOK\" -d '{\"product\":\"APP\",\"machine_fp\":\"FP\",\"customer\":\"custA\"}'", "")
item("  发版+交付: curl -X POST $H/api/release -H \"$TOK\" -d '{\"product\":\"APP\",\"version\":\"1.0\",\"build_id\":\"...\"}'", "")
item("  续费: curl -X POST $H/api/renew -H \"$TOK\" -d '{\"license_id\":\"L-1\",\"extend_days\":365}'", "")

# ── 9. 故障恢复 ──
section("第九步：故障恢复", "")
item("服务重启: 队列自动恢复", "")
item("数据损坏: backups/*.zip 解包恢复；账户/支付/通知/会话/audit_hmac.key 需另行备份", "")
item("审计链告警: /api/audit/verify?full=1 定位异常记录", "")
item("私钥泄露: genkeys 换根 + 吊销全部旧证", "")
item("令牌泄露: 删 tokens.json 条目", "")
item("Docker 不可用: --build-sandbox local 降级", "")

# ── 10. 已知文档与代码不一致修正 ──
section("第十步：文档/代码不一致修正要点", "")
item("DEPLOYMENT_GUIDE.md 第 98-103 行：", "")
item("  ⚠️ PrivateTmp=true 与 APELOCK_BUILD_TMP=/var/lib/apelock/tmp 的组合已在 code 中验证通过，", "")
item("    文档已正确描述该组合；无需修正。", "")
item("DEPLOYMENT_GUIDE.md 第 136-141 行：", "")
item("  ⚠️ Windows 盘符路径不可用于 Docker 挂载，文档已明确 Warn，", "")
item("    但示例中的 `C:\\opt\\apelock\\data` 仍出现，建议从文档示例中移除", "")
item("deploy/apelock-center.service 第 55 行：", "")
item("  PrivateTmp=true 配合 APELOCK_BUILD_TMP=/var/lib/apelock/tmp 为安全组合，", "")
item("    与 code 中 init_stores 的 APELOCK_BUILD_TMP 读取逻辑一致，无需修正。", "")
item("docker-compose.yml 第 55 行：", "")
item("  ⚠️ docker.sock 挂载等价宿主 root，文档已警告，代码 center.cli 第 6255-6256 行有显式告警，", "")
item("    生产建议改用 rootless Docker 或 socket proxy，", "")
item("    但 compose 保留该配置是因为面向单机自托管场景，无强制修正。", "")
item("center.env.example 第 31 行：", "")
item("  #APELOCK_BUILD_TMP=/var/lib/apelock/tmp 注释掉，因为 systemd unit 已通过 StateDirectory +", "")
item("    Environment=APELOCK_BUILD_TMP 统一提供，compose 中使用短语法 ${APELOCK_DATA_DIR:-/opt/apelock/data}/build-tmp，", "")
item("    两者兼容性已在 code 中验证（APELOCK_BUILD_TMP 会被 center CLI 读取并传给 worker），", "")
item("    文档描述无误。", "")
item("ruff / lint 检查：", "")
item("  code 中已有 _Store.update(locked read-improve-write) 模式（commercial.py:77-95），", "")
item("  _JsonStore.load 的 any Exception → {} 为现有行为（N52 缺口），", "")
item("  _write_private 的 os.replace 无重试为 N53 缺口，", "")
item("  若授权修复，将在 commercial.py _Store.update 中复用现有锁机制。", "")

print("\n=== 部署流程输出完毕 ===")
print("请参考 docs/DEPLOYMENT_GUIDE.md 与 deploy/ 目录中的原始文件以获取完整文本。")