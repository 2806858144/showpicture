"""Incrementally decode Chat Completions SSE records without displaying private reasoning."""

import json


class EventStream:
    def __init__(self):
        self.pending = bytearray()
        self.lines = []
        self.complete = False
        self.invalid = False
        self.chars = 0

    def feed(self, data):
        self.pending.extend(data)
        records = self.pending.split(b"\n")
        self.pending = bytearray(records.pop())
        for line in records:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                self.lines.append(line[5:].lstrip())
            elif not line and self.lines:
                event = b"\n".join(self.lines)
                self.lines.clear()
                if event != b"[DONE]":
                    try:
                        self.consume(json.loads(event))
                    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
                        self.invalid = True


class CompletionStream(EventStream):
    def __init__(self):
        super().__init__()
        self.content = []
        self.calls = {}

    def consume(self, event):
        if "error" in event:
            raise ValueError("Stream error")
        for choice in event["choices"]:
            if choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta") or {}
            part = delta.get("content") or ""
            self.content.append(part)
            self.chars += len(part)
            for piece in delta.get("tool_calls") or []:
                index = piece["index"]
                if type(index) is not int or not 0 <= index < 16:
                    raise ValueError("Invalid tool index")
                call = self.calls.setdefault(
                    index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
                )
                call["id"] += piece.get("id") or ""
                fn = piece.get("function") or {}
                for key in ("name", "arguments"):
                    fragment = fn.get(key) or ""
                    call["function"][key] += fragment
                    self.chars += len(fragment)
            if choice.get("finish_reason"):
                self.complete = choice["finish_reason"] in ("stop", "tool_calls")

    def result(self):
        self.feed(b"\n\n")
        if self.invalid or not self.complete:
            return b"{}"
        message = {"content": "".join(self.content)}
        if self.calls:
            message["tool_calls"] = [self.calls[i] for i in sorted(self.calls)]
        return json.dumps({"choices": [{"message": message}]}).encode()
