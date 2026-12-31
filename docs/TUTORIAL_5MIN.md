# ApeLock 5 分钟教程 + 决策树

## 决策树（30 秒选定保护方案）

```
你要保护什么？
│
├── Python 脚本（有明文 .py 源码）
│   ├── 需要"一条命令出商业级产物"？
│   │   └── apelock lock app.py --level L4 --product APP
│   │       （或用 deliver：加许可证/runtime/冒烟/清单，见下方教程）
│   │
│   ├── 只想重命名/去注释，不要运行时？
│   │   └── apelock pack app.py --rft-only --rename
│   │
│   └── 核心函数需要不可逆保护？
│       └── apelock native app.py --onefile（整脚本编译）
│           或 apelock pack app.py --bcc-functions hot_path,compute
│           （函数级 C 编译：自动 extract→Nuitka→.pyd+stub，v1.11.14）
│
├── AI 模型 / 资源文件
│   └── apelock assets pack model.onnx/ -o model.ape --chunk-compress
│       （流式/随机访问/增量/水印见 docs/ASSETS.md）
│
├── MCU / 嵌入式（K230、ESP32 等 MicroPython 设备）
│   └── apelock mcu lock app.py --uid <设备uid> --license pub.pem \
│           --keys-dir keys -o dist_k230
│       （加密+一机一码+资产绑定，真机验证见 docs/MCU_K230.md / MCU_ESP32.md）
│
├── Java / C# 源码
│   └── apelock pack Src.java --lang java --rename
│       + apelock harden app.jar --tool proguard
│       + apelock licgate --lang java --pubkey public.pem
│
└── 整个交付（代码 + 资源 + 许可证 + runtime + 清单）
    └── apelock deliver app.py --product APP --customer 客户A -o dist/
```

一机一码（不用先拿指纹再编译，v1.11.15 授权信封）：

```
1. 构建一次（不绑定机器，产物可分发）:
   apelock lock app.py --level L4 --license pub.pem -o dist/
   （L4 不给 --bind 自动启用授权信封；或 pack --lic-wrap）

2. 每台客户机:
   客户机: apelock fingerprint            # 把指纹发给你
   构建端: apelock ops issue --key private.pem --bind <客户机指纹> \
               --salt salt.bin --product APP
   把新 .lic 发给客户替换 <产物>.lic

   错误机器拆不出正确载荷密钥 → 离机不可解密（加密级绑定）
```
```

## 5 分钟教程（用 deliver 走完一个真实交付）

### 1. 安装

```bash
pip install -e .
```

### 2. 写一个要保护的脚本

```bash
echo "print('hello from protected code')" > app.py
```

### 3. 一键交付

```bash
apelock deliver app.py --product DEMO --customer 测试客户 --level L4 -o dist/
```

输出：
```
指纹: 2168b349...
genkeys → dist/keys
ops issue → dist/keys/issued/DEMO-测试客户.lic
lock → dist/app_locked.py
.lic → dist/app_locked.py.lic
apelock_runtime → dist/apelock_runtime（5 文件，salt.bin 已剔除）
smoke: ✅ 运行完成并退出 rc=0
manifest → dist/DELIVERY_MANIFEST.json（8 文件）

📦 交付目录: dist/
   交付清单: dist/DELIVERY_MANIFEST.json（发给客户核对 SHA256）
```

### 4. 验证产物

```bash
cd dist/
python app_locked.py               # 输出 "hello from protected code"
python -c "import json; print(json.load(open('DELIVERY_MANIFEST.json'))['files'])"
```

### 5. 发给客户

把整个 `dist/` 目录打包发给客户。客户需要 Python 环境（rt c 产物
绑定当前 minor 版本）。

## 高层 Python API（给集成方）

```python
import apelock

with apelock.project("./app.py", level="L4") as proj:
    proj.license(product="OEC", expiry="2027-12-31")  # 自动 genkeys+签发
    proj.assets("res/", chunk_compress=True)
    out = proj.build()             # → Result
    v = proj.verify()              # smoke + 交付校验
    print(v["output"])             # 产物路径
```

`license_pub` 不传时自动 genkeys + 签发（开发/测试）；生产环境传入
已有公钥路径，配合 `ops issue` 签发正式许可证。

## 许可证自助续期（客户侧）

```bash
apelock renew --server http://lic.example.com:8700 \
    --product APP --lic app_locked.py.lic
```

流程：读当前 .lic → 提交 License Server 验证 → 获取新 .lic → 原子替换
（旧文件备份为 .bak）。

服务端（v1.11.19）支持：吊销清单贯通、`/api/revoke` + `/api/list`、
Token 认证（`--token` / APELOCK_LIC_TOKEN）、限流、续期宽限期可配
（`--grace-days`）——参数与诚实边界见 docs/USAGE.md 七a。

## 常见问题

| 问题 | 原因 |
|---|---|
| rc=3 缺少许可证文件 | .lic 不在产物同目录 |
| rc=4 完整性校验失败 | 产物被篡改，或 bind-data 内容不匹配 |
| rc=7 机器指纹不匹配 | 许可证绑定其他机器 |
| rc=11 缺少外部密钥 | 环境变量 APELOCK_OUTER_KEY 或 .key 文件 |
| salt.bin 泄露 | **构建端机密！** deliver 自动剔除，手工拷贝时千万别带 |
