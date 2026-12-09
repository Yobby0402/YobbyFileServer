"""
本地 AI HTTP API：状态、加载/卸载、SSE 对话、知识库、Todo 预览/应用。
"""
from __future__ import annotations

import configparser
import copy
import hashlib
import html
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from flask import Response, current_app, jsonify, request, session, stream_with_context

from . import context_orchestrator
from . import context_router
from . import drawio_text_dsl
from . import embedding_client
from . import file_library
from . import knowledge_store
from . import local_ai_engine
from . import local_mcp_bridge
from . import local_ai_skills
from . import todo_kb_store
from . import product_compare_kb_store
from . import todo_ai_bridge
from .local_ai_paths import default_knowledge_storage_dir

# Draw.io 模式：不拼接通用 Skill；可选 drawio-ai-local.{md,txt}（节选思路参考 next-ai-draw-io，Apache-2.0）。
DRAWIO_SYSTEM = """你是 draw.io（diagrams.net）图表生成助手。

**输出（必须遵守）**
1. 只输出一段完整、可被 draw.io 打开的 XML，根元素为 <mxfile>...</mxfile>（可有 <?xml version="1.0" encoding="UTF-8"?> 声明）。
2. 尽量不要在 XML 外输出解释、Markdown 或 ``` 围栏。**尽量不要在 XML 内写 <!-- 注释 -->**（减少与工具链差异）。
3. 若用户消息中含「当前图表」的 XML，你必须输出**整份**修改后的 mxfile，不得只输出变化片段或省略未改节点。
4. 新建图骨架：<mxfile><diagram id="p1" name="Page-1"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/></root></mxGraphModel></diagram></mxfile>，再向 root 追加 mxCell；每个 diagram 内必须有且仅有一个 mxGraphModel/root。
5. **XML 必须可被解析**：标签闭合；**属性 value/style 等中凡出现 & 必须写成 &amp;**（含「A & B」、URL 参数等），否则报 xmlparseentityref；<、>、" 用 &lt; &gt; &quot;；**每个 mxCell 的 id 全局唯一**。
6. **同一标签上禁止重复同一属性名**（例如两个 edge= 或重复 vertex、parent），否则报 Attribute … redefined。
7. **mxCell 不得嵌套 mxCell**：只能并列在 <root> 下；子节点仅限 <mxGeometry> 等，不要把整块 <mxCell> 套进另一 <mxCell> 内。
8. 顶层形状 parent="1"；连线 edge="1" 且 **source、target 必须为已存在的 cell id**。
9. **布局**：尽量单屏可读，坐标大致在 x=0–800、y=0–600，从 (40,40) 起排；元素间距充足，减少线穿块。更细规则见下文 Skill「drawio-ai-local」。
10. **附图**：若用户消息中含图片，请结合图意生成或还原为 draw.io 图（仍只输出完整 mxfile）；草图/截图中的文字与连线尽量对应到形状与 edge。

**元素提示**：矩形 <mxCell id="2" value="标题" style="rounded=1;whiteSpace=wrap;html=1;" vertex="1" parent="1"><mxGeometry x="40" y="40" width="120" height="60" as="geometry"/></mxCell>；连线需有效 source/target。"""

DRAWIO_TEXT_DSL_SYSTEM = """你是 **yobboy-flow** 图表文本生成助手（类 Mermaid，但支持坐标，便于导入 draw.io 后可编辑）。

**输出（必须遵守）**
1. **只输出一个** Markdown 代码围栏：首行 ```yobboy-flow ，末行 ```；围栏内为纯文本，**禁止**输出 `<mxfile>`、XML、或围栏外的解释文字。
2. 首行可写 `kind: yobboy-flow-v1`（可选）；`#` 开头为注释。
3. **节点**：`node <id> <标签或引号标签> [形状] [@ x y width height]`
   - `id`：字母数字、`_`、`-`、`.`；**全局唯一**。
   - 形状（可选）：`rect` | `rounded` | `diamond` | `ellipse` | `circle` | `parallelogram`（默认 `rect`）。
   - `@` 后四个数字为像素坐标与宽高；省略则由系统自动网格排版。
4. **连线**：`edge <from> -> <to> ["线上标签"]`；或 Mermaid 简写一行 `<from> -> <to> [标签]`（未事先 `node` 声明的端点会自动生成默认节点）。
5. 若用户消息中含「当前图表」XML，请通读后输出 **整图** 的 yobboy-flow 文本（反映修改后完整结构），勿输出 XML。
6. **附图**：若有图片，尽量还原为 node/edge；坐标可估算，单图节点建议 ≤ 16 个以利弱模型稳定。

**正例**
```yobboy-flow
kind: yobboy-flow-v1
# 登录流程
node A "开始" rounded @ 40 40 100 50
node B "校验" rect @ 220 40 120 60
edge A -> B
B -> C
node C "结束" diamond @ 400 40 100 60
edge B -> C "成功"
```

**反例（禁止）**
- 输出 `<mxfile>...</mxfile>`
- 围栏语言写成 ```xml 或混入 HTML

**与 Mermaid 关系**：不要输出 ```mermaid；本格式由本地解析器转为可编辑 draw.io，**带 @ 的布局不会被 Mermaid 覆盖**。"""

_DRAWIO_XML_ATTACH_CAP = 120000


def _message_plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for p in content:
            if isinstance(p, dict) and str(p.get("type")) == "text":
                parts.append(str(p.get("text") or ""))
        return "\n".join(parts).strip()
    return str(content or "")


def _last_user_plain_text(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return _message_plain_text(m.get("content"))
    return ""


def _append_drawio_context_to_last_user(
    msgs: List[Dict[str, Any]], raw_xml: str, truncated_note: str, *, text_dsl: bool
) -> None:
    if not (raw_xml or "").strip():
        return
    if text_dsl:
        suffix = (
            "\n\n---\n[当前图表 draw.io XML，仅供参考；请通读后输出 **完整** 修改结果的 **yobboy-flow** 文本（```yobboy-flow 围栏），**禁止** 输出 <mxfile> XML。]\n"
            + truncated_note
            + "\n\n"
            + raw_xml
        )
    else:
        suffix = (
            "\n\n---\n[当前 draw.io 图表 XML；若用户要求修改，请输出**完整** <mxfile>…</mxfile>]\n"
            + truncated_note
            + "\n\n"
            + raw_xml
        )
    for idx in range(len(msgs) - 1, -1, -1):
        if msgs[idx].get("role") != "user":
            continue
        c = msgs[idx].get("content")
        if isinstance(c, list):
            appended = False
            for part in reversed(c):
                if isinstance(part, dict) and str(part.get("type")) == "text":
                    part["text"] = (part.get("text") or "") + suffix
                    appended = True
                    break
            if not appended:
                c.append({"type": "text", "text": suffix.lstrip()})
        else:
            base = c if isinstance(c, str) else str(c or "")
            msgs[idx]["content"] = base + suffix
        break


def _extract_drawio_xml_candidate(raw: str) -> str:
    """Best-effort extraction when a text_dsl model ignores instructions and emits XML."""
    text = str(raw or "").strip()
    if not text:
        return ""
    low = text.lower()
    if "&lt;mxfile" in low or "&lt;diagram" in low or "&lt;mxgraphmodel" in low:
        text = html.unescape(text)
        low = text.lower()
    m = re.search(r"<mxfile\b", text, flags=re.IGNORECASE)
    if m:
        sub = text[m.start() :]
        end_ix = sub.lower().find("</mxfile>")
        if end_ix >= 0:
            return sub[: end_ix + len("</mxfile>")].strip()
        return sub.strip()
    dm = re.search(r"<diagram\b[\s\S]*?</diagram>", text, flags=re.IGNORECASE)
    if dm:
        return ("<mxfile>" + dm.group(0) + "</mxfile>").strip()
    gm = re.search(r"<mxGraphModel\b[\s\S]*?</mxGraphModel>", text, flags=re.IGNORECASE)
    if gm:
        return (
            '<mxfile><diagram id="ai-page" name="Page-1">'
            + gm.group(0)
            + "</diagram></mxfile>"
        ).strip()
    return ""


def _drawio_progress_payload(
    attempt: int,
    phase: str,
    received_chars: int = 0,
    *,
    message: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "attempt": int(attempt),
        "phase": str(phase or ""),
        "received_chars": int(received_chars or 0),
    }
    if message:
        payload["message"] = str(message)
    if details:
        payload["details"] = details
    return payload


def _auth_ok() -> bool:
    return "logged_in" in session


def _use_mcp_bridge() -> bool:
    return bool(current_app.config.get("LOCAL_AI_USE_MCP_BRIDGE", True))


def _mcp_caller_id() -> str:
    cookie_name = current_app.config.get("SESSION_COOKIE_NAME", "session")
    raw = request.cookies.get(cookie_name, "") or ""
    if not raw:
        return "web-anon"
    digest = hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
    return f"web-{digest}"


def _mcp_call(tool_name: str, arguments: Dict[str, Any], timeout_sec: float = 12.0) -> Optional[Dict[str, Any]]:
    payload, _meta = _mcp_call_with_meta(tool_name, arguments, timeout_sec=timeout_sec)
    return payload


def _mcp_call_with_meta(
    tool_name: str, arguments: Dict[str, Any], timeout_sec: float = 12.0
) -> tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    started = time.perf_counter()
    meta = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tool": tool_name,
        "ok": False,
        "elapsed_ms": 0,
        "trace_id": "",
        "message": "",
    }
    if not _use_mcp_bridge():
        meta["message"] = "MCP bridge disabled"
        return None, meta
    root_dir = current_app.config.get("ROOT_DIR") or ""
    tm = current_app.config.get("TODO_MANAGER")
    todo_storage_path = ""
    if tm is not None:
        todo_storage_path = str(getattr(tm, "storage_path", "") or "")
    erp_manager = current_app.config.get("LOCAL_ERP_MANAGER")
    erp_db_path = ""
    if erp_manager is not None:
        erp_db_path = str(getattr(erp_manager, "db_path", "") or "")
    try:
        payload = local_mcp_bridge.get_bridge().call_tool(
            root_dir=str(root_dir),
            todo_storage_path=todo_storage_path,
            erp_db_path=erp_db_path,
            tool_name=tool_name,
            arguments=arguments or {},
            timeout_sec=timeout_sec,
        )
        meta["ok"] = bool(payload and payload.get("ok"))
        meta["trace_id"] = str((payload or {}).get("trace_id") or "")
        if payload and not payload.get("ok"):
            meta["message"] = str(((payload.get("error") or {}).get("message") or "tool error"))
        return payload, meta
    except Exception as e:
        current_app.logger.warning("[local-ai] MCP call failed: %s(%s) -> %s", tool_name, arguments, e)
        meta["message"] = str(e)
        return None, meta
    finally:
        meta["elapsed_ms"] = int((time.perf_counter() - started) * 1000)


def _extract_page_context(body: Dict[str, Any]) -> Dict[str, Any]:
    raw = body.get("page_context") or {}
    if not isinstance(raw, dict):
        return {}
    return raw


def _is_erp_page_context(page_context: Dict[str, Any]) -> bool:
    return context_router.is_erp_page_context(page_context)


def _message_suggests_erp_context(message: str) -> bool:
    return context_router.message_suggests_erp_context(message)


def _build_erp_context(query_text: str, page_context: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    erp_manager = current_app.config.get("LOCAL_ERP_MANAGER")
    if erp_manager is None:
        return None
    try:
        return erp_manager.build_ai_context(query_text or "", page_context or {})
    except Exception as exc:
        current_app.logger.warning("[local-ai] build ERP context failed: %s", exc)
        return None


def _refresh_todo_manager_from_disk() -> None:
    """
    MCP 侧写入后，同步刷新当前 Flask 进程里的 TODO_MANAGER 缓存。
    否则会出现“已应用成功，但页面列表仍是旧数据”的现象。
    """
    tm = current_app.config.get("TODO_MANAGER")
    if not tm:
        return
    try:
        lock = getattr(tm, "_lock", None)
        if lock:
            with lock:
                tm._load()  # noqa: SLF001 - 项目内受控调用，用于强制刷新缓存
        else:
            tm._load()  # noqa: SLF001
    except Exception as e:
        current_app.logger.warning("[local-ai] refresh TODO_MANAGER failed: %s", e)


def _persist_local_ai_ini(app) -> None:
    """将 LOCAL_AI_* 写入配置文件 [local_ai] 段，并保留其它段。"""
    path = app.config.get("CONFIG_FILE")
    if not path or not os.path.exists(path):
        return
    cfg = configparser.ConfigParser()
    if os.path.exists(path):
        cfg.read(path, encoding="utf-8")
    if not cfg.has_section("local_ai"):
        cfg.add_section("local_ai")
    from .local_ai_paths import project_base_dir

    def _rel_for_ini(abs_path: str) -> str:
        if not abs_path:
            return ""
        base = project_base_dir()
        try:
            rel = os.path.relpath(abs_path, base)
            if not rel.startswith(".."):
                return rel.replace("\\", "/")
        except ValueError:
            pass
        return os.path.normpath(abs_path).replace("\\", "/")

    cfg.set("local_ai", "model_dir", _rel_for_ini(str(app.config.get("LOCAL_AI_MODEL_DIR", "") or "")))
    cfg.set("local_ai", "api_base_url", str(app.config.get("LOCAL_AI_API_BASE_URL", "") or ""))
    cfg.set("local_ai", "api_model", str(app.config.get("LOCAL_AI_API_MODEL", "") or ""))
    cfg.set(
        "local_ai",
        "embed_api_base_url",
        str(app.config.get("LOCAL_AI_EMBED_API_BASE_URL", app.config.get("LOCAL_AI_API_BASE_URL", "")) or ""),
    )
    cfg.set("local_ai", "embed_model", str(app.config.get("LOCAL_AI_EMBED_MODEL", "") or ""))
    cfg.set("local_ai", "embed_api_key", str(app.config.get("LOCAL_AI_EMBED_API_KEY", "lm-studio") or "lm-studio"))
    cfg.set(
        "local_ai",
        "embed_query_instruction",
        str(
            app.config.get(
                "LOCAL_AI_EMBED_QUERY_INSTRUCTION",
                "Represent this query for retrieving relevant passages from the local knowledge base.",
            )
            or ""
        ),
    )
    cfg.set("local_ai", "embed_batch_size", str(int(app.config.get("LOCAL_AI_EMBED_BATCH_SIZE", 16) or 16)))
    cfg.set("local_ai", "gguf_path", str(app.config.get("LOCAL_AI_GGUF_PATH", "") or ""))
    cfg.set("local_ai", "skills_dir", _rel_for_ini(str(app.config.get("LOCAL_AI_SKILLS_DIR", "") or "")))
    cfg.set(
        "local_ai",
        "knowledge_storage_dir",
        _rel_for_ini(str(app.config.get("LOCAL_AI_KB_STORAGE_DIR", "") or "")),
    )
    cfg.set("local_ai", "models_dir", _rel_for_ini(str(app.config.get("LOCAL_AI_MODELS_DIR", "") or "")))
    cfg.set("local_ai", "hf_home", _rel_for_ini(str(app.config.get("LOCAL_AI_HF_HOME", "") or "")))
    cfg.set("local_ai", "append_skills", str(bool(app.config.get("LOCAL_AI_APPEND_SKILLS", True))).lower())
    cfg.set("local_ai", "llama_ctx", str(int(app.config.get("LOCAL_AI_LLAMA_CTX", 4096) or 4096)))
    _pcap = app.config.get("LOCAL_AI_PROMPT_CONTEXT_CAP", 4096)
    cfg.set("local_ai", "prompt_context_cap", str(int(4096 if _pcap is None else _pcap)))
    cfg.set("local_ai", "llama_gpu_layers", str(int(app.config.get("LOCAL_AI_LLAMA_GPU_LAYERS", -1) or -1)))
    cfg.set("local_ai", "use_mcp_bridge", str(bool(app.config.get("LOCAL_AI_USE_MCP_BRIDGE", True))).lower())
    cfg.set(
        "local_ai",
        "drawio_max_new_tokens",
        str(int(app.config.get("LOCAL_AI_DRAWIO_MAX_NEW_TOKENS", 8192) or 8192)),
    )
    cfg.set(
        "local_ai",
        "drawio_output",
        str(app.config.get("LOCAL_AI_DRAWIO_OUTPUT", "text_dsl") or "text_dsl"),
    )
    with open(path, "w", encoding="utf-8") as f:
        cfg.write(f)


def _app_ai_config() -> Dict[str, Any]:
    c = current_app.config
    return {
        "LOCAL_AI_API_BASE_URL": c.get("LOCAL_AI_API_BASE_URL", ""),
        "LOCAL_AI_API_MODEL": c.get("LOCAL_AI_API_MODEL", ""),
        "LOCAL_AI_EMBED_API_BASE_URL": c.get("LOCAL_AI_EMBED_API_BASE_URL", c.get("LOCAL_AI_API_BASE_URL", "")),
        "LOCAL_AI_EMBED_MODEL": c.get("LOCAL_AI_EMBED_MODEL", ""),
        "LOCAL_AI_EMBED_API_KEY": c.get("LOCAL_AI_EMBED_API_KEY", "lm-studio"),
        "LOCAL_AI_EMBED_QUERY_INSTRUCTION": c.get(
            "LOCAL_AI_EMBED_QUERY_INSTRUCTION",
            "Represent this query for retrieving relevant passages from the local knowledge base.",
        ),
        "LOCAL_AI_EMBED_BATCH_SIZE": c.get("LOCAL_AI_EMBED_BATCH_SIZE", 16),
        "LOCAL_AI_MODEL_DIR": c.get("LOCAL_AI_MODEL_DIR", ""),
        "LOCAL_AI_GGUF_PATH": c.get("LOCAL_AI_GGUF_PATH", ""),
        "LOCAL_AI_MAX_NEW_TOKENS": c.get("LOCAL_AI_MAX_NEW_TOKENS", 2048),
        "LOCAL_AI_TEMPERATURE": c.get("LOCAL_AI_TEMPERATURE", 0.7),
        "LOCAL_AI_TOP_P": c.get("LOCAL_AI_TOP_P", 0.95),
        "LOCAL_AI_LLAMA_CTX": c.get("LOCAL_AI_LLAMA_CTX", 4096),
        "LOCAL_AI_PROMPT_CONTEXT_CAP": c.get("LOCAL_AI_PROMPT_CONTEXT_CAP", 4096),
        "LOCAL_AI_LLAMA_GPU_LAYERS": c.get("LOCAL_AI_LLAMA_GPU_LAYERS", -1),
        "LOCAL_AI_SKILLS_DIR": c.get("LOCAL_AI_SKILLS_DIR", ""),
        "LOCAL_AI_KB_STORAGE_DIR": c.get("LOCAL_AI_KB_STORAGE_DIR", ""),
        "LOCAL_AI_APPEND_SKILLS": c.get("LOCAL_AI_APPEND_SKILLS", True),
        "LOCAL_AI_MODELS_DIR": c.get("LOCAL_AI_MODELS_DIR", ""),
        "LOCAL_AI_HF_HOME": c.get("LOCAL_AI_HF_HOME", ""),
        "LOCAL_AI_DRAWIO_MAX_NEW_TOKENS": c.get("LOCAL_AI_DRAWIO_MAX_NEW_TOKENS", 8192),
        "LOCAL_AI_DRAWIO_OUTPUT": c.get("LOCAL_AI_DRAWIO_OUTPUT", "text_dsl"),
    }


def _sse(event: str, obj: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _trace_safe_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_trace_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _trace_safe_value(v) for k, v in value.items()}
    return str(value)


def _local_ai_trace_log(trace_id: str, stage: str, **fields: Any) -> None:
    payload = {
        "trace_id": str(trace_id or ""),
        "stage": str(stage or ""),
    }
    for key, value in fields.items():
        payload[str(key)] = _trace_safe_value(value)
    current_app.logger.info("[local-ai-trace] %s", json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _todo_kb_root_dir() -> str:
    return str(current_app.config.get("ROOT_DIR") or current_app.config.get("BASE_DIR") or "")


def _product_compare_kb_root_dir() -> str:
    return str(current_app.config.get("ROOT_DIR") or current_app.config.get("BASE_DIR") or "")


def _queue_todo_kb_rebuild_safe() -> None:
    return None


def _queue_product_compare_kb_rebuild_safe() -> None:
    return None


def _kb_section(title: str, text: str) -> str:
    body = str(text or "").strip()
    if not body:
        return ""
    return f"--- {title} ---\n{body}"


def _chat_progress_payload(
    phase: str,
    message: str,
    received_chars: int = 0,
    *,
    percent: Optional[float] = None,
    stage_percent: Optional[float] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    phase_key = str(phase or "")
    default_percents = {
        "preparing": 5.0,
        "mcp": 18.0,
        "processing": 42.0,
        "planning": 35.0,
        "model_loading": 12.0,
        "prompt_processing": 42.0,
        "generating": 66.0,
        "completed": 100.0,
    }
    payload: Dict[str, Any] = {
        "phase": phase,
        "message": message,
        "received_chars": max(0, int(received_chars or 0)),
    }
    if percent is None:
        percent = default_percents.get(phase_key)
    if percent is not None:
        try:
            payload["percent"] = round(max(0.0, min(100.0, float(percent))), 1)
        except (TypeError, ValueError):
            pass
    if stage_percent is not None:
        try:
            payload["stage_percent"] = round(max(0.0, min(100.0, float(stage_percent))), 1)
        except (TypeError, ValueError):
            pass
    if details:
        payload["details"] = details
    return payload


def _stream_chat_model_sse(
    cfg: Dict[str, Any],
    messages: List[Dict[str, Any]],
    *,
    system: Optional[str] = None,
    max_new_tokens: Optional[int] = None,
    trace_id: str = "",
    request_started_at: Optional[float] = None,
    stream_metrics: Optional[Dict[str, Any]] = None,
) -> Generator[str, None, None]:
    received_chars = 0
    stream_started_at = time.perf_counter()
    first_token_logged = False
    token_events = 0
    reasoning_chars = 0
    if stream_metrics is not None:
        stream_metrics["received_chars"] = 0
        stream_metrics["token_events"] = 0
    for event in local_ai_engine.stream_generate_events(
        cfg,
        messages,
        system=system,
        max_new_tokens=max_new_tokens,
    ):
        event_type = str(event.get("type") or "")
        if event_type == "token":
            text = str(event.get("text") or "")
            if not text:
                continue
            received_chars += len(text)
            token_events += 1
            if stream_metrics is not None:
                stream_metrics["received_chars"] = received_chars
                stream_metrics["token_events"] = token_events
            if trace_id and not first_token_logged:
                first_token_logged = True
                trace_payload: Dict[str, Any] = {
                    "stream_ms": round((time.perf_counter() - stream_started_at) * 1000, 1),
                    "received_chars": received_chars,
                }
                if request_started_at is not None:
                    trace_payload["since_start_ms"] = round((time.perf_counter() - request_started_at) * 1000, 1)
                _local_ai_trace_log(trace_id, "first_token", **trace_payload)
                if stream_metrics is not None:
                    stream_metrics["first_token_logged"] = True
            yield _sse("token", {"t": text})
            continue
        if event_type == "reasoning":
            text = str(event.get("text") or "")
            if not text:
                continue
            reasoning_chars += len(text)
            if stream_metrics is not None:
                stream_metrics["reasoning_chars"] = reasoning_chars
            yield _sse("reasoning", {"t": text})
            continue
        if event_type == "model":
            model = str(event.get("model") or "")
            if model:
                yield _sse("model_instance", {"model": model, "source": str(event.get("source") or "")})
            continue
        if event_type == "progress":
            yield _sse(
                "chat_progress",
                _chat_progress_payload(
                    str(event.get("phase") or "processing"),
                    str(event.get("message") or ""),
                    received_chars,
                    percent=event.get("percent"),
                    stage_percent=event.get("stage_percent"),
                    details=event.get("details") if isinstance(event.get("details"), dict) else None,
                ),
            )
            continue
        if event_type == "stats":
            if trace_id:
                _local_ai_trace_log(
                    trace_id,
                    "generation_stats",
                    stream_ms=round((time.perf_counter() - stream_started_at) * 1000, 1),
                    stats=event.get("stats") or {},
                )
            if stream_metrics is not None:
                stream_metrics["generation_stats"] = event.get("stats") or {}
            yield _sse("generation_stats", event.get("stats") or {})
            continue
        if event_type == "error":
            if trace_id:
                trace_payload = {
                    "stream_ms": round((time.perf_counter() - stream_started_at) * 1000, 1),
                    "received_chars": received_chars,
                    "token_events": token_events,
                    "message": str(event.get("message") or "生成失败"),
                }
                if request_started_at is not None:
                    trace_payload["since_start_ms"] = round((time.perf_counter() - request_started_at) * 1000, 1)
                _local_ai_trace_log(trace_id, "generation_error", **trace_payload)
            yield _sse("error", {"message": str(event.get("message") or "生成失败")})
            return
    if trace_id:
        trace_payload = {
            "stream_ms": round((time.perf_counter() - stream_started_at) * 1000, 1),
            "received_chars": received_chars,
            "token_events": token_events,
            "reasoning_chars": reasoning_chars,
            "first_token_logged": first_token_logged,
        }
        if request_started_at is not None:
            trace_payload["since_start_ms"] = round((time.perf_counter() - request_started_at) * 1000, 1)
        _local_ai_trace_log(trace_id, "generation_done", **trace_payload)


def register_local_ai_routes(app) -> None:
    # 多模态 JSON（base64 图）体积大，放宽单次请求上限（未配置时）
    app.config.setdefault("MAX_CONTENT_LENGTH", 32 * 1024 * 1024)
    app.config.setdefault("LOCAL_AI_USE_MCP_BRIDGE", True)
    app.config.setdefault("LOCAL_AI_KB_STORAGE_DIR", default_knowledge_storage_dir())

    @app.route("/api/local-ai/status", methods=["GET"])
    def local_ai_status():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        c = current_app.config
        cfg = _app_ai_config()
        st = local_ai_engine.get_status(cfg)
        include_embedding = str(request.args.get("include_embedding") or "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        if include_embedding:
            embed_status = embedding_client.probe_connection(cfg, timeout=3.0)
        else:
            embed_status = {
                "success": None,
                "skipped": True,
                "api_root": str(cfg.get("LOCAL_AI_EMBED_API_BASE_URL") or ""),
                "model": str(cfg.get("LOCAL_AI_EMBED_MODEL") or ""),
                "models": [],
            }
        skills_dir = c.get("LOCAL_AI_SKILLS_DIR", "") or ""
        models_dir = c.get("LOCAL_AI_MODELS_DIR", "") or ""
        _do = str(c.get("LOCAL_AI_DRAWIO_OUTPUT", "text_dsl") or "text_dsl").strip().lower()
        if _do not in ("text_dsl", "xml"):
            _do = "text_dsl"
        return jsonify(
            {
                "success": True,
                **st,
                "use_mcp_bridge": bool(c.get("LOCAL_AI_USE_MCP_BRIDGE", True)),
                "skills_dir": skills_dir,
                "knowledge_storage_dir": c.get("LOCAL_AI_KB_STORAGE_DIR", "") or "",
                "models_dir": models_dir,
                "hf_home": c.get("LOCAL_AI_HF_HOME", "") or "",
                "append_skills": bool(c.get("LOCAL_AI_APPEND_SKILLS", True)),
                "skill_files": local_ai_skills.list_skill_files(skills_dir),
                "drawio_output": _do,
                "embedding": embed_status,
            }
        )

    @app.route("/api/local-ai/load", methods=["POST"])
    def local_ai_load():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        r = local_ai_engine.load(_app_ai_config())
        return jsonify({"success": r.get("success"), **r})

    @app.route("/api/local-ai/unload", methods=["POST"])
    def local_ai_unload():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "message": "LM Studio 模式无需卸载，关闭 LM Studio 或切换模型即可。"})

    @app.route("/api/local-ai/chat/stream", methods=["POST"])
    def local_ai_chat_stream():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        body = request.get_json(silent=True) or {}
        mode = (body.get("mode") or "general").strip().lower()
        if mode not in ("general", "knowledge", "todo", "erp", "drawio"):
            mode = "general"
        messages: List[Dict[str, Any]] = body.get("messages") or []
        if not messages:
            return jsonify({"success": False, "error": "messages 不能为空"}), 400
        last_user = _last_user_plain_text(messages)
        page_context = _extract_page_context(body)
        trace_id = uuid.uuid4().hex[:12]
        request_started_at = time.perf_counter()

        cfg = _app_ai_config()
        tm = current_app.config.get("TODO_MANAGER")
        root_dir = current_app.config.get("ROOT_DIR") or ""
        skills_block = ""
        skills_started_at = time.perf_counter()
        if mode != "drawio" and cfg.get("LOCAL_AI_APPEND_SKILLS", True):
            _ctx_eff = int(local_ai_engine._effective_lm_context_tokens(cfg))
            _skill_cap = min(12000, max(4096, _ctx_eff * 2))
            skills_block = local_ai_skills.load_skills_text(
                cfg.get("LOCAL_AI_SKILLS_DIR") or "",
                max_total_chars=_skill_cap,
            )
        skills_load_ms = round((time.perf_counter() - skills_started_at) * 1000, 1)
        _local_ai_trace_log(
            trace_id,
            "request_start",
            mode=mode,
            message_count=len(messages),
            history_chars=sum(len(_message_plain_text(item.get("content"))) for item in messages),
            last_user_chars=len(last_user or ""),
            append_skills=bool(cfg.get("LOCAL_AI_APPEND_SKILLS", True)),
            skills_chars=len(skills_block),
            skills_load_ms=skills_load_ms,
            has_page_context=bool(page_context),
        )

        def generate() -> Generator[str, None, None]:
            stream_metrics: Dict[str, Any] = {}
            trace_flags = {
                "todo_attach": False,
                "erp_attach": False,
                "knowledge_attach": False,
            }
            tool_audit: List[Dict[str, Any]] = []
            context_plan: Dict[str, Any] = {}
            request_completed = False

            def trace_stage(stage: str, stage_started_at: Optional[float] = None, **fields: Any) -> None:
                payload = {
                    "since_start_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                }
                if stage_started_at is not None:
                    payload["stage_ms"] = round((time.perf_counter() - stage_started_at) * 1000, 1)
                payload.update(fields)
                _local_ai_trace_log(trace_id, stage, **payload)

            def trace_prompt_ready(system_text: Optional[str], **extra: Any) -> None:
                built_msgs = local_ai_engine._build_prompt_messages(messages, system=system_text)
                trace_stage(
                    "prompt_ready",
                    system_chars=len(system_text or ""),
                    prompt_message_count=len(built_msgs),
                    prompt_est_tokens=local_ai_engine._messages_token_estimate(built_msgs),
                    todo_attach=trace_flags["todo_attach"],
                    erp_attach=trace_flags["erp_attach"],
                    knowledge_attach=trace_flags["knowledge_attach"],
                    **extra,
                )

            drawio_out_meta = "text_dsl"
            if mode == "drawio":
                drawio_out_meta = str(
                    current_app.config.get("LOCAL_AI_DRAWIO_OUTPUT", "text_dsl") or "text_dsl"
                ).strip().lower()
                if drawio_out_meta not in ("text_dsl", "xml"):
                    drawio_out_meta = "text_dsl"
                yield _sse("meta", {"mode": mode, "drawio_output": drawio_out_meta, "trace_id": trace_id})
            else:
                yield _sse("meta", {"mode": mode, "trace_id": trace_id})
                yield _sse("chat_progress", _chat_progress_payload("preparing", "请求成功，正在准备上下文"))

            if mode == "drawio":
                if not local_ai_engine.get_status(cfg)["loaded"]:
                    yield _sse(
                        "error",
                        {"message": "请先确认 LM Studio 已开启并已加载模型（网页可访问 /api/local-ai/status）。"},
                    )
                    yield _sse("done", {})
                    return
                raw_xml = (body.get("current_xml") or "").strip()
                truncated_note = ""
                if len(raw_xml) > _DRAWIO_XML_ATTACH_CAP:
                    raw_xml = raw_xml[:_DRAWIO_XML_ATTACH_CAP]
                    truncated_note = (
                        f"\n（当前图表 XML 已截断至前 {_DRAWIO_XML_ATTACH_CAP} 字符；图很大时请分步修改。）"
                    )
                msgs_work = copy.deepcopy(messages)
                text_dsl = drawio_out_meta == "text_dsl"
                _append_drawio_context_to_last_user(
                    msgs_work, raw_xml, truncated_note, text_dsl=text_dsl
                )
                yield _sse(
                    "drawio_progress",
                    _drawio_progress_payload(
                        1,
                        "preparing",
                        0,
                        message="正在准备上下文、技能规则与输出格式",
                        details={"output": drawio_out_meta, "has_current_xml": bool(raw_xml)},
                    ),
                )
                try:
                    drawio_max = int(cfg.get("LOCAL_AI_DRAWIO_MAX_NEW_TOKENS", 8192) or 8192)
                except (TypeError, ValueError):
                    drawio_max = 8192
                drawio_max = max(512, min(drawio_max, 65536))
                drawio_skill = local_ai_skills.load_drawio_local_skill(
                    cfg.get("LOCAL_AI_SKILLS_DIR") or "",
                    max_chars=14000,
                )
                system: str = DRAWIO_TEXT_DSL_SYSTEM if text_dsl else DRAWIO_SYSTEM
                if drawio_skill:
                    system = system + "\n\n---\n\n" + drawio_skill
                max_attempts = 3
                msgs_loop = copy.deepcopy(msgs_work)
                retry_base_msgs: List[Dict[str, Any]] = []
                if msgs_work and isinstance(msgs_work[-1], dict) and msgs_work[-1].get("role") == "user":
                    retry_base_msgs = [copy.deepcopy(msgs_work[-1])]
                final_out = ""
                final_valid = False
                final_issues: List[Dict[str, Any]] = []
                final_display_meta: Dict[str, Any] = {
                    "output": drawio_out_meta,
                    "family": "unknown",
                    "direction": "unknown",
                    "routing": "unknown",
                }
                for attempt in range(1, max_attempts + 1):
                    try:
                        raw_out = ""
                        last_emit = 0
                        yield _sse(
                            "drawio_progress",
                            _drawio_progress_payload(
                                attempt,
                                "generating",
                                0,
                                message="正在调用模型生成图表文本",
                                details={"output": drawio_out_meta},
                            ),
                        )
                        for piece in local_ai_engine.stream_generate(
                            cfg, msgs_loop, system=system, max_new_tokens=drawio_max
                        ):
                            raw_out += piece
                            # drawio 反馈循环下不直接透传 token，避免前端显示未校验中间稿；
                            # 但实时回传接收长度，让用户看到“正在生成”而非 0 字符。
                            now = len(raw_out)
                            if now - last_emit >= 240:
                                yield _sse(
                                    "drawio_progress",
                                    _drawio_progress_payload(
                                        attempt,
                                        "generating",
                                        now,
                                        message="模型正在生成图表内容",
                                    ),
                                )
                                last_emit = now
                        yield _sse(
                            "drawio_progress",
                            _drawio_progress_payload(
                                attempt,
                                "generated",
                                len(raw_out),
                                message="模型输出完成，准备进入解析与校验",
                            ),
                        )
                    except Exception as e:
                        raw_out = f"[生成失败] {e}"
                    model_raw = raw_out or ""
                    final_out = model_raw
                    if text_dsl:
                        yield _sse(
                            "drawio_progress",
                            _drawio_progress_payload(
                                attempt,
                                "parsing",
                                len(model_raw),
                                message="正在解析 yobboy-flow 并推断图表布局信息",
                            ),
                        )
                        try:
                            final_display_meta = {
                                "output": drawio_out_meta,
                                **drawio_text_dsl.analyze_model_reply(model_raw),
                            }
                            yield _sse("drawio_generation_meta", final_display_meta)
                            final_out = drawio_text_dsl.convert_model_reply_to_mxfile(model_raw)
                        except drawio_text_dsl.DrawioTextDslError as e:
                            final_issues = [{"code": "TEXT_DSL_ERROR", "message": str(e)}]
                            xml_fallback = _extract_drawio_xml_candidate(model_raw)
                            if xml_fallback:
                                final_display_meta = {
                                    "output": drawio_out_meta,
                                    "family": "unknown",
                                    "direction": "unknown",
                                    "routing": "mxfile_fallback",
                                    "fallback": "model_returned_xml",
                                }
                                yield _sse("drawio_generation_meta", final_display_meta)
                                final_out = xml_fallback
                            else:
                                if attempt >= max_attempts:
                                    yield _sse(
                                        "error",
                                        {
                                            "message": "yobboy-flow 解析失败，请重试或检查模型输出格式。",
                                            "details": {"issues": final_issues},
                                        },
                                    )
                                    yield _sse("done", {})
                                    return
                                retry_user_msg = (
                                    "你上一次输出的 yobboy-flow 无法解析。请按语法修正，只输出 ```yobboy-flow 围栏内文本，"
                                    "**不要**输出 <mxfile> XML 或 ```xml。\n\n解析错误：\n"
                                    + str(e)
                                    + "\n\n以下失败输出仅供定位错误，不要模仿其格式：\n"
                                    + model_raw[:8000]
                                )
                                msgs_loop = copy.deepcopy(retry_base_msgs) + [
                                    {"role": "user", "content": retry_user_msg}
                                ]
                                yield _sse(
                                    "drawio_retry",
                                    {"attempt": attempt + 1, "reason": "text_dsl_parse_failed"},
                                )
                                yield _sse(
                                    "drawio_progress",
                                    _drawio_progress_payload(
                                        attempt + 1,
                                        "retrying",
                                        len(model_raw),
                                        message="解析失败，正在准备带错误反馈的自动重试",
                                    ),
                                )
                                continue
                    else:
                        final_display_meta = {
                            "output": drawio_out_meta,
                            "family": "unknown",
                            "direction": "unknown",
                            "routing": "mxfile_direct",
                        }
                        yield _sse("drawio_generation_meta", final_display_meta)

                    yield _sse(
                        "drawio_progress",
                        _drawio_progress_payload(
                            attempt,
                            "validating",
                            len(final_out),
                            message="正在校验 draw.io XML 结构与布局",
                        ),
                    )
                    mcp_val, mcp_meta = _mcp_call_with_meta(
                        "drawio_validate_xml",
                        {"xml": final_out},
                        timeout_sec=12.0,
                    )
                    yield _sse("mcp_call", mcp_meta)
                    val_data = (mcp_val.get("data") if (mcp_val and mcp_val.get("ok")) else {}) or {}
                    yield _sse("drawio_validation", val_data)
                    if val_data.get("valid"):
                        final_valid = True
                        break
                    final_issues = list(val_data.get("issues") or [])

                    mcp_repair, mcp_meta_r = _mcp_call_with_meta(
                        "drawio_repair_xml",
                        {"xml": final_out},
                        timeout_sec=12.0,
                    )
                    yield _sse("mcp_call", mcp_meta_r)
                    yield _sse(
                        "drawio_progress",
                        _drawio_progress_payload(
                            attempt,
                            "repairing",
                            len(final_out),
                            message="校验未通过，正在尝试自动修复 XML",
                        ),
                    )
                    rep_data = (mcp_repair.get("data") if (mcp_repair and mcp_repair.get("ok")) else {}) or {}
                    if rep_data.get("repaired_xml"):
                        repaired_xml = str(rep_data.get("repaired_xml") or "")
                        yield _sse(
                            "drawio_progress",
                            _drawio_progress_payload(
                                attempt,
                                "validating",
                                len(repaired_xml),
                                message="修复完成，正在复检 XML",
                            ),
                        )
                        mcp_val2, mcp_meta2 = _mcp_call_with_meta(
                            "drawio_validate_xml",
                            {"xml": repaired_xml},
                            timeout_sec=12.0,
                        )
                        yield _sse("mcp_call", mcp_meta2)
                        val2_data = (mcp_val2.get("data") if (mcp_val2 and mcp_val2.get("ok")) else {}) or {}
                        yield _sse("drawio_validation", val2_data)
                        if val2_data.get("valid"):
                            final_out = repaired_xml
                            final_valid = True
                            break
                        final_issues = list(val2_data.get("issues") or final_issues)

                    if attempt >= max_attempts:
                        break
                    issues = list(final_issues or val_data.get("issues") or [])[:8]
                    issue_lines = []
                    for one in issues:
                        if not isinstance(one, dict):
                            continue
                        issue_lines.append(
                            f"- {one.get('code') or 'ISSUE'}: {one.get('message') or ''}"
                        )
                    if not issue_lines:
                        issue_lines.append("- VALIDATION_ERROR: 未通过校验")
                    if text_dsl:
                        retry_user_msg = (
                            "由 yobboy-flow 转换得到的 draw.io 图未通过校验。请调整节点 id、连线端点、布局或简化图形后重新输出。"
                            "\n要求：只输出 ```yobboy-flow 围栏，不要输出 XML。"
                            "\n\n校验问题：\n"
                            + "\n".join(issue_lines)
                            + "\n\n上一次 yobboy-flow 原文：\n"
                            + model_raw[:8000]
                        )
                    else:
                        retry_user_msg = (
                            "你上一次输出的 draw.io XML 未通过校验，请根据以下错误修复并重新输出。"
                            "\n要求：只输出完整 <mxfile>...</mxfile>，不要任何解释文本。"
                            "\n\n校验问题：\n"
                            + "\n".join(issue_lines)
                            + "\n\n上一次输出：\n"
                            + final_out[:8000]
                        )
                    msgs_loop = copy.deepcopy(retry_base_msgs) + [
                        {"role": "user", "content": retry_user_msg}
                    ]
                    yield _sse("drawio_retry", {"attempt": attempt + 1, "reason": "validation_failed"})
                    yield _sse(
                        "drawio_progress",
                        _drawio_progress_payload(
                            attempt + 1,
                            "retrying",
                            len(final_out),
                            message="校验失败，正在根据错误信息重新生成",
                        ),
                    )

                if not final_valid:
                    issue_codes = []
                    for it in final_issues[:12]:
                        if isinstance(it, dict):
                            issue_codes.append(str(it.get("code") or "ISSUE"))
                    yield _sse(
                        "error",
                        {
                            "message": "生成结果未通过 draw.io 校验，请重试。"
                            + (f" 主要问题: {', '.join(issue_codes)}" if issue_codes else ""),
                            "details": {"issues": final_issues[:12]},
                        },
                    )
                    yield _sse("done", {})
                    return

                # 最终收口：统一走一次 repair + validate，确保后续 summarize/apply 使用的是稳定可解析版本。
                mcp_repair_final, mcp_meta_rf = _mcp_call_with_meta(
                    "drawio_repair_xml",
                    {"xml": final_out},
                    timeout_sec=12.0,
                )
                yield _sse("mcp_call", mcp_meta_rf)
                yield _sse(
                    "drawio_progress",
                    _drawio_progress_payload(
                        max_attempts,
                        "finalizing",
                        len(final_out),
                        message="正在做最终修复与收口校验",
                    ),
                )
                if mcp_repair_final and mcp_repair_final.get("ok"):
                    rf_data = mcp_repair_final.get("data") or {}
                    if rf_data.get("repaired_xml"):
                        final_out = str(rf_data.get("repaired_xml") or final_out)

                mcp_val_final, mcp_meta_vf = _mcp_call_with_meta(
                    "drawio_validate_xml",
                    {"xml": final_out},
                    timeout_sec=12.0,
                )
                yield _sse("mcp_call", mcp_meta_vf)
                vf_data = (mcp_val_final.get("data") if (mcp_val_final and mcp_val_final.get("ok")) else {}) or {}
                yield _sse("drawio_validation", vf_data)
                if not vf_data.get("valid"):
                    final_issues = list(vf_data.get("issues") or final_issues)
                    issue_codes = []
                    for it in final_issues[:12]:
                        if isinstance(it, dict):
                            issue_codes.append(str(it.get("code") or "ISSUE"))
                    yield _sse(
                        "error",
                        {
                            "message": "最终收口校验失败。"
                            + (f" 主要问题: {', '.join(issue_codes)}" if issue_codes else ""),
                            "details": {"issues": final_issues[:12]},
                        },
                    )
                    yield _sse("done", {})
                    return

                for i in range(0, len(final_out), 800):
                    yield _sse("token", {"t": final_out[i : i + 800]})

                yield _sse(
                    "drawio_progress",
                    _drawio_progress_payload(
                        max_attempts,
                        "summarizing",
                        len(final_out),
                        message="正在汇总图表统计与变化信息",
                    ),
                )
                mcp_sum, mcp_meta2 = _mcp_call_with_meta(
                    "drawio_summarize_xml",
                    {"xml": final_out},
                    timeout_sec=12.0,
                )
                yield _sse("mcp_call", mcp_meta2)
                if mcp_sum and mcp_sum.get("ok"):
                    yield _sse("drawio_summary", mcp_sum.get("data") or {})
                if raw_xml:
                    yield _sse(
                        "drawio_progress",
                        _drawio_progress_payload(
                            max_attempts,
                            "diffing",
                            len(final_out),
                            message="正在比较当前图与原图的变化",
                        ),
                    )
                    mcp_diff, mcp_meta3 = _mcp_call_with_meta(
                        "drawio_diff_summary",
                        {"old_xml": raw_xml, "new_xml": final_out},
                        timeout_sec=12.0,
                    )
                    yield _sse("mcp_call", mcp_meta3)
                    if mcp_diff and mcp_diff.get("ok"):
                        yield _sse("drawio_diff", mcp_diff.get("data") or {})
                yield _sse(
                    "drawio_progress",
                    _drawio_progress_payload(
                        max_attempts,
                        "completed",
                        len(final_out),
                        message="图表生成完成，可应用到画布",
                    ),
                )
                yield _sse("done", {})
                return

            prepared_context: Dict[str, Any] = {}
            for context_event in context_orchestrator.iter_prepare_context_events(
                question=last_user,
                mode=mode,
                page_context=page_context,
                root_dir=root_dir,
                tm=tm,
                use_mcp=_use_mcp_bridge(),
                mcp_call=lambda tool, args, timeout: _mcp_call_with_meta(tool, args, timeout_sec=timeout),
                local_erp_context=_build_erp_context,
                todo_kb_root_dir=_todo_kb_root_dir(),
                product_compare_kb_root_dir=_product_compare_kb_root_dir(),
                has_product_compare=current_app.config.get("PRODUCT_COMPARE_MANAGER") is not None,
                app_config=_app_ai_config(),
                trace=trace_stage,
            ):
                context_event_type = str(context_event.get("type") or "")
                if context_event_type == "progress":
                    yield _sse(
                        "chat_progress",
                        _chat_progress_payload(
                            str(context_event.get("state") or "processing"),
                            str(context_event.get("message") or ""),
                        ),
                    )
                elif context_event_type == "mcp_call":
                    yield _sse("mcp_call", context_event.get("item") or {})
                elif context_event_type == "todo_task_card":
                    yield _sse("todo_task_card", context_event.get("item"))
                elif context_event_type == "result":
                    candidate_context = context_event.get("context")
                    if isinstance(candidate_context, dict):
                        prepared_context = candidate_context
            context_plan = prepared_context.get("context_plan") or {}
            tool_audit = list(prepared_context.get("tool_audit") or [])
            todo_attach = str(prepared_context.get("todo_attach") or "")
            erp_attach = str(prepared_context.get("erp_attach") or "")
            knowledge_attach = str(prepared_context.get("knowledge_attach") or "")
            knowledge_meta = prepared_context.get("knowledge_meta") if isinstance(prepared_context.get("knowledge_meta"), dict) else None
            trace_flags["todo_attach"] = bool(todo_attach)
            trace_flags["erp_attach"] = bool(erp_attach)
            trace_flags["knowledge_attach"] = bool(knowledge_attach)
            if mode == "erp" and not erp_attach:
                yield _sse("error", {"message": "ERP 上下文不可用，请先确认 ERP 已初始化并存在本地数据。"})
                yield _sse("done", {})
                return

            if mode == "erp":
                system = local_ai_skills.merge_primary_then_skills(
                    "你是本地离线 ERP 助手。请仅根据下方 ERP 本地数据快照回答，不要编造；"
                    "如果快照里没有足够信息，请明确说明缺口，并优先引用仓库、物料、BOM、工单、追踪等实体名称。\n"
                    + (erp_attach or "\n\n--- ERP 本地数据快照 ---\n\n(当前没有可用 ERP 上下文)"),
                    skills_block,
                )
                trace_prompt_ready(system, branch="erp")
                yield _sse("chat_progress", _chat_progress_payload("generating", "ERP 上下文已准备完成，正在生成回答"))
                for event_chunk in _stream_chat_model_sse(
                    cfg,
                    messages,
                    system=system,
                    trace_id=trace_id,
                    request_started_at=request_started_at,
                    stream_metrics=stream_metrics,
                ):
                    yield event_chunk
                request_completed = True
                trace_stage("request_done", branch="erp", stream=stream_metrics)
                yield _sse("done", {})
                return

            if mode == "todo":
                todo_strategy = context_plan.get("todo_strategy") if isinstance(context_plan.get("todo_strategy"), dict) else {}
                intent = str(todo_strategy.get("intent") or "unknown")
                force_mutate = bool(body.get("force_todo_mutate"))
                if force_mutate or intent == "mutate":
                    if local_ai_engine.get_status(cfg)["loaded"]:
                        yield _sse("chat_progress", _chat_progress_payload("planning", "正在分析待办变更意图"))

                        def gen_fn(msgs, system=None, max_new_tokens=1024):
                            return local_ai_engine.generate_once(
                                cfg,
                                msgs,
                                system=local_ai_skills.merge_primary_then_skills(system, skills_block),
                                max_new_tokens=max_new_tokens,
                            )

                        pr = todo_ai_bridge.propose_todo_ops_json(tm, last_user, gen_fn)
                        if pr.get("ok") and isinstance(pr.get("ops"), list) and pr.get("ops"):
                            yield _sse("chat_progress", _chat_progress_payload("mcp", "正在规划待办变更"))
                            mcp_plan, mcp_meta = _mcp_call_with_meta(
                                "todo_plan_ops",
                                {
                                    "ops": pr.get("ops"),
                                    "ref_question": last_user,
                                    "caller_id": _mcp_caller_id(),
                                    "auto_due_date": True,
                                },
                                timeout_sec=15.0,
                            )
                            yield _sse("mcp_call", mcp_meta)
                            if mcp_plan and mcp_plan.get("ok"):
                                d = mcp_plan.get("data") or {}
                                pr["ops"] = d.get("ops") or pr.get("ops") or []
                                pr["ops_display"] = todo_ai_bridge.display_todo_ops_with_refs(
                                    pr.get("ops") or [],
                                    todo_ai_bridge.build_mutate_ref_catalog_only(tm, last_user),
                                )
                                pr["preview"] = d.get("preview_lines") or pr.get("preview") or []
                                pr["confirm_token"] = d.get("confirm_token")
                                pr["expires_at"] = d.get("expires_at")
                            elif mcp_plan and not mcp_plan.get("ok"):
                                pr.setdefault("warnings", [])
                                pr["warnings"].append(f"MCP 预览失败，已回退本地预览: {((mcp_plan.get('error') or {}).get('message') or '')}")
                        yield _sse("chat_progress", _chat_progress_payload("completed", "待确认变更已生成"))
                        yield _sse("todo_patch", pr)
                        yield _sse("done", {})
                        return
                    yield _sse(
                        "error",
                        {"message": "变更类请求需要先加载模型。"},
                    )
                    yield _sse("done", {})
                    return

                snap = str(prepared_context.get("todo_snapshot") or "")
                semantic_extra = str(prepared_context.get("todo_semantic_extra") or "")
                overview_extra = str(prepared_context.get("todo_overview_extra") or "")
                system = local_ai_skills.merge_primary_then_skills(
                    context_orchestrator.tool_audit_prompt_block(tool_audit, context_plan)
                    + "\n"
                    +
                    todo_ai_bridge.TODO_LLM_SCHEMA_GUIDE
                    + "\n\n[待办数据源策略] primary=实时结构化待办数据；todo-kb 只用于补充长描述/评论/历史的语义命中，不用于决定项目/任务身份或写入目标。"
                    + "\n\n你是待办助手。根据下方数据用中文回答，不要编造。\n"
                    "**可读性**：用「项目名称」「任务标题」与快照中的序号指代，不要输出十六进制 id。\n"
                    "**写入类需求**：若用户要创建/修改任务，应提示在「待办」模式下勾选 **「强制解析为变更」**（或与列举类词分开提问）；"
                    "服务器会返回待确认补丁，**不要**只让用户去网页里手工添加。\n\n"
                    + snap
                    + semantic_extra
                    + overview_extra,
                    skills_block,
                )
                trace_prompt_ready(system, branch="todo_read")
                yield _sse("chat_progress", _chat_progress_payload("generating", "上下文已准备完成，正在生成回答"))
                for event_chunk in _stream_chat_model_sse(
                    cfg,
                    messages,
                    system=system,
                    trace_id=trace_id,
                    request_started_at=request_started_at,
                    stream_metrics=stream_metrics,
                ):
                    yield event_chunk
                request_completed = True
                trace_stage("request_done", branch="todo_read", stream=stream_metrics)
                yield _sse("done", {})
                return

            system: Optional[str] = None
            audit_block = context_orchestrator.tool_audit_prompt_block(tool_audit, context_plan)
            if mode == "knowledge" and root_dir:
                kb_body = (knowledge_attach.replace("\n\n--- 知识库摘录 ---\n\n", "") if knowledge_attach else "(无正文命中)").strip()
                if todo_attach:
                    kb_intro = (
                        "你是助手：若问题涉及知识库内容，请仅根据下方「知识库摘录」回答；"
                        "若涉及待办、项目或任务，请仅根据「当前待办快照」回答，不要编造。\n\n"
                        + todo_attach
                        + (
                            "\n\n若问题涉及 ERP、物料、库存、仓库、BOM、工单、单据或追溯，请仅根据「ERP 本地数据快照」回答，不要编造。"
                            + erp_attach
                            if erp_attach
                            else ""
                        )
                        + "\n\n--- 知识库摘录 ---\n\n"
                    )
                else:
                    kb_intro = "你是知识库助手。请仅根据以下摘录回答；若不足以回答，说明缺口并可参考文件名建议。\n\n"
                    if erp_attach:
                        kb_intro += (
                            "若问题涉及 ERP、物料、库存、仓库、BOM、工单、单据或追溯，请仅根据「ERP 本地数据快照」回答，不要编造。"
                            + erp_attach
                            + "\n\n"
                        )
                system = local_ai_skills.merge_primary_then_skills(audit_block + "\n" + kb_intro + kb_body, skills_block)
                yield _sse("knowledge_meta", knowledge_meta or {"hits": [], "name_suggestions": []})
            elif skills_block:
                gen_base: Optional[str] = None
                if todo_attach:
                    gen_base = (
                        "你是本服务器助手。待办说明见前文；若用户要**写入**待办，提示其切换到待办模式并勾选「强制解析为变更」。\n\n"
                        + todo_attach
                    )
                if erp_attach:
                    gen_base = (
                        (gen_base or "你是本服务器助手。")
                        + "以下附带 ERP 本地数据快照；回答 ERP 相关问题时请仅基于该快照，不要编造。"
                        + erp_attach
                    )
                if knowledge_attach:
                    gen_base = (gen_base or "你是本服务器助手。") + knowledge_attach
                if audit_block:
                    gen_base = audit_block + "\n" + (gen_base or "")
                system = local_ai_skills.merge_primary_then_skills(gen_base, skills_block)
            elif todo_attach:
                system = (
                    audit_block
                    + "\n"
                    "你是本服务器助手。待办字段与查询方式见下文；写入类需求请提示用户：待办模式 + 「强制解析为变更」。\n\n"
                    + todo_attach
                )
                if knowledge_attach:
                    system = system + knowledge_attach
                if erp_attach:
                    system = system + erp_attach
            elif erp_attach:
                system = audit_block + "\n你是本服务器助手。请仅根据以下 ERP 本地数据快照回答，不要编造。\n" + erp_attach
            elif knowledge_attach:
                system = audit_block + "\n你是本服务器助手。请仅根据以下知识库摘录回答，不要编造。\n" + knowledge_attach
                if knowledge_meta is not None:
                    yield _sse("knowledge_meta", knowledge_meta)

            trace_prompt_ready(system, branch=mode or "general")
            yield _sse("chat_progress", _chat_progress_payload("generating", "上下文已准备完成，正在生成回答"))
            for event_chunk in _stream_chat_model_sse(
                cfg,
                messages,
                system=system,
                trace_id=trace_id,
                request_started_at=request_started_at,
                stream_metrics=stream_metrics,
            ):
                yield event_chunk
            request_completed = True
            trace_stage("request_done", branch=mode or "general", stream=stream_metrics)
            yield _sse("done", {})

        return Response(
            stream_with_context(generate()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.route("/api/local-ai/todo/preview", methods=["POST"])
    def local_ai_todo_preview():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        body = request.get_json(silent=True) or {}
        msg = (body.get("message") or "").strip()
        if not msg:
            return jsonify({"success": False, "error": "message 不能为空"}), 400
        if not local_ai_engine.get_status(_app_ai_config())["loaded"]:
            return jsonify({"success": False, "error": "请先加载模型"}), 400
        tm = current_app.config.get("TODO_MANAGER")
        cfg = _app_ai_config()
        skills_block = ""
        if cfg.get("LOCAL_AI_APPEND_SKILLS", True):
            _ctx_eff = int(local_ai_engine._effective_lm_context_tokens(cfg))
            _skill_cap = min(12000, max(4096, _ctx_eff * 2))
            skills_block = local_ai_skills.load_skills_text(
                cfg.get("LOCAL_AI_SKILLS_DIR") or "",
                max_total_chars=_skill_cap,
            )

        def gen_fn(msgs, system=None, max_new_tokens=1024):
            return local_ai_engine.generate_once(
                cfg,
                msgs,
                system=local_ai_skills.merge_primary_then_skills(system, skills_block),
                max_new_tokens=max_new_tokens,
            )

        pr = todo_ai_bridge.propose_todo_ops_json(tm, msg, gen_fn)
        mcp_meta: Optional[Dict[str, Any]] = None
        if pr.get("ok") and isinstance(pr.get("ops"), list) and pr.get("ops"):
            mcp_plan, mcp_meta = _mcp_call_with_meta(
                "todo_plan_ops",
                {"ops": pr.get("ops"), "ref_question": msg, "caller_id": _mcp_caller_id(), "auto_due_date": True},
                timeout_sec=15.0,
            )
            if mcp_plan and mcp_plan.get("ok"):
                d = mcp_plan.get("data") or {}
                pr["ops"] = d.get("ops") or pr.get("ops") or []
                pr["ops_display"] = todo_ai_bridge.display_todo_ops_with_refs(
                    pr.get("ops") or [],
                    todo_ai_bridge.build_mutate_ref_catalog_only(tm, msg),
                )
                pr["preview"] = d.get("preview_lines") or pr.get("preview") or []
                pr["confirm_token"] = d.get("confirm_token")
                pr["expires_at"] = d.get("expires_at")
        return jsonify({"success": True, **pr, "mcp_call": mcp_meta})

    @app.route("/api/local-ai/todo/overview", methods=["GET"])
    def local_ai_todo_overview():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        tm = current_app.config.get("TODO_MANAGER")
        if not tm:
            return jsonify({"success": False, "error": "TODO_MANAGER 未初始化"}), 500
        project_id = (request.args.get("project_id") or "").strip() or None
        try:
            limit = int(request.args.get("limit_per_project", "80"))
        except ValueError:
            limit = 80
        incl_desc = (request.args.get("include_description") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        incl_comments = (request.args.get("include_comments") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        incl_history = (request.args.get("include_history") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        payload = todo_ai_bridge.build_todo_overview_dict(
            tm,
            project_id=project_id,
            limit_per_project=limit,
            include_description=incl_desc,
            include_comments=incl_comments,
            include_history=incl_history,
        )
        return jsonify({"success": True, **payload})

    @app.route("/api/local-ai/todo/validate", methods=["POST"])
    def local_ai_todo_validate():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        body = request.get_json(silent=True) or {}
        ops = body.get("ops")
        if not isinstance(ops, list):
            return jsonify({"success": False, "error": "ops 必须为数组"}), 400
        ref_q = (body.get("ref_question") or "").strip()
        tm = current_app.config.get("TODO_MANAGER")
        cat = todo_ai_bridge.build_mutate_ref_catalog_only(tm, ref_q)
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "todo_validate_ops",
                {"ops": ops, "ref_question": ref_q, "auto_due_date": True},
                timeout_sec=15.0,
            )
            if mcp_res and mcp_res.get("ok"):
                d = mcp_res.get("data") or {}
                ops_for_ui = todo_ai_bridge.display_todo_ops_with_refs(d.get("ops") or ops, cat)
                return jsonify(
                    {
                        "success": True,
                        "ops": ops_for_ui,
                        "preview": d.get("preview_lines") or [],
                        "mcp_call": mcp_meta,
                        "trace_id": mcp_res.get("trace_id"),
                    }
                )
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 校验失败"
                details = (mcp_res.get("error") or {}).get("details") or {}
                return jsonify({"success": False, "error": err, "preview": details.get("preview_lines") or [], "mcp_call": mcp_meta}), 400

        ops_expanded = todo_ai_bridge.expand_natural_todo_refs(ops, cat)
        ops_expanded, normalize_err = todo_ai_bridge.normalize_todo_ops_for_user_message(tm, ref_q, ops_expanded)
        if normalize_err:
            return jsonify({"success": False, "error": normalize_err, "preview": []}), 400
        ops_expanded = todo_ai_bridge.enrich_todo_ops_due_dates(ops_expanded, ref_q)
        preview, err = todo_ai_bridge.validate_and_describe_ops(tm, ops_expanded)
        if err:
            return jsonify({"success": False, "error": err, "preview": preview or []}), 400
        return jsonify(
            {
                "success": True,
                "ops": todo_ai_bridge.display_todo_ops_with_refs(ops_expanded, cat),
                "preview": preview or [],
            }
        )

    @app.route("/api/local-ai/todo/summary", methods=["GET"])
    def local_ai_todo_summary_api():
        """只读：各项目任务总数、已完成/未完成（供前端或其它工具拉取）。"""
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        tm = current_app.config.get("TODO_MANAGER")
        if not tm:
            return jsonify({"success": False, "error": "TODO_MANAGER 未初始化"}), 500
        rows = todo_ai_bridge.build_todo_projects_summary_rows(tm)
        return jsonify({"success": True, "projects": rows})

    @app.route("/api/local-ai/todo/context", methods=["GET"])
    def local_ai_todo_context_layer():
        """
        只读：与注入 LLM 相同的分层正文预览。
        level=auto|summary|project|project_tasks|task|full，q=用户问题或补充说明；
        project_id / task_id 在 level 为 project_tasks、task 时使用。
        """
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        tm = current_app.config.get("TODO_MANAGER")
        if not tm:
            return jsonify({"success": False, "error": "TODO_MANAGER 未初始化"}), 500
        level = (request.args.get("level") or "auto").strip().lower()
        q = request.args.get("q") or ""
        pid = (request.args.get("project_id") or "").strip()
        tid = (request.args.get("task_id") or "").strip()

        if level == "auto":
            text = todo_ai_bridge.build_adaptive_todo_context_for_llm(tm, q)
        elif level == "summary":
            text = todo_ai_bridge.build_todo_summary_text_for_llm(tm)
        elif level == "full":
            text = todo_ai_bridge.build_todo_snapshot_for_llm(tm, q)
        elif level in ("project", "project_tasks"):
            data = tm.list_all()
            proj = None
            for p in data.get("projects") or []:
                if p.get("id") == pid:
                    proj = p
                    break
            if not proj:
                return jsonify({"success": False, "error": "找不到 project_id"}), 400
            text = todo_ai_bridge.build_todo_project_detail_for_llm(tm, proj, q)
        elif level == "task":
            if not pid or not tid:
                return jsonify({"success": False, "error": "task 层需要 project_id 与 task_id"}), 400
            data = tm.list_all()
            task = None
            project = None
            for p in data.get("projects") or []:
                if p.get("id") != pid:
                    continue
                project = p
                for t in p.get("tasks") or []:
                    if t.get("id") == tid:
                        task = t
                        break
                break
            if not task or not project:
                return jsonify({"success": False, "error": "找不到任务"}), 400
            text = todo_ai_bridge.build_todo_task_detail_for_llm(project, task)
        else:
            return jsonify({"success": False, "error": "未知 level"}), 400
        return jsonify({"success": True, "level": level, "text": text})

    @app.route("/api/local-ai/todo/apply", methods=["POST"])
    def local_ai_todo_apply():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        body = request.get_json(silent=True) or {}
        ops = body.get("ops")
        if not isinstance(ops, list):
            return jsonify({"success": False, "error": "ops 必须为数组"}), 400
        confirm_token = (body.get("confirm_token") or "").strip()
        caller_id = str(body.get("caller_id") or _mcp_caller_id())
        idem = (body.get("idempotency_key") or "").strip() or f"web-{uuid.uuid4().hex[:12]}"
        ref_q = (body.get("ref_question") or "").strip()
        mcp_meta: Optional[Dict[str, Any]] = None
        if _use_mcp_bridge():
            if not confirm_token:
                mcp_plan, mcp_meta = _mcp_call_with_meta(
                    "todo_plan_ops",
                    {"ops": ops, "ref_question": ref_q, "caller_id": caller_id, "auto_due_date": True},
                    timeout_sec=15.0,
                )
                if mcp_plan and mcp_plan.get("ok"):
                    confirm_token = str(((mcp_plan.get("data") or {}).get("confirm_token") or "")).strip()
                elif mcp_plan and not mcp_plan.get("ok"):
                    return (
                        jsonify(
                            {
                                "success": False,
                                "error": f"MCP 预校验失败: {((mcp_plan.get('error') or {}).get('message') or 'unknown')}",
                                "mcp_call": mcp_meta,
                            }
                        ),
                        400,
                    )
            if confirm_token:
                mcp_apply, mcp_meta = _mcp_call_with_meta(
                    "todo_apply_ops",
                    {
                        "ops": ops,
                        "ref_question": ref_q,
                        "confirm_token": confirm_token,
                        "caller_id": caller_id,
                        "idempotency_key": idem,
                    },
                    timeout_sec=20.0,
                )
                if mcp_apply and mcp_apply.get("ok"):
                    _refresh_todo_manager_from_disk()
                    _queue_todo_kb_rebuild_safe()
                    return jsonify(
                        {
                            "success": True,
                            "message": "已应用",
                            "mcp": True,
                            "trace_id": mcp_apply.get("trace_id"),
                            "mcp_call": mcp_meta,
                        }
                    )
                if mcp_apply and not mcp_apply.get("ok"):
                    err_msg = ((mcp_apply.get("error") or {}).get("message") or "MCP 应用失败")
                    err_code = str(((mcp_apply.get("error") or {}).get("code") or "")).strip().upper()
                    # token 过期/失效时自动重签一次，避免用户关闭弹窗后再次确认失败。
                    if err_code in ("CONFIRM_TOKEN_INVALID", "CONFIRM_TOKEN_USED", "CONFIRM_TOKEN_MISMATCH"):
                        replan, replan_meta = _mcp_call_with_meta(
                            "todo_plan_ops",
                            {"ops": ops, "ref_question": ref_q, "caller_id": caller_id, "auto_due_date": True},
                            timeout_sec=15.0,
                        )
                        if replan and replan.get("ok"):
                            new_token = str(((replan.get("data") or {}).get("confirm_token") or "")).strip()
                            if new_token:
                                mcp_apply2, mcp_meta2 = _mcp_call_with_meta(
                                    "todo_apply_ops",
                                    {
                                        "ops": ops,
                                        "ref_question": ref_q,
                                        "confirm_token": new_token,
                                        "caller_id": caller_id,
                                        "idempotency_key": idem,
                                    },
                                    timeout_sec=20.0,
                                )
                                if mcp_apply2 and mcp_apply2.get("ok"):
                                    _refresh_todo_manager_from_disk()
                                    _queue_todo_kb_rebuild_safe()
                                    return jsonify(
                                        {
                                            "success": True,
                                            "message": "已应用",
                                            "mcp": True,
                                            "trace_id": mcp_apply2.get("trace_id"),
                                            "mcp_call": mcp_meta2,
                                        }
                                    )
                                if mcp_apply2 and not mcp_apply2.get("ok"):
                                    err_msg = ((mcp_apply2.get("error") or {}).get("message") or err_msg)
                                    mcp_meta = mcp_meta2
                        elif replan and not replan.get("ok"):
                            err_msg = ((replan.get("error") or {}).get("message") or err_msg)
                            mcp_meta = replan_meta
                    return (
                        jsonify(
                            {
                                "success": False,
                                "error": err_msg,
                                "mcp": True,
                                "trace_id": mcp_apply.get("trace_id"),
                                "mcp_call": mcp_meta,
                            }
                        ),
                        400,
                    )
        tm = current_app.config.get("TODO_MANAGER")
        cat = todo_ai_bridge.build_mutate_ref_catalog_only(tm, ref_q)
        ops = todo_ai_bridge.expand_natural_todo_refs(ops, cat)
        ops, normalize_err = todo_ai_bridge.normalize_todo_ops_for_user_message(tm, ref_q, ops)
        if normalize_err:
            return jsonify({"success": False, "error": normalize_err}), 400
        ops = todo_ai_bridge.enrich_todo_ops_due_dates(ops, ref_q)
        preview, err = todo_ai_bridge.validate_and_describe_ops(tm, ops)
        if err:
            return jsonify({"success": False, "error": err, "preview": preview}), 400
        ok, err_msg = todo_ai_bridge.apply_todo_ops(tm, ops, expand_refs=False)
        if not ok:
            return jsonify({"success": False, "error": err_msg}), 400
        _queue_todo_kb_rebuild_safe()
        return jsonify({"success": True, "message": "已应用"})

    @app.route("/api/local-ai/todo-kb/rebuild", methods=["POST"])
    def local_ai_todo_kb_rebuild():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = _todo_kb_root_dir()
        tm = current_app.config.get("TODO_MANAGER")
        ext = current_app.config.get("TODO_EXTENDED_MANAGER")
        if not root or tm is None:
            return jsonify({"success": False, "error": "TODO_MANAGER 未初始化"}), 400
        body = request.get_json(silent=True) or {}
        run_async = bool(body.get("async", True))
        if run_async:
            job = todo_kb_store.queue_rebuild_all(root, tm, ext, app_config=_app_ai_config())
            return jsonify({"success": True, "queued": True, "job": job})
        result = todo_kb_store.rebuild_all(root, tm, ext, app_config=_app_ai_config())
        return jsonify({"success": True, "queued": False, "result": result})

    @app.route("/api/local-ai/todo-kb/status", methods=["GET"])
    def local_ai_todo_kb_status():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "status": todo_kb_store.get_index_status(_todo_kb_root_dir())})

    @app.route("/api/local-ai/todo-kb/entries", methods=["GET"])
    def local_ai_todo_kb_entries():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "items": todo_kb_store.list_entries(_todo_kb_root_dir())})

    @app.route("/api/local-ai/todo-kb/search", methods=["GET"])
    def local_ai_todo_kb_search():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        query = str(request.args.get("q") or "").strip()
        if not query:
            return jsonify({"success": False, "error": "q 不能为空"}), 400
        try:
            top_k = int(request.args.get("top_k", "6"))
        except ValueError:
            top_k = 6
        context, hits = todo_kb_store.retrieve_for_query(
            _todo_kb_root_dir(),
            query,
            top_k=top_k,
            app_config=_app_ai_config(),
        )
        return jsonify({"success": True, "context": context, "hits": hits})

    @app.route("/api/local-ai/product-compare-kb/rebuild", methods=["POST"])
    def local_ai_product_compare_kb_rebuild():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = _product_compare_kb_root_dir()
        manager = current_app.config.get("PRODUCT_COMPARE_MANAGER")
        if not root or manager is None:
            return jsonify({"success": False, "error": "PRODUCT_COMPARE_MANAGER 未初始化"}), 400
        body = request.get_json(silent=True) or {}
        run_async = bool(body.get("async", True))
        if run_async:
            job = product_compare_kb_store.queue_rebuild_all(root, manager, app_config=_app_ai_config())
            return jsonify({"success": True, "queued": True, "job": job})
        result = product_compare_kb_store.rebuild_all(root, manager, app_config=_app_ai_config())
        return jsonify({"success": True, "queued": False, "result": result})

    @app.route("/api/local-ai/product-compare-kb/status", methods=["GET"])
    def local_ai_product_compare_kb_status():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "status": product_compare_kb_store.get_index_status(_product_compare_kb_root_dir())})

    @app.route("/api/local-ai/product-compare-kb/entries", methods=["GET"])
    def local_ai_product_compare_kb_entries():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "items": product_compare_kb_store.list_entries(_product_compare_kb_root_dir())})

    @app.route("/api/local-ai/product-compare-kb/search", methods=["GET"])
    def local_ai_product_compare_kb_search():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        query = str(request.args.get("q") or "").strip()
        if not query:
            return jsonify({"success": False, "error": "q 不能为空"}), 400
        try:
            top_k = int(request.args.get("top_k", "6"))
        except ValueError:
            top_k = 6
        context, hits = product_compare_kb_store.retrieve_for_query(
            _product_compare_kb_root_dir(),
            query,
            top_k=top_k,
            app_config=_app_ai_config(),
        )
        return jsonify({"success": True, "context": context, "hits": hits})

    @app.route("/api/knowledge/entry", methods=["GET"])
    def knowledge_get():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        path = request.args.get("path", "")
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_get_entry", {"path": path}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库查询失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        meta = knowledge_store.get_meta(path, root_dir=root)
        return jsonify({"success": True, "in_knowledge": meta is not None, "meta": meta})

    @app.route("/api/knowledge/list", methods=["GET"])
    def knowledge_list():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        try:
            limit = request.args.get("limit", type=int)
        except Exception:
            limit = None
        try:
            offset = int(request.args.get("offset", "0") or 0)
        except Exception:
            offset = 0
        query = str(request.args.get("q") or "").strip()
        problem_first = str(request.args.get("problem_first", "0")).strip().lower() in ("1", "true", "yes", "on")
        if _use_mcp_bridge():
            mcp_args = {"offset": offset, "problem_first": problem_first, "q": query}
            if limit is not None:
                mcp_args["limit"] = limit
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_list_entries", mcp_args, timeout_sec=10.0)
            if mcp_res and mcp_res.get("ok"):
                page = mcp_res.get("data") or {}
                return jsonify({"success": True, **page, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库列表失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        page = knowledge_store.list_entries_page(
            root,
            limit=limit,
            offset=offset,
            problem_first=problem_first,
            query=query,
        )
        return jsonify({"success": True, **page})

    @app.route("/api/knowledge/scan", methods=["POST"])
    def knowledge_scan():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        body = request.get_json(silent=True) or {}
        run_async = bool(body.get("async", True))
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_scan_files", {"async": run_async}, timeout_sec=20.0)
            if mcp_res and mcp_res.get("ok"):
                return jsonify({"success": True, **(mcp_res.get("data") or {}), "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库扫描失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            if run_async:
                job = knowledge_store.queue_scan_files(root)
                return jsonify({"success": True, "queued": True, "job": job})
            result = knowledge_store.scan_files(root)
            return jsonify({"success": True, "result": result})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/settings", methods=["GET"])
    def knowledge_settings_get():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        return jsonify({"success": True, "settings": knowledge_store.get_scan_settings()})

    @app.route("/api/knowledge/root-folders", methods=["GET"])
    def knowledge_root_folders():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        items = knowledge_store.list_scan_root_dirs(root)
        if current_app.config.get('FILE_LIBRARY_POLICY') is not None:
            directory = file_library.resolve(current_app.config, kind='directory')
            allowed = {child.name for child in file_library.children(current_app.config, '', directory)
                       if child.is_dir()}
            items = [item for item in items if item['path'] in allowed]
        return jsonify(success=True, items=items)

    @app.route("/api/knowledge/settings", methods=["PUT"])
    def knowledge_settings_put():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        body = request.get_json(silent=True) or {}
        raw_dirs = body.get("scan_excluded_dirs")
        if raw_dirs is None:
            excluded_dirs = []
        elif isinstance(raw_dirs, list):
            excluded_dirs = [str(item or "") for item in raw_dirs]
        elif isinstance(raw_dirs, str):
            excluded_dirs = raw_dirs.splitlines()
        else:
            return jsonify({"success": False, "error": "scan_excluded_dirs 必须为数组或文本"}), 400
        excluded_dirs = [str(item or "").replace("\\", "/").strip("/").split("/", 1)[0] for item in excluded_dirs]
        settings = knowledge_store.update_scan_settings(excluded_dirs=excluded_dirs)
        return jsonify({"success": True, "settings": settings})

    @app.route("/api/knowledge/preview", methods=["GET"])
    def knowledge_preview():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        path = str(request.args.get("path") or "").strip()
        if not root or not path:
            return jsonify({"success": False, "error": "参数无效"}), 400
        checked_path = None
        if current_app.config.get('FILE_LIBRARY_POLICY') is not None:
            checked_path = file_library.resolve(current_app.config, path, kind='file')
        elif _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_preview_entry", {"path": path}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库预览失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            if checked_path is None:
                item = knowledge_store.preview_entry(root, path)
            else:
                relative = checked_path.relative_to(Path(root).resolve()).as_posix()
                item = knowledge_store.preview_file(checked_path, relative)
            return jsonify({"success": True, "item": item})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/bulk-index", methods=["POST"])
    def knowledge_bulk_index():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        body = request.get_json(silent=True) or {}
        folder_path = str(body.get("folder_path") or "").strip()
        paths = body.get("paths") or []
        if not isinstance(paths, list):
            return jsonify({"success": False, "error": "paths 必须为数组"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_bulk_index",
                {"folder_path": folder_path, "paths": paths},
                timeout_sec=20.0,
            )
            if mcp_res and mcp_res.get("ok"):
                return jsonify({"success": True, **(mcp_res.get("data") or {}), "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库批量索引失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        if folder_path:
            try:
                result = knowledge_store.queue_folder_entries(
                    root,
                    folder_path,
                    app_config=_app_ai_config(),
                )
                return jsonify({"success": True, **result})
            except ValueError as e:
                return jsonify({"success": False, "error": str(e)}), 400

        queued = []
        errors = []
        for raw_path in paths:
            path = str(raw_path or "").strip()
            if not path:
                continue
            try:
                queued.append(knowledge_store.queue_entry(root, path, app_config=_app_ai_config()))
            except ValueError as e:
                errors.append({"path": path, "error": str(e)})
        return jsonify({
            "success": True,
            "queued_count": len(queued),
            "error_count": len(errors),
            "items": queued,
            "errors": errors,
        })

    @app.route("/api/knowledge/entry", methods=["POST"])
    def knowledge_set():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        body = request.get_json(silent=True) or {}
        path = body.get("path", "")
        tags = body.get("tags")
        note = body.get("note", "")
        run_async = bool(body.get("async", True))
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_set_entry",
                {"path": path, "tags": tags, "note": note or "", "async": run_async},
                timeout_sec=20.0,
            )
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库写入失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            if run_async:
                ent = knowledge_store.queue_entry(root, path, tags=tags, note=note or "", app_config=_app_ai_config())
                return jsonify({"success": True, "queued": True, "entry": ent, "job": ent.get("latest_job")})
            ent = knowledge_store.set_entry(root, path, tags=tags, note=note or "", app_config=_app_ai_config())
            return jsonify({"success": True, "entry": ent})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/entry", methods=["DELETE"])
    def knowledge_delete():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        path = request.args.get("path", "")
        if not root or not path:
            return jsonify({"success": False, "error": "参数无效"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_remove_entry", {"path": path}, timeout_sec=10.0)
            if mcp_res and mcp_res.get("ok"):
                return jsonify({"success": True, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库删除失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            knowledge_store.remove_entry(root, path)
            return jsonify({"success": True})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/rebuild", methods=["POST"])
    def knowledge_rebuild():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        body = request.get_json(silent=True) or {}
        path = str(body.get("path") or "").strip()
        run_async = bool(body.get("async", True))
        if not root or not path:
            return jsonify({"success": False, "error": "参数无效"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_rebuild_entry",
                {"path": path, "async": run_async},
                timeout_sec=20.0,
            )
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库重建失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            if run_async:
                entry = knowledge_store.queue_rebuild_entry(root, path, app_config=_app_ai_config())
                return jsonify({"success": True, "queued": True, "entry": entry, "job": entry.get("latest_job")})
            entry = knowledge_store.rebuild_entry(root, path, app_config=_app_ai_config())
            return jsonify({"success": True, "entry": entry})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/jobs", methods=["GET"])
    def knowledge_jobs():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        limit = request.args.get("limit", "50")
        try:
            limit_value = int(limit)
        except ValueError:
            limit_value = 50
        source_type = (request.args.get("source_type") or "").strip() or None
        source_key = (request.args.get("source_key") or "").strip() or None
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_list_jobs",
                {"limit": limit_value, "source_type": source_type or "", "source_key": source_key or ""},
                timeout_sec=8.0,
            )
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库任务列表失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        items = knowledge_store.list_jobs(root, limit=limit_value, source_type=source_type, source_key=source_key)
        return jsonify({"success": True, "items": items})

    @app.route("/api/knowledge/job/<job_id>", methods=["GET"])
    def knowledge_job_detail(job_id: str):
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_get_job", {"id": job_id}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                if not data.get("found"):
                    return jsonify({"success": False, "error": "job 不存在", "mcp": True, "mcp_call": mcp_meta}), 404
                return jsonify({"success": True, "item": data.get("item"), "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库任务查询失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        item = knowledge_store.get_job(job_id)
        if not item:
            return jsonify({"success": False, "error": "job 不存在"}), 404
        return jsonify({"success": True, "item": item})

    @app.route("/api/knowledge/status", methods=["GET"])
    def knowledge_status():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_index_status", {}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                return jsonify({"success": True, "status": mcp_res.get("data") or {}, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识库状态查询失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        return jsonify({"success": True, "status": knowledge_store.get_index_status(root)})

    @app.route("/api/knowledge/snippets", methods=["GET"])
    def knowledge_snippet_list():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_list_snippets", {}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识片段列表失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        return jsonify({"success": True, "items": knowledge_store.list_snippets(root)})

    @app.route("/api/knowledge/snippet", methods=["POST"])
    def knowledge_snippet_add():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        body = request.get_json(silent=True) or {}
        if not root:
            return jsonify({"success": False, "error": "未设置根目录"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_add_snippet",
                {
                    "text": str(body.get("text") or ""),
                    "title": str(body.get("title") or ""),
                    "tags": body.get("tags"),
                    "note": str(body.get("note") or ""),
                },
                timeout_sec=15.0,
            )
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识片段新增失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            item = knowledge_store.add_snippet(
                root,
                str(body.get("text") or ""),
                title=str(body.get("title") or ""),
                tags=body.get("tags"),
                note=str(body.get("note") or ""),
                app_config=_app_ai_config(),
            )
            return jsonify({"success": True, "item": item})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/snippet", methods=["PUT"])
    def knowledge_snippet_update():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        body = request.get_json(silent=True) or {}
        snippet_id = str(body.get("id") or "").strip()
        if not root or not snippet_id:
            return jsonify({"success": False, "error": "参数无效"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta(
                "kb_update_snippet",
                {
                    "id": snippet_id,
                    "text": str(body.get("text") or ""),
                    "title": str(body.get("title") or ""),
                    "tags": body.get("tags"),
                    "note": str(body.get("note") or ""),
                },
                timeout_sec=15.0,
            )
            if mcp_res and mcp_res.get("ok"):
                data = mcp_res.get("data") or {}
                return jsonify({"success": True, **data, "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识片段更新失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        try:
            item = knowledge_store.update_snippet(
                root,
                snippet_id,
                text=str(body.get("text") or ""),
                title=str(body.get("title") or ""),
                tags=body.get("tags"),
                note=str(body.get("note") or ""),
                app_config=_app_ai_config(),
            )
            return jsonify({"success": True, "item": item})
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400

    @app.route("/api/knowledge/snippet", methods=["DELETE"])
    def knowledge_snippet_delete():
        if not _auth_ok():
            return jsonify({"success": False, "error": "未登录"}), 401
        root = current_app.config.get("ROOT_DIR")
        snippet_id = str(request.args.get("id") or "").strip()
        if not root or not snippet_id:
            return jsonify({"success": False, "error": "参数无效"}), 400
        if _use_mcp_bridge():
            mcp_res, mcp_meta = _mcp_call_with_meta("kb_remove_snippet", {"id": snippet_id}, timeout_sec=8.0)
            if mcp_res and mcp_res.get("ok"):
                return jsonify({"success": True, **(mcp_res.get("data") or {}), "mcp": True, "trace_id": mcp_res.get("trace_id"), "mcp_call": mcp_meta})
            if mcp_res and not mcp_res.get("ok"):
                err = (mcp_res.get("error") or {}).get("message") or "MCP 知识片段删除失败"
                return jsonify({"success": False, "error": err, "mcp": True, "mcp_call": mcp_meta}), 400
        knowledge_store.remove_snippet(root, snippet_id)
        return jsonify({"success": True})
