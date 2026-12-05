"""Translate between the editor's chat messages and the Anthropic Messages API."""

import json
import re

from .assistant_stream import EventStream


def image_block(part):
    url = part["image_url"]["url"]
    if url.startswith("data:"):
        match = re.fullmatch(r"data:(image/[^;,]+);base64,([A-Za-z0-9+/=]+)", url)
        if not match:
            raise ValueError("Invalid image attachment")
        media_type, data = match.groups()
        source = {"type": "base64", "media_type": media_type, "data": data}
    else:
        source = {"type": "url", "url": url}
    return {"type": "image", "source": source}


def content_blocks(content):
    if isinstance(content, list):
        return [image_block(part) if part["type"] == "image_url" else part for part in content]
    return [{"type": "text", "text": content}] if content else []


def messages_payload(body):
    messages = []
    system = []
    for message in body["messages"]:
        role = message["role"]
        if role == "system":
            system.extend(content_blocks(message["content"]))
            continue
        if role == "tool":
            role = "user"
            content = [{"type": "tool_result", "tool_use_id": message["tool_call_id"],
                        "content": message["content"]}]
        else:
            content = message.get("anthropic_blocks")
            if content is None:
                content = content_blocks(message["content"])
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(content)
        else:
            messages.append({"role": role, "content": list(content)})

    payload = {**body, "messages": messages, "max_tokens": 16384}
    if system:
        payload["system"] = system
    if "tools" in body:
        payload["tools"] = [
            {"name": fn["name"], "description": fn["description"], "input_schema": fn["parameters"]}
            for fn in (entry["function"] for entry in body["tools"])
        ]
    return payload


def completion_message(data):
    blocks = data["content"]
    calls = [
        {"type": "function", "id": block["id"],
         "function": {"name": block["name"], "arguments": json.dumps(block["input"], ensure_ascii=False)}}
        for block in blocks if block["type"] == "tool_use"
    ]
    return {"content": blocks, "tool_calls": calls, "anthropic_blocks": blocks}


class MessagesStream(EventStream):
    def __init__(self):
        super().__init__()
        self.blocks = {}
        self.inputs = {}
        self.error = None

    def consume(self, event):
        kind = event["type"]
        if kind in ("content_block_start", "content_block_delta", "content_block_stop"):
            index = event["index"]
            if type(index) is not int or not 0 <= index < 128:
                raise ValueError("Invalid content block index")
        if kind == "content_block_start":
            self.blocks[index] = event["content_block"]
        elif kind == "content_block_delta":
            block = self.blocks[index]
            delta = event["delta"]
            if delta["type"] == "input_json_delta":
                fragment = delta["partial_json"]
                self.inputs.setdefault(index, []).append(fragment)
                self.chars += len(fragment)
            else:
                field = {"text_delta": "text", "thinking_delta": "thinking",
                         "signature_delta": "signature"}.get(delta["type"])
                if field is not None:
                    block[field] = block.get(field, "") + delta[field]
                    if field == "text":
                        self.chars += len(delta[field])
        elif kind == "content_block_stop":
            if index in self.inputs:
                self.blocks[index]["input"] = json.loads("".join(self.inputs.pop(index)))
        elif kind == "message_delta":
            self.complete = event["delta"].get("stop_reason") in ("end_turn", "tool_use", "stop_sequence")
        elif kind == "error":
            self.error = event["error"]

    def result(self):
        self.feed(b"\n\n")
        if self.error:
            return json.dumps({"type": "error", "error": self.error}).encode()
        if self.invalid or not self.complete or self.inputs:
            return b"{}"
        return json.dumps({"type": "message", "content": [self.blocks[i] for i in sorted(self.blocks)]}).encode()
