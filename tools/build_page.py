#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 data.json 与演示模板生成学生认证演示页面 lan/index.html。

用法：
    python tools/build_page.py [--data data.json] [--template lan/index.template.html]
                               [--out lan/index.html] [--token-file lan/.edit_token]
                               [--token HEX]

说明：
- 只依赖 Python 标准库（3.10+）。
- 生成页面含演示数据，请勿将生成文件提交到版本库。
- 构建输出只打印字段的“已填/未填”，不会打印字段值。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from pathlib import Path

EDIT_URL_TEMPLATE = "https://verify.example.test/?k={token}"
DATA_PLACEHOLDER = "__DATA_JSON__"
TOKEN_PLACEHOLDER = "__EDIT_TOKEN__"
TOKEN_RE = re.compile(r"[0-9a-fA-F]{8,128}")

# 字段顺序与 data.example.json 一致；所有字段都必须是字符串。
DEFAULTS = {
    "name": "",
    "sex": "男",
    "school": "",
    "level": "本科",
    "form": "全日制",
    "major": "",
    "nation": "中国",
    "years": "4",
    "cat": "本科项目",
    "branch": "",
    "dept": "",
    "class": "",
    "sid": "",
    "enroll": "",
    "grad": "",
    "status": "在读（已注册）",
    "leave": "",
    "code": "",
    "photo1": "",
    "photo2": "",
}


class BuildError(Exception):
    """构建失败：面向用户的中文错误信息。"""


def load_data(path: Path) -> dict[str, str]:
    """读取并校验 data.json，缺失字段用默认值补齐。"""
    if not path.is_file():
        raise BuildError(
            f"数据文件不存在：{path}（可先复制 data.example.json 为 data.json 再填写）"
        )
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise BuildError(f"无法读取数据文件 {path}：{exc}") from exc
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BuildError(
            f"数据文件不是合法 JSON：{path}（第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}）"
        ) from exc
    if not isinstance(obj, dict):
        raise BuildError(f"数据文件顶层必须是 JSON 对象：{path}")

    merged: dict[str, str] = dict(DEFAULTS)
    unknown: list[str] = []
    for key, value in obj.items():
        if key not in DEFAULTS:
            unknown.append(str(key))
            continue
        if not isinstance(value, str):
            raise BuildError(
                f"字段 {key!r} 的类型应为字符串，实际为 {type(value).__name__}"
            )
        merged[key] = value
    if unknown:
        print("提示：忽略未知字段：" + ", ".join(sorted(unknown)), file=sys.stderr)
    return merged


def read_template(path: Path) -> str:
    """读取模板并确认两个占位符都存在。"""
    if not path.is_file():
        raise BuildError(f"模板文件不存在：{path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise BuildError(f"无法读取模板文件 {path}：{exc}") from exc
    for placeholder in (DATA_PLACEHOLDER, TOKEN_PLACEHOLDER):
        if placeholder not in text:
            raise BuildError(f"模板缺少占位符 {placeholder}：{path}")
    return text


def dumps_for_script(data: dict[str, str]) -> str:
    """序列化为可安全嵌入 <script> 的 JSON 字面量。

    - ensure_ascii=False 保留中文；
    - 转义 < > & 及 U+2028/U+2029，避免数据值闭合 </script> 或破坏 JS 字符串。
    """
    text = json.dumps(data, ensure_ascii=False)
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def resolve_token(explicit: str | None, token_file: Path) -> tuple[str, bool]:
    """返回 (token, 是否本次新生成)。优先级：--token > token 文件 > 新生成。"""
    if explicit is not None:
        token = explicit.strip()
        if not TOKEN_RE.fullmatch(token):
            raise BuildError("--token 必须是 8~128 位十六进制字符串（0-9、a-f）")
        return token, False

    if token_file.is_file():
        try:
            stored = token_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise BuildError(f"无法读取 token 文件 {token_file}：{exc}") from exc
        if stored:
            if not TOKEN_RE.fullmatch(stored):
                raise BuildError(
                    f"token 文件 {token_file} 的内容不是合法十六进制 token；"
                    "请修正或删除该文件后重试"
                )
            return stored, False

    return secrets.token_hex(8), True


def store_token_file(token_file: Path, token: str) -> None:
    """写入 token 文件（父目录自动创建），并尽力 chmod 600。"""
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(token + "\n", encoding="utf-8", newline="\n")
    except OSError as exc:
        raise BuildError(f"无法写入 token 文件 {token_file}：{exc}") from exc
    try:
        os.chmod(token_file, 0o600)
    except OSError:
        pass  # Windows 上 chmod 可能无效，忽略


def build_html(template_text: str, data: dict[str, str], token: str) -> str:
    """替换占位符并检查残留。"""
    # 先替换 token，避免数据值里的 "__EDIT_TOKEN__" 被误替换成 token。
    html = template_text.replace(TOKEN_PLACEHOLDER, token)
    html = html.replace(DATA_PLACEHOLDER, dumps_for_script(data))
    for placeholder in (DATA_PLACEHOLDER, TOKEN_PLACEHOLDER):
        if placeholder in html:
            raise BuildError(
                f"构建结果中仍残留占位符 {placeholder}（数据值可能包含占位符文本），已中止"
            )
    return html


def write_output(path: Path, html: str) -> None:
    """创建父目录并原子写入输出页面。"""
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(html, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    except OSError as exc:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise BuildError(f"无法写入输出文件 {path}：{exc}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="由 data.json 与演示模板生成学生认证演示页面（请勿将生成文件提交到版本库）。"
    )
    parser.add_argument("--data", default="data.json", help="数据 JSON 文件（默认 data.json）")
    parser.add_argument(
        "--template",
        default="lan/index.template.html",
        help="页面模板（默认 lan/index.template.html）",
    )
    parser.add_argument("--out", default="lan/index.html", help="输出页面（默认 lan/index.html）")
    parser.add_argument(
        "--token-file",
        default="lan/.edit_token",
        help="编辑 token 文件（默认 lan/.edit_token）",
    )
    parser.add_argument(
        "--token",
        default=None,
        metavar="HEX",
        help="显式指定编辑 token（8~128 位十六进制；指定时不读写 token 文件）",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    data_path = Path(args.data)
    template_path = Path(args.template)
    out_path = Path(args.out)
    token_file = Path(args.token_file)

    data = load_data(data_path)
    template_text = read_template(template_path)
    token, generated = resolve_token(args.token, token_file)
    html = build_html(template_text, data, token)

    if generated:
        store_token_file(token_file, token)
    write_output(out_path, html)

    name_state = "已填" if data["name"].strip() else "未填"
    school_state = "已填" if data["school"].strip() else "未填"
    print(f"输出文件：{out_path.resolve()}")
    print(f"姓名：{name_state}")
    print(f"学校：{school_state}")
    print(f"编辑 URL：{EDIT_URL_TEMPLATE.format(token=token)}")
    if generated:
        print(f"token 文件：{token_file.resolve()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except BuildError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
