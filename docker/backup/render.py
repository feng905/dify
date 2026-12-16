#!/usr/bin/env python3
"""把线上环境参数渲染进 Dify 工作流 DSL，生成可直接导入的 yml。

只改写参数文件里明确给出的值；没写或写 null 的项保持 DSL 原值。
输出与 Dify 自身导出使用同一种序列化方式（yaml.dump(data, allow_unicode=True)），
所以未改动的部分与原导出文件逐字节一致。

用法:
    python3 render.py --params params.prod.yaml --out workflow/aaa-lark-bot.prod.yml
    python3 render.py --params params.prod.yaml --dsl workflow/aaa-lark-bot.yml --out xxx.yml

依赖: Python 3.8+ 与 PyYAML (pip install pyyaml)。
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

import yaml

KB_SEARCH_TOOL = "public_search"
LARK_OPEN_ID_PREFIX = "ou_"


class RenderError(Exception):
    """参数不合法或与 DSL 结构不符；携带可直接展示给操作者的说明。"""


def _as_int(value: Any, label: str) -> int:
    """把参数值转成正整数；非整数或非正数时抛 RenderError。"""
    if isinstance(value, bool):
        raise RenderError(f"{label} 必须是正整数，当前为布尔值 {value!r}")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as caught:
        raise RenderError(f"{label} 必须是正整数，当前为 {value!r}") from caught
    if number <= 0:
        raise RenderError(f"{label} 必须是正整数，当前为 {number}")
    return number


def _validate_catalog(raw: Any) -> list[dict[str, Any]]:
    """校验 product_catalog：必须是 [{id: 正整数, name: 非空字符串, ...}] 且 id 不重复。"""
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as caught:
        raise RenderError(f"product_catalog 不是合法 JSON: {caught}") from caught
    if not isinstance(items, list) or not items:
        raise RenderError("product_catalog 必须是非空 JSON 数组，例如 [{\"id\": 12, \"name\": \"AI系统\", \"keywords\": [...]}]")
    seen: set[int] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise RenderError(f"product_catalog 第 {index + 1} 项不是对象")
        product_id = _as_int(item.get("id"), f"product_catalog[{index}].id")
        name = str(item.get("name") or "").strip()
        if not name:
            raise RenderError(f"product_catalog[{index}].name 不能为空")
        if product_id in seen:
            raise RenderError(f"product_catalog 中产品 id 重复: {product_id}")
        seen.add(product_id)
    return items


def _coerce(value: Any, value_type: str, name: str) -> Any:
    """按 DSL 中该环境变量声明的类型转换参数值。"""
    if value_type == "integer":
        return _as_int(value, name)
    if value_type == "number":
        try:
            return float(value)
        except (TypeError, ValueError) as caught:
            raise RenderError(f"{name} 必须是数字，当前为 {value!r}") from caught
    return str(value)


def apply_params(dsl: dict[str, Any], params: dict[str, Any]) -> list[str]:
    """把 params 写入 dsl（原地修改），返回变更说明列表。

    前置条件：dsl 是 Dify 导出的应用 DSL；params 是参数文件解析后的映射。
    后置条件：所有参数通过校验时才原地修改 dsl 并返回变更说明；
    任一校验失败都抛 RenderError，且 dsl 保持调用前的内容不变。
    """
    changes: list[str] = []

    # 应用名同样延迟到"校验全部通过"之后再写入，保证失败时 dify 原样不动
    new_app_name = ""
    app_name = params.get("app_name")
    if app_name is not None and str(app_name).strip():
        new_app_name = str(app_name).strip()

    env_vars = dsl["workflow"]["environment_variables"]
    by_name = {v["name"]: v for v in env_vars}
    pending_env: dict[str, Any] = {}
    for name, value in (params.get("environment_variables") or {}).items():
        if value is None:
            continue  # null / 未填写 = 保持原值
        if name not in by_name:
            raise RenderError(f"DSL 中不存在环境变量 {name!r}，可用的是: {', '.join(sorted(by_name))}")
        pending_env[name] = value

    rendered: dict[str, Any] = {}
    for name, value in pending_env.items():
        # list/dict 形式的值留给下面的 JSON 语义校验处理，不能直接 str()
        if isinstance(value, (list, dict)):
            rendered[name] = value
        else:
            rendered[name] = _coerce(value, by_name[name]["value_type"], name)

    # 先做完全部校验，再写入 dsl。product_catalog 既可写成 JSON 字符串，也可直接写成 YAML 列表。
    if "product_catalog" in rendered:
        raw_catalog = rendered["product_catalog"]
        catalog = _validate_catalog(raw_catalog)
        if not isinstance(raw_catalog, str):
            rendered["product_catalog"] = json.dumps(catalog, ensure_ascii=False)
    else:
        catalog = _validate_catalog(by_name["product_catalog"]["value"])
    default_id = rendered.get("default_product_id", by_name["default_product_id"]["value"])
    default_id = _as_int(default_id, "default_product_id")
    if default_id not in {item["id"] for item in catalog}:
        changes.append(f"提示: default_product_id={default_id} 不在 product_catalog 的 id 列表中（仅作兜底，可接受）")

    open_id = str(rendered.get("bot_open_id", "")).strip()
    if open_id and not open_id.startswith(LARK_OPEN_ID_PREFIX):
        raise RenderError(f"bot_open_id 应以 {LARK_OPEN_ID_PREFIX} 开头（Lark open_id 格式），当前为 {open_id!r}")

    kb_provider_id = params.get("kb_tool_provider_id")
    kb_node = None
    if kb_provider_id is not None and str(kb_provider_id).strip():
        kb_provider_id = str(kb_provider_id).strip()
        try:
            uuid.UUID(kb_provider_id)
        except ValueError as caught:
            raise RenderError(f"kb_tool_provider_id 不是合法 UUID: {kb_provider_id!r}") from caught
        matches = [
            node
            for node in dsl["workflow"]["graph"]["nodes"]
            if node.get("data", {}).get("type") == "tool"
            and node["data"].get("provider_type") == "api"
            and node["data"].get("tool_name") == KB_SEARCH_TOOL
        ]
        if len(matches) != 1:
            raise RenderError(f"DSL 中应恰好有 1 个调用 {KB_SEARCH_TOOL} 的 API 工具节点，实际找到 {len(matches)} 个")
        kb_node = matches[0]

    # ---- 校验全部通过，开始写入 ----
    if new_app_name and dsl["app"].get("name") != new_app_name:
        changes.append(f"应用名称: {dsl['app'].get('name')!r} -> {new_app_name!r}")
        dsl["app"]["name"] = new_app_name
    for name, value in rendered.items():
        target = by_name[name]
        if target["value"] != value:
            changes.append(f"环境变量 {name}: {target['value']!r} -> {value!r}")
            target["value"] = value
    if kb_node is not None and kb_node["data"].get("provider_id") != kb_provider_id:
        changes.append(
            f"节点「{kb_node['data'].get('title')}」provider_id: {kb_node['data'].get('provider_id')} -> {kb_provider_id}"
        )
        kb_node["data"]["provider_id"] = kb_provider_id
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把部署参数渲染进 Dify 工作流 DSL")
    parser.add_argument("--params", required=True, help="参数文件 (yaml)")
    parser.add_argument("--dsl", default=str(Path(__file__).resolve().parent / "workflow" / "aaa-lark-bot.yml"))
    parser.add_argument("--out", required=True, help="输出的 DSL 文件 (yml)")
    args = parser.parse_args(argv)

    dsl_path, out_path = Path(args.dsl), Path(args.out)
    if not dsl_path.is_file():
        print(f"[错误] 找不到 DSL 文件: {dsl_path}", file=sys.stderr)
        return 2
    if out_path.exists() and out_path.resolve() == dsl_path.resolve():
        print("[错误] --out 不能与原始导出文件相同，请保留原始导出不动", file=sys.stderr)
        return 2

    with dsl_path.open(encoding="utf-8") as handle:
        dsl = yaml.safe_load(handle)
    with open(args.params, encoding="utf-8") as handle:
        params = yaml.safe_load(handle) or {}
    if not isinstance(params, dict):
        print("[错误] 参数文件顶层必须是键值对", file=sys.stderr)
        return 2

    try:
        changes = apply_params(dsl, params)
    except RenderError as caught:
        print(f"[错误] {caught}", file=sys.stderr)
        return 2

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(yaml.safe_dump(dsl, allow_unicode=True), encoding="utf-8")

    print(f"已生成: {out_path}")
    if changes:
        print("变更:")
        for line in changes:
            print(f"  - {line}")
    else:
        print("没有任何改动（参数文件里全是空值）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
