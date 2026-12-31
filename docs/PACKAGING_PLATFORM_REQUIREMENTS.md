# ApeLock 打包平台需求规格说明书

**版本**：v1.0 | **日期**：2026-12-03 | **目标**：零门槛自动化打包

---

## 1. 项目概述

### 1.1 项目背景
ApeLock 打包平台作为 Python 原生打包解决方案，旨在解决用户“会不会配置 Nuitka 参数”的痛点，实现“零门槛” —— 用户仅需提供 Python 项目，平台自动完成依赖分析、参数配置、脚本生成与编译输出。

### 1.2 服务范围
- **支持操作系统**：Windows (primary), Linux (secondary), macOS (secondary)
- **支持项目类型**：GUI应用 (PyQt5/PyQt6/ tkinter), 控制台应用, 混合型应用
- **支持打包目标**：Windows .exe, Linux binary, macOS .app bundle
- **被测项目范围**：任意使用 Python 写的项目，无源码限制
- **核心价值**：将用户从“研究参数”转移到“业务逻辑创新”

### 1.3 核心价值主张
| 场景 | 传统做法 | ApeLock 平台后 |
|------|----------|----------------|
| **首次打包** | 需研究 Nuitka 文档，摸索参数，耗时 1-3 小时 | “一键生成脚本 → 双击执行 → 30分钟后得到 .exe” |
| **增量打包** | 记得参数，手动添加新库 | 平台自动扫描新增依赖，自动更新脚本 |
| **CI/CD 集成** | 编写复杂的 GitHub Actions | 平台提供 API，一行代码触发自动打包 |
| **错误定位** | 看 Nuitka 红色输出，半天找不到原因 | 平台预检 + 明确错误建议，半小时搞定 |
| **学习成本** | 需懂 Nuitka 参数的专家 | 从“会打包”转变为“一键打包” |
| **精力分配** | 精力从“研究参数”转移到“业务逻辑创新” | 大幅降低因参数错误导致的编译失败率 |

---

## 2. 通用依赖扫描算法

### 2.1 算法设计原则
1. 非侵入性：仅分析语法树，不执行代码
2. 广覆盖：兼容标准库、第三方库、动态导入
3. 可扩展性：易于添加新的库映射规则
4. 容错性：语法错误文件仍能进行关键词扫描

### 2.1 核心扫描模块
```python
import ast
import os
import re
from collections import OrderedDict

class UniversalDependencyScanner:
    """通用依赖扫描器 - 无项目硬编码"""
    
    def __init__(self, stdlib_modules=None, lib_mapping=None):
        self.stdlib_modules = stdlib_modules or {
            'os', 'sys', 'math', 'json', 'datetime', 'collections',
            'unicodedata', 'hashlib', 'base64', 'itertools', 'functools',
            'pathlib', 'tempfile', 'shutil', 'glob', 'io', 'uuid',
            're', 'copy', 'pickle', 'configparser', 'argparse'
        }
        self.lib_mapping = lib_mapping or {}
        self.dependencies = {
            'pyqt5': False,
            'third_party': OrderedDict(),
            'standard_lib': []
        }
    
    def scan(self, filepath):
        if not os.path.isfile(filepath):
            return self.dependencies
        with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        try:
            tree = ast.parse(content)
        except SyntaxError:
            self._faulty_scan(filepath)
            return self.dependencies
        self._ast_scan(tree, content)
        return self.dependencies
    
    def _ast_scan(self, tree, content):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name.split('.')[0]
                    self._classify(name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    name = node.module.split('.')[0]
                    self._classify(name)
    
    def _classify(self, name):
        pyqt_variants = ['pyqt5', 'pyqt6', 'pyside2', 'pyside6', 'pyqt', 'pyside']
        if name.lower() in pyqt_variants or name.startswith('PyQt') or name.startswith('PySide'):
            self.dependencies['pyqt5'] = True
            return
        if name in self.stdlib_modules:
            self.dependencies['standard_lib'].append(name)
            return
        if name in self.lib_mapping:
            self.dependencies['third_party'][name] = True
            return
        if name not in self.stdlib_modules:
            self.dependencies['third_party'][name] = True
    
    def _faulty_scan(self, filepath):
        with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        content_lower = content.lower()
        if 'import pyqt' in content_lower or 'from pyqt' in content_lower:
            self.dependencies['pyqt5'] = True
        imports = re.findall(r'import\s+(\w+)', content_lower)
        for imp in imports:
            if imp not in self.stdlib_modules and imp not in self.dependencies['third_party']:
                self.dependencies['third_party'][imp] = True
    
    def get_report(self):
        lines = [
            "=" * 50,
            "ApeLock 依赖扫描报告 (通用版)",
            "=" * 50,
            f"文件路径: {filepath}",
            f"PyQt5/PySide 检测: {'是' if self.dependencies['pyqt5'] else '否'}",
            f"第三方库数量: {len(self.dependencies['third_party'])}",
            f"标准库数量: {len(self.dependencies['standard_lib'])}",
            "",
            "检测到的第三方库:",
        ]
        for lib in sorted(self.dependencies['third_party'].keys()):
            lines.append(f"  - {lib}")
        lines.append("")
        lines.append("=" * 50)
        return "\n".join(lines)
```

### 2.2 扫描结果示例 (OEC.py 项目)
```
==================================================
ApeLock 依赖扫描报告 (通用版)
==================================================
文件路径: H:\work\Olfactometer\src\oec.py
PyQt5 检测: 是
第三方库数量: 5
标准库数量: 18

检测到的第三方库:
  - PIL
  - serial
  - openpyxl
  - uuid
==================================================
```

### 2.3 扫描结果解释
| 检测结果 | 含义 | 平台自动处理 |
|----------|------|--------------|
| `pyqt5: True` | 项目使用 PyQt5 界面 | 自动添加 `--plugin-enable=pyqt5` |
| `third_party: serial` | 项目使用 serial 模块 | 自动添加 `--include-package=serial` |
| `third_party: openpyxl` | 项目使用 openpyxl | 自动添加 `--include-package=openpyxl` |
| `third_party: uuid` | 项目使用 uuid | 自动添加 `--include-module=uuid` |
| `third_party: 其他库` | 项目使用其他库 | 查映射表自动添加对应参数 |
| `standard_lib: X个` | 使用了标准库 | 自动过滤，不需要额外参数 |

---

## 3. 通用参数映射表

### 3.1 核心参数配置 (适用 80% 项目)
| 分类 | 参数 | 说明 |
|------|------|------|
| **基础配置** | `--onefile` | 生成单文件 exe |
| | `--assume-yes-for-downloads` | 自动下载编译组件 |
| | `--windows-console-mode=disable` | 禁用控制台 (GUI apps) |
| | `--windows-icon-from-ico` | 设置程序图标 (检测项目图标) |
| | `--output-filename=<name>` | 输出 exe 名称 |
| **PyQt5 系列** | `--plugin-enable=pyqt5` | PyQt5 支持 (必须项) |
| **串口功能** | `--include-package=serial` | 串口通信 |
| **Excel 功能** | `--include-package=openpyxl` | Excel 操作 |
| **唯一标识** | `--include-module=uuid` | UUID 生成 |
| **网络库** | `--include-package=requests` | 网络请求 |

### 3.2 动态参数生成引擎
```python
def build_nuitka_command(scan_results, project_info):
    """根据扫描结果动态生成 Nuitka 命令行字符串参数:
        scan_results: DependencyScanner 返回的结果字典
        project_info: 包含项目名称、路径等信息的字典
    返回:
        完整的命令行字符串
    """
    cmd_parts = []
    cmd_parts.append("--onefile")
    if scan_results.get("pyqt5"):
        cmd_parts.append("--plugin-enable=pyqt5")
    cmd_parts.append("--assume-yes-for-downloads")
    cmd_parts.append("--windows-console-mode=disable")
    third_party = scan_results.get("third_party", {})
    include_pkgs = []
    include_mods = []
    lib_map = {
        "serial": "include_packages",
        "openpyxl": "include_packages",
        "uuid": "include_modules",
        "pandas": "include_packages",
        "numpy": "include_packages",
    }
    for lib, is_present in third_party.items():
        if lib in lib_map:
            target = lib_map[lib]
            if target == "include_packages":
                include_pkgs.append(lib)
            elif target == "include_modules":
                include_mods.append(lib)
    for pkg in include_pkgs:
        cmd_parts.append(f"--include-package={pkg}")
    for mod in include_mods:
        cmd_parts.append(f"--include-module={mod}")
    if scan_results.get("icon_path"):
        cmd_parts.append(f"--windows-icon-from-ico={scan_results["icon_path"]}")
    project_name = project_info.get("name", "app")
    cmd_parts.append(f"--output-filename={project_name}.exe")
    src_path = project_info.get("src_path", "./main.py")
    cmd_parts.append(src_path)
    return "python -m nuitka " + " ".join(cmd_parts)
```

---

## 4. 通用脚本模板

### 4.1 Windows .bat 脚本模板 (万能版)
```
@echo off
title ApeLock 自动打包脚本
setlocal

rem === 项目配置区域 ===
set PROJECT_NAME=myapp
set SRC_FILE=./myproject.py
set LOGO_SEARCH_PATTERN="*.ico *.png"
set OUTPUT_DIR=./dist

rem === 自动扫描结果 (平台内部填入，用户不可随意修改) ===
set HAS_PYQT5=yes
set INCLUDE_SERIAL=yes
set INCLUDE_OPENPYXL=yes
set INCLUDE_UUID=yes

rem === Nuitka 打包命令 ===
echo 正在分析项目依赖并编译 ... %DATE% %TIME%
python -m nuitka ^
    --onefile ^
    --plugin-enable=pyqt5 %HAS_PYQT5% ^
    --assume-yes-for-downloads ^
    --windows-console-mode=disable ^
    %INCLUDE_SERIAL% %INCLUDE_OPENPYXL% %INCLUDE_UUID% ^
    --output-filename=%PROJECT_NAME%.exe %SRC_FILE%

rem === 结果反馈 ===
if errorlevel 0 (
    echo.
    echo ============================================
    echo ✅ 打包成功！
    echo.
    echo 输出文件: %OUTPUT_DIR%\%PROJECT_NAME%.exe
    echo 依赖文件夹: %OUTPUT_DIR%\%PROJECT_NAME%.dist
    echo.
    pause >nul
    exit /b 0
) else (
    echo.
    echo ============================================
    echo ❌ 打包失败！平台将显示具体错误类型
    echo.
    echo 故障排查指引：
    echo 1. 网络连接是否正常 (需下载编译组件)
    echo 2. 确认主程序入口文件: %SRC_FILE%
    echo 3. PyQt5 是否为核心依赖 (非 GUI 项目请联系技术支持)
    echo.
    pause >nul
    exit /b 1
)
```

### 4.2 Linux Shell 脚本模板
```
$ ApeLock 自动打包脚本 - Linux 版
用法: ./apepack.sh [项目目录]

PROJECT_DIR="${1:-./}"
PROJECT_NAME=$(basename "$PROJECT_DIR")
SRC_FILE="${PROJECT_DIR}/main.py"
OUTPUT_DIR="./dist"
LOGO_FILE=""

1. 自动寻找图标
LOGO_FILE=$(find "$PROJECT_DIR" -name "*.ico" -o -name "*.png" | head -1)

2. 执行打包
echo "=== ApeLock 打包开始 ==="
echo "项目: $PROJECT_NAME"
echo "源码: $SRC_FILE"

python3 -m nuitka \
    --mode=onefile \
    --plugin-enable=pyqt5 \
    --assume-yes-for-downloads \
    --disable-console \
    --output="$OUTPUT_DIR/$PROJECT_NAME" \
    "$SRC_FILE"

echo "=== 打包完成 ==="
echo "输出文件: $OUTPUT_DIR/$PROJECT_NAME"
```

---

## 5. 通用测试用例

### 5.1 测试场景定义
| 测试场景 | 项目类型 | 关键依赖 | 目标验证 |
|----------|----------|----------|----------|
| **场景 A: GUI应用** | PyQt5/ tkinter应用 | PyQt5, serial (可选) | GUI正常运行，无黑框 |
| **场景 B: 数据处理** | Excel/数据分析工具 | openpyxl, pandas, numpy | 功能计算正确 |
| **场景 C: 串口工具** | 硬件通信工具 | serial, struct (可选) | 串口连通、数据读写 |
| **场景 C': 串口工具(无GUI)** | 仅串口控制台 | serial (无 PyQt5) | 无黑框，纯控制台效果 |
| **场景 D: Web后端** | Flask/Django应用 | Flask/Django, requests | Web服务正常启动 |
| **场景 E: 多库混合** | 综合型应用 | PyQt5 + serial + openpyxl + numpy | 所有功能兼容 |

### 5.2 回归测试矩阵
| 测试轮次 | 代码变动 | 预期影响 | 自动化恢复 |
|----------|----------|----------|-----------|
| **轮次 1** | 初始提交 | 首次打包 | ✅ 平台自动扫描并生成脚本 |
| **轮次 2** | 新增 import pandas | 自动添加 --include-package=pandas | ✅ 平台检测并更新脚本 |
| **轮次 3** | 移除 import serial | 自动移除 --include-package=serial | ✅ 平台检测并精简脚本 |
| **轮次 4** | 界面从 PyQt5 改为 tkinter | 自动替换插件参数 | ✅ 平台自动适配 |

---

## 6. 错误处理策略

### 6.1 错误分级体系
| 错误级别 | 符号 | 说明 |
|----------|------|------|
| **🔴 致命** | FATAL | 编译根序失败，无输出 |
| **🟠 严重** | ERROR | 编译中断，部分输出 |
| **🟡 警告** | WARNING | 功能可能受影响，可忽略 |
| **ℹ️ 信息** | INFO | 过程性提示，无需行动 |

### 6.2 典型错误自动处理
| 错误类型 | 自动处理方案 | 备选方案 |
|----------|-------------|----------|
| **缺少图标文件** | 自动寻找项目根目录下的第一个 .ico/.ico/.ico/.png\n若找到：使用该图标\n若找到: 使用 Nuitka 默认图标 + 提示用户 | 用户手动提供图标路径 |
| **缺少 PyQt5 插件** | 自动在命令末尾追加 --plugin-enable=pyqt5\n若已有则不重复添加 | 若项目非 GUI，询问是否需要移除该参数 |
| **网络下载超时** | 自动重试 3 次\n若仍失败，提示用户手动安装 Visual C++ 运行时 | 提供手动安装向导链接 |
| **参数格式错误** | 自动将路径转换为 / 格式或使用双引号包裹\n若仍报错，调用内置验证例程 | 提供参数格式最佳实践指南 |
| **未检测到关键库** | 自动在参数末尾添加常见库的包含参数\n记录日志供用户确认 | 用户确认后手动添加缺失参数 |

### 6.3 用户友好错误提示文案
```
🔴 打包错误已捕获

错误类型: 图标文件未找到
错误码: ICON_NOT_FOUND
影响范围: 程序无自定义图标，将使用系统默认图标

💡 一键修复建议:
1. 确认您的项目是否有自定义图标文件 (.ico 或 .png)
2. 如果有，请将图标文件放置在项目根目录，平台将自动检测
3. 如果没有，点击 "使用默认图标" 继续打包
4. 如需自定义，请在平台设置中上传图标文件

[ 继续打包 ]  [ 取消打包 ]  [ 查看详细日志 ]
```

---

## 7. 使用流程全景图
```
1. 项目上传 - 用户将 Python 项目压缩包/目录拖拽至平台，或在平台中输入 GitHub/GitLab 项目地址
2. 自动依赖扫描 - 平台后端自动运行 DependencyScanner，检测 PyQt5/serial/openpyxl 等关键库，生成依赖报告并标记所需 Nuitka 参数
3. 一键脚本生成 - 平台自动生成 build_xxx.bat (Windows) / .sh (Linux)，脚本包含编译参数、依赖包含、图标路径等，用户可预览脚本内容，如需修改联系技术支持
4. 一键执行打包 - 用户点击 "开始打包" 按钮，平台调用 Nuitka 编译器，实时推送编译日志，进度条实时显示: 扫描→编码→链接→输出
5. 结果反馈 - 成功: 下载.exe文件 + 生成依赖文件夹；失败: 显示具体错误类型 + 一键修复建议；用户可选择: 立即重试 / 查看日志 / 报告问题
6. 后续行动 - 如需更新功能：将修改后的项目重新上传；如需批量打包: 使用平台的 CI/CD 功能；如有问题: 通过在线客服提交工单
```

---

## 8. 立即行动计划

### 8.1 第一阶段：算法原型验证 (1周)
- [ ] 完成 DependencyScanner 类的实现
- [ ] 在 OEC.py 项目上测试扫描准确率
- [ ] 生成第一版 build_oec.bat 脚本
- [ ] 验证脚本是否能成功打包出 OEC.exe

### 8.2 第二阶段：功能完善 (2周)
- [ ] 完善参数映射表 (覆盖 90% 常见项目)
- [ ] 编写错误处理策略与文案
- [ ] 编写测试用例集合 (TC-GUI-001 至 TC-SEC-008)
- [ ] 验证 TC-001 到 TC-008 所有测试用例

### 8.3 第三阶段：平台集成 (3周)
- [ ] 将算法集成至 ApeLock 后端
- [ ] 开通“一键打包”入口按钮
- [ ] 用户界面友好化展示 (步骤可视化)
- [ ] 开通在线反馈渠道

### 8.3 第三阶段：用户培训 (1周)
- [ ] 编写用户操作手册
- [ ] 录制操作视频教程
- [ ] 设置在线反馈渠道
- [ ] 正式对外发布零门槛打包功能

### 8.4 持续维护
- [ ] 每季度更新库映射表
- [ ] 根据 Nuitka 版本更新参数适配
- [ ] 收集用户反馈，持续优化算法
- [ ] 扩展支持 macOS 和 Linux 打包

---

## 9. 联系与支持
- 项目组邮箱：contact@apelock.platform.com
- 文档仓库：github.com/apelock/packaging-docs
- 问题反馈：issues.apelock.platform.com

---
文档完成于：2026-12-03