# macOS Secure Enclave 外部 helper 协议（v1.11.81）

> **先说边界**：ApeLock **不内置** Secure Enclave 访问，也不随包分发 CryptoKit
> 代码。本文定义的是「用户自带、用户签名、用户显式指定的 helper」与 ApeLock
> 之间的一问一答协议。ApeLock 只做协议绑定与错误拒绝，**不核验 helper 的签名**
> （由 macOS Gatekeeper / 用户自身负责），也**不声称** EAL5+/CC 认证或
> 「密钥永不出芯片」。

## 1. 调用方式

```bash
apelock license hwroot helper --helper "/usr/local/bin/apelock-se-helper" --op probe
apelock license hwroot helper --helper "/usr/local/bin/apelock-se-helper" \
    --op generate --context app-prod --nonce <hex>
```

`--helper` 是完整的命令字符串（用 shell 词法切分，不经过 shell 执行）。
请求 JSON 经 **stdin** 传入，密钥/密文绝不出现在 argv；响应只允许 stdout
单行 JSON，stderr 只用于诊断。默认超时 20 秒，响应上限 64 KiB。

## 2. 协议

请求：

```json
{"v":1,"proto":"APELOCK-SE-HELPER1","op":"generate",
 "context":"app-prod","challenge":"<hex nonce>","data":"<base64 sealed blob>"}
```

响应：

```json
{"v":1,"proto":"APELOCK-SE-HELPER1","ok":true,"op":"generate",
 "identity":"<64 hex>","payload":"<base64>","error":""}
```

| 操作 | 请求 data | 响应 payload | 说明 |
|---|---|---|---|
| `probe` | 空 | 空 | 只返回 `identity`，用于探测 helper 是否按协议应答 |
| `generate` | 空 | 密封块（base64） | helper 内部生成密钥并只回密文，明文不经过 ApeLock |
| `unseal` | 密封块 | 明文密钥 | 明文会进入 ApeLock 进程内存，**root 仍可读取** |
| `attest` | 空 | 签名/证明 blob | 格式由 helper 自定义，ApeLock 原样透传，不解释 |

字段约束：`v` 必须为 1；`proto` 必须为 `APELOCK-SE-HELPER1`；`op` 必须回显
请求值且在白名单内；`ok=false` 视为失败并展示 `error`；base64 严格解码；
任一不符即抛 `HelperError`，CLI 退出码 1。

## 3. helper 实现责任（不在本仓库）

1. 用 Swift + CryptoKit 访问 Secure Enclave，生成 P-256 密钥，签名/解封在
   enclave 内完成；
2. 用正式 Apple Developer ID 签名并公证，固定安装路径；
3. `identity` 返回稳定设备/密钥标识（建议 `sha256(pubkey)`），不得返回可
   变更的随机值；
4. `unseal` 只在成功时返回明文，失败返回 `ok=false`，不要写 stdout 诊断文本；
5. 自行处理首次运行的生物识别/用户存在策略；ApeLock 不传用户口令。

参考骨架（**仅示意，不是可编译产品代码**）：

```swift
// 只展示协议边界：实际实现需自行处理访问组、访问控制与错误映射。
import Foundation
import CryptoKit

let req = try JSONDecoder().decode(Request.self, from: FileHandle.standardInput.readDataToEndOfFile())
let key = try SecureEnclave.P256.Signing.PrivateKey(
    dataRepresentation: loadKeyBlob(req.context), accessControl: guardParams)
let sig = try key.signature(for: Data(hex: req.challenge))
let res = Response(v: 1, proto: "APELOCK-SE-HELPER1", ok: true,
                   op: req.op, identity: sha256(key.publicKey.rawRepresentation),
                   payload: sig.rawRepresentation.base64EncodedString(), error: "")
FileHandle.standardOutput.write(try JSONEncoder().encode(res))
```

## 4. 常见误读

* 「ApeLock 支持 Secure Enclave」→ 应说：**可通过外部 helper 协议接入 SE**；
* 「密钥永不出芯片」→ 错。`unseal` 明确把明文送回调用进程；
* 「helper 经过审计/认证」→ 错。helper 由用户自带，审计责任在提供方。

## 5. 测试

* `tests/test_v1181_p2_hwroot.py` 的 `TestSeHelperProtocol` 用假 runner 覆盖协议往返、
  版本错误、op 回显不符、非法 base64、超限响应；
* 实机 SE 往返需在 macOS 上自备 helper 并手工验证，CI 只做协议层检查。
