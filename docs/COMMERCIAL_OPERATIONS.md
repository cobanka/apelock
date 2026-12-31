# ApeLock 打包分发中心 · 商业运营手册（v1.11.41）

> 面向运营者/销售/客服/财务。技术部署见 `PACKAGING_CENTER.md`；
> 安全边界见 `DELIVERY_STACK.md`。

## 一、商业模型与收入链路（v1.11.41 全自动化）

```
获客        落地页 GET /（产品目录）或试用 POST /api/trial
   │
自助注册    POST /api/register（须 accept_eula；SMTP 启用→邮件激活，
   │        未启用→运营审批）          POST /api/activate
   │
转化触达    到期里程碑 30/7/1/过期自动邮件（notifier 后台每日扫描）
   │
交易        下单 POST /api/order（可带优惠券折扣）
   │           │ 支付渠道回调 POST /api/webhook/payment（HMAC 验签）
   │           ▼ 自动标记 paid → 自动开通套餐 → 邮件知会
   │        （人工通道：/ui/orders 标记收款，同样自动开通+通知）
   │
交付        发版 /api/release → 交付 /api/deliver（下载令牌+邮件通知）
   │        多文件构建自动附 EXE 构建脚本 + OTA 客户端组件
   │
续期        到期前 7 天 auto_renew 客户自动生成续费订单
   │        → webhook 支付 → 许可证自动换发 +365 天（无需人工）
   └─ 运营兜底: GET /api/reports/expiring → POST /api/renew
```

## 二、套餐体系（plans.json，可自行调整）

| 套餐 | 参考价 | 月构建 | 有效许可 | 安全等级 | 特性 |
|---|---|---|---|---|---|
| trial | 0 | 3 | 1 | S1/S2 | 14 天试用（`_TRIAL_MAX_DAYS=14` 硬上限） |
| basic | ¥1,980/年 | 30 | 10 | S1/S2 | 邮件支持 |
| pro | ¥6,800/年 | 120 | 100 | S1-S3 | 一机一码 + License Server + 优先支持 |
| enterprise | 议价 | 不限 | 不限 | S1-S4 | 私有部署 + SLA |

* 配额执行：`POST /api/build`、`/api/license` 按**调用方身份**校验
  （API key 客户强制绑定；超额返回 HTTP 402）。
* `price_cny=0`（enterprise）= 议价，下单须显式 `amount`。

## 三、身份体系（v1.11.35 起）

| 身份 | 载体 | 权限 | 审计 actor |
|---|---|---|---|
| admin/operator | WebUI 会话 或 X-ApeLock-Token | 全部运营操作 | `<username>` / `token` |
| customer（门户） | WebUI 会话（customer 角色） | 只读自己的许可/交付/订单 | `<username>` |
| **客户 API key** | `X-ApeLock-Key: sk_…` | 构建/签发/校验/交付与构建列表（仅自己的记录，配额绑定） | `key:<username>` |
| 匿名 | — | 公开端点（试用/校验/注册/激活/OTA/法务/健康） | `anon` |

* API key 明文仅创建/重置时显示一次（UI 客户页或
  `POST /api/customer/key`）；档案只存 sha256。
* **API key 客户的 customer 字段强制绑定**：与 key 身份不一致
  一律 403——冒用/消耗他人配额不可行。

## 四、标准销售 SOP

### 1. 获客与试用
* 把落地页发给客户；或客户自助 `POST /api/trial`
  （14 天不绑机；每 IP 每日 10 次；`_ALLOW_OPEN_TRIAL=false` 时需
  认证——生产默认关闭公开试用，改为引导注册）。
* 注册：`POST /api/register`（须接受 EULA）。SMTP 启用 → 客户邮箱
  收激活链接；未启用 → 「用户」页启用账户完成审批。
  * 自助注册固定为 `trial` 套餐；付费套餐只能通过订单收款或管理员
    变更开通，客户端传入的 `plan` 会被忽略。
  * 激活令牌 24 小时过期，过期后需运营在「用户」页手动启用。
* **SMTP 配置**（一次性）：`POST /api/notify/config` 填
  host/port/user/pass/from/site_url，`enabled: true`。

### 2. 报价与下单
* `/ui/orders` 或 `POST /api/order`（customer/plan/coupon/amount）。
* 优惠券：`POST /api/coupon` 创建（折扣率/定额/有效期/次数/套餐
  限定）；下单自动折扣，**收款时核销**（弃单不占用名额）。

### 3. 收款（两条通道）
| 通道 | 流程 | 开通 |
|---|---|---|
| 人工 | 对公/扫码收款 → `/ui/orders/pay` 标记（方式+流水） | 自动开通套餐 + 邮件知会 |
| **webhook** | 支付渠道回调 → `POST /api/webhook/payment`，`X-Signature = HMAC-SHA256(raw_body, APELOCK_WEBHOOK_SECRET)` | 自动 paid + 开通 + 通知，幂等 |

服务端须设环境变量 `APELOCK_WEBHOOK_SECRET`；`external_id` 存渠道
单号对账。发票：客户 `POST /api/order/invoice` 申请 → 运营
`/api/order/invoice/issue` 开票。

### 4. 开通与交付
* 客户开通即含 API key 发放（UI 客户页按钮，明文一次显示）。
* 打包：单文件 `source_code` 或多文件 `files={relpath:b64}`——
  入口硬锁（rt c + 许可证）+ 模块源级保护；多文件自动附
  PyInstaller spec + build_exe.bat/sh + update_check.py。
* 发版 `/api/release` → 交付 `/api/deliver`（生成 `/dl/` 令牌 +
  邮件通知客户）。

### 5. 续期经营（自动化为主，人工兜底）
* **自动**：客户档案 `auto_renew`（`POST /api/customer/auto-renew`）
  → 到期前 7 天自动生成续费订单 → 支付 → 许可证自动 +365 天。
* **人工兜底**：每周看 `GET /api/reports/expiring?days=30`；
  续费后 `POST /api/renew`（extend_days/new_expiry）。
* 优惠券/发票/续费全部留痕 audit.jsonl。

## 五、OTA 版本推送

1. 交付的多文件产物自带 `update_check.py`；客户应用启动时调用
   `check_update(current_version)`。
2. 中心公开端点 `POST /api/updates/check` 返回
   `{newer, latest, notes, download_page}`。
3. 发新版本：构建 → `/api/release`（版本号升位）→ 客户端下次启动
   即提示升级；下载走交付令牌。

## 六、数据资产与备份

| 资产 | 位置 | 保障 |
|---|---|---|
| 全部商业状态 | `<data-dir>/packaging/`（users/plans/customers/orders/coupons/tokens/releases/notify/audit） | **每日自动备份** `<data-dir>/packaging/backups/backup-YYYYMMDD.zip`（保留 30 份） |
| 签发根 | `keys/private.pem` | 离线单独备份；权限已收敛（0600/icacls） |
| 手动备份 | `GET /api/backup` | 恢复 = 解包 zip 回 data 目录 |

## 七、安全与合规

* 生产必须 HTTPS 反代；对外监听（0.0.0.0）且无 token/账户时中心
  **拒绝启动**。
* 通知/激活/续费提醒发客户邮箱；GDPR 类删除请求
  `POST /api/gdpr/delete`（禁用+匿名化，审计按法律义务保留）。
* EULA/服务条款由运营配置（`POST /api/legal`），注册强制接受并
  留痕；模板建议法务审核后启用。
* 公开端点全部限流（validate 60/min、trial 10/day/IP；注册 5/min、
  激活 10/min、OTA 60/min、支付回调 120/min/IP）。
* rt c 交付边界：防逆向是「提高成本」，真机密 =
  `--outer-key` / 逐机 lic-wrap（`DELIVERY_STACK.md`）。

## 八、绩效指标

* **转化漏斗**：注册数（kind=register）→ 订单数（order）→
  收款数（pay）→ 续费数（renew）。
* **客户健康**：`/api/customers` 的用量/配额占比（接近上限=升级
  商机）；`auto_renew` 占比。
* **财务**：`/api/reports/monthly`（月度构建/签发/收款时序）+
  `/api/reports/export.csv`（订单+许可明细，可直接进财务）。
* **留存**：expiring 报表中的续费覆盖率。

## 九、当前剩余缺口（诚实清单，按优先级）

| 优先级 | 缺口 | 现状与建议 |
|---|---|---|
| 高 | **构建环境隔离** | 客户代码在构建机明文目录执行（编译不执行源码，但恶意依赖可被 import 触发）。建议 Docker worker：构建任务进一次性容器（`build_worker` 已在架构文档规划） |
| 高 | **EXE 真实编译** | 当前交付构建脚本（目标机执行）；EXE 编译需装客户依赖的宿主，与 Docker worker 同批解决 |
| 中 | **支付渠道适配器** | webhook 通用协议已就绪；支付宝/微信/Stripe 的签名验签适配器按所选渠道补一个 50 行左右的 handler |
| 中 | **通知渠道扩展** | 邮件已通；短信/企业微信/钉钉 webhook 按需加 channel |
| 中 | **构建并发** | 单工作线程；多客户并发按 FIFO 排队。可改线程池（小改） |
| 低 | **订阅扣款授权** | auto_renew 生成订单仍需客户支付（webhook 自动化）；托管扣款需渠道资质 |
| 低 | **多租户 SaaS 化** | 当前单厂商自运营；多租户（每厂商独立 keys/data/品牌）需大改 |

## 十、故障与恢复

| 场景 | 处置 |
|---|---|
| 服务重启 | 构建队列自动恢复（queued/building 重新入队）；商业状态落盘 |
| 数据损坏 | 用最近 `backups/backup-*.zip` 解包恢复；audit 为 append-only 可对账 |
| 私钥泄露 | 立即 genkeys 换根 + 吊销全部旧证 + 客户换发（成本高——平时严格保管） |
| 下载令牌泄露 | 令牌有过期时间；紧急时删除 `tokens.json` 对应条目即失效 |
| 客户纠纷 | audit.jsonl（含 actor/IP/时间）为对账凭据 |

## 十一、快速命令参考

```bash
# 通知配置（一次性）
curl -X POST $H/api/notify/config -H "$TOK" -d '{"enabled":true,"smtp_host":"smtp.qq.com","smtp_port":465,"smtp_user":"a@b.com","smtp_pass":"xxx","from_addr":"a@b.com","site_url":"https://center.example.com"}'

# 客户全生命周期
curl -X POST $H/api/customer -H "$TOK" -d '{"username":"custA","password":"...","plan":"pro","email":"a@b.com"}'
curl -X POST $H/api/customer/key -H "$TOK" -d '{"username":"custA"}'      # API key
curl -X POST $H/api/customer/auto-renew -H "$TOK" -d '{"username":"custA","enabled":true}'

# 交易
curl -X POST $H/api/order -H "$TOK" -d '{"customer":"custA","plan":"pro","coupon":"SAVE20"}'
curl -X POST $H/api/webhook/payment -H "X-Signature: <hmac>" -d '{"oid":"ORD-...","method":"alipay","ref":"..."}'
curl -X POST $H/api/order/invoice -H "$TOK" -d '{"oid":"ORD-...","title":"甲公司","tax_id":"..."}'

# 经营
curl "$H/api/reports/expiring?days=30" -H "$TOK"
curl "$H/api/reports/monthly" -H "$TOK"
curl -OJ "$H/api/reports/export.csv" -H "$TOK"
curl -OJ "$H/api/backup" -H "$TOK"
```
