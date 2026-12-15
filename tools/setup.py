#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键初始化本地实验环境。

步骤：
  1. 检查 Python 版本（>= 3.10）与 cryptography 依赖；
  2. 若 data.json 不存在，从 data.example.json 复制一份并提醒填写；
  3. 生成/复用 CA 与服务器证书（tools/make_certs.py）；
  4. 生成 Apple 描述文件（tools/make_profile.py）；
  5. 构建页面 lan/index.html（tools/build_page.py）。

用法：
  python tools/setup.py [--renew-leaf] [--force-certs]

仅用于授权安全研究与测试。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAN_DIR = PROJECT_ROOT / "lan"
TOOLS_DIR = PROJECT_ROOT / "tools"
if str(LAN_DIR) not in sys.path:
    sys.path.insert(0, str(LAN_DIR))
import site_config  # noqa: E402

MIN_PYTHON = (3, 10)

# data.json 中用于生成页面内容的关键字段及其中文名称
KEY_FIELDS = [
    ("name", "姓名"),
    ("school", "学校"),
    ("level", "层次"),
    ("major", "专业"),
    ("enroll", "入学时间"),
    ("grad", "毕业时间"),
]


def log(message):
    print(message, flush=True)


def _field_is_empty(value):
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _run_tool(script_name, args):
    script_path = TOOLS_DIR / script_name
    if not script_path.is_file():
        log("[错误] 缺少工具脚本：%s" % script_path)
        return 1
    cmd = [sys.executable, str(script_path)] + [str(a) for a in args]
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    log("")
    log(">>> %s %s" % (script_name, " ".join(str(a) for a in args)))
    try:
        result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env)
    except OSError as exc:
        log("[错误] 无法运行 %s：%s" % (script_name, exc))
        return 1
    if result.returncode != 0:
        log("[错误] %s 执行失败（退出码 %d）。" % (script_name, result.returncode))
        return result.returncode or 1
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="初始化本地实验环境：证书、Apple 描述文件与页面（仅用于授权安全研究与测试）"
    )
    parser.add_argument("--renew-leaf", action="store_true", help="仅重新签发服务器证书（CA 不变）")
    parser.add_argument("--force-certs", action="store_true", help="重建 CA 并重签服务器证书（iPhone 需重装描述文件）")
    return parser


def main(argv=None):
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if os.name == "nt":
        # 避免 Windows 控制台代码页不是 UTF-8 时中文输出报错（尽力而为）
        for stream in (sys.stdout, sys.stderr):
            try:
                if hasattr(stream, "reconfigure"):
                    stream.reconfigure(errors="replace")
            except Exception:
                pass
    args = parser.parse_args(argv)

    if sys.version_info[:2] < MIN_PYTHON:
        log("[错误] 需要 Python %d.%d 或更高版本，当前为 %s。" % (
            MIN_PYTHON[0], MIN_PYTHON[1], sys.version.split()[0]))
        return 1

    try:
        import cryptography  # noqa: F401
    except ImportError:
        log("[错误] 缺少 cryptography 依赖。请先运行：python -m pip install -r requirements.txt")
        return 1

    data_path = PROJECT_ROOT / "data.json"
    example_path = PROJECT_ROOT / "data.example.json"
    template_path = LAN_DIR / "index.template.html"
    build_page_script = TOOLS_DIR / "build_page.py"

    if not build_page_script.is_file():
        log("[错误] 缺少构建脚本：%s" % build_page_script)
        log("        请确认仓库文件完整。")
        return 1
    if not template_path.is_file():
        log("[错误] 缺少页面模板：%s" % template_path)
        return 1
    if not example_path.is_file():
        log("[错误] 缺少示例数据文件：%s" % example_path)
        return 1

    copied_data = False
    if not data_path.is_file():
        try:
            shutil.copyfile(example_path, data_path)
        except OSError as exc:
            log("[错误] 无法创建 data.json：%s" % exc)
            return 1
        copied_data = True
        log("[初始化] 未找到 data.json，已从 data.example.json 复制一份：")
        log("         %s" % data_path)

    empty_fields = []
    try:
        data = json.loads(data_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        log("[错误] 无法读取或解析 data.json：%s" % exc)
        log("        请检查 JSON 格式（注意引号与逗号），修正后重新运行 python tools/setup.py。")
        return 1
    if not isinstance(data, dict):
        log("[错误] data.json 顶层必须是 JSON 对象（{ ... }）。")
        return 1
    for key, label in KEY_FIELDS:
        if _field_is_empty(data.get(key)):
            empty_fields.append("%s（%s）" % (key, label))

    cert_args = ["--out-dir", site_config.CERT_DIR, "--ca-name", site_config.CA_NAME]
    if args.force_certs:
        cert_args.append("--force")
    elif args.renew_leaf:
        cert_args.append("--force-leaf")

    code = _run_tool("make_certs.py", cert_args)
    if code:
        return code

    code = _run_tool("make_profile.py", [
        "--ca", site_config.CA_CERT_FILE,
        "--out", site_config.PROFILE_FILE,
        "--name", site_config.CA_NAME,
    ])
    if code:
        return code

    code = _run_tool("build_page.py", [
        "--data", data_path,
        "--template", template_path,
        "--out", site_config.INDEX_HTML,
        "--token-file", site_config.EDIT_TOKEN_FILE,
    ])
    if code:
        return code

    log("")
    if empty_fields:
        log("[提示] data.json 中以下字段仍为空：%s。" % "、".join(empty_fields))
        if copied_data:
            log("        已生成空模板页面；请填好 data.json 后重新运行：python tools/setup.py")
        else:
            log("        当前生成的是不完整页面；请填好这些字段后重新运行：python tools/setup.py")
    if args.force_certs:
        log("[提示] 已重建 CA：请在 iPhone 上删除旧描述文件，重新安装新的描述文件并重新信任根证书。")
    log("[完成] 初始化完成。下一步：")
    log("  Windows：以管理员身份运行 lan\\start.bat（或运行 python lan/webview_lan.py）")
    log("  macOS/Linux：sudo python lan/webview_lan.py")
    log("  iPhone 安装描述文件与信任根证书步骤见 docs/quickstart.md")
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\n已取消。", flush=True)
        exit_code = 130
    except Exception as exc:
        print("[错误] setup 失败：%s: %s" % (type(exc).__name__, exc), flush=True)
        exit_code = 1
    sys.exit(exit_code)
