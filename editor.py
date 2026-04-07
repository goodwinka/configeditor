#!/usr/bin/env python3
"""
Generic JSON config file editor.
Handles files where JSON is stored as a quoted/escaped string (Unity-style serialization).
Run: python3 editor.py [file_path]
Then open http://localhost:5000 in your browser.
"""

import json
import os
import sys
import copy
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

state = {
    "filepath": None,
    "data": None,
    "fmt": None,  # "plain" | "string_wrapped" | "object_key"
}


def detect_and_parse(content: str):
    """
    Detect file format and parse JSON.
    Handles four formats:
      - plain JSON: {...} or [...]
      - string-wrapped: "<escaped json>" (the whole file is a JSON string)
      - object-key: {"<escaped json>": ...} (inner JSON used as object key)
      - bare-key: {"<escaped json>"} (inner JSON as object key with no value)
    Returns (data, fmt).
    """
    content = content.strip()

    # Format: plain JSON string literal — entire file is a quoted JSON string
    if content.startswith('"'):
        inner_str = json.loads(content)   # unescape the string
        data = json.loads(inner_str)      # parse the inner JSON
        return data, "string_wrapped"

    # Format: regular JSON object or array
    try:
        data = json.loads(content)

        # Check if it's an object where the only key is itself escaped JSON
        if isinstance(data, dict) and len(data) == 1:
            key = next(iter(data))
            if key.strip().startswith(("{", "[")):
                try:
                    inner_data = json.loads(key)
                    return inner_data, "object_key"
                except Exception:
                    pass

        return data, "plain"

    except json.JSONDecodeError:
        pass

    # Format: bare-key — {"<escaped json>"} with no colon or value.
    # Some engines (e.g. Unity) serialize this way.  The outer braces wrap a
    # single JSON string that itself contains the real data.
    if content.startswith('{') and content.endswith('}'):
        inner = content[1:-1].strip()
        if inner.startswith('"'):
            inner_str = json.loads(inner)   # unescape the string
            data = json.loads(inner_str)    # parse the inner JSON
            return data, "bare_key"

    raise json.JSONDecodeError("Unrecognised file format", content, 0)


def serialize_back(data, fmt: str) -> str:
    """Re-serialize data to the original file format."""
    inner_json = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    if fmt == "string_wrapped":
        return json.dumps(inner_json, ensure_ascii=False)
    if fmt == "object_key":
        return json.dumps({inner_json: ""}, ensure_ascii=False)
    if fmt == "bare_key":
        return '{' + json.dumps(inner_json, ensure_ascii=False) + '}'
    return inner_json


@app.route("/")
def index():
    return render_template("index.html", filepath=state["filepath"])


@app.route("/api/open", methods=["POST"])
def api_open():
    filepath = request.json.get("filepath", "").strip()
    if not filepath:
        return jsonify({"error": "No path provided"}), 400
    if not os.path.isfile(filepath):
        return jsonify({"error": f"File not found: {filepath}"}), 404
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        data, fmt = detect_and_parse(content)
        state["filepath"] = filepath
        state["data"] = data
        state["fmt"] = fmt
        return jsonify({"ok": True, "fmt": fmt, "data": data})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/data", methods=["GET"])
def api_data():
    if state["data"] is None:
        return jsonify({"error": "No file loaded"}), 400
    return jsonify({"data": state["data"], "fmt": state["fmt"], "filepath": state["filepath"]})


@app.route("/api/set", methods=["POST"])
def api_set():
    """Set a value at a given path."""
    if state["data"] is None:
        return jsonify({"error": "No file loaded"}), 400
    body = request.json
    path = body.get("path", [])
    new_value = body.get("value")

    try:
        if not path:
            state["data"] = new_value
        else:
            node = state["data"]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = new_value
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/save", methods=["POST"])
def api_save():
    if state["data"] is None:
        return jsonify({"error": "No file loaded"}), 400
    body = request.json or {}
    filepath = body.get("filepath") or state["filepath"]
    if not filepath:
        return jsonify({"error": "No filepath"}), 400
    try:
        content = serialize_back(state["data"], state["fmt"])
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        state["filepath"] = filepath
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/parse_nested", methods=["POST"])
def api_parse_nested():
    """Parse a nested JSON string into structured data."""
    value = request.json.get("value", "")
    try:
        data = json.loads(value)
        return jsonify({"ok": True, "data": data})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/serialize_nested", methods=["POST"])
def api_serialize_nested():
    """Serialize structured data back to a JSON string."""
    data = request.json.get("data")
    try:
        result = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        return jsonify({"ok": True, "value": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/browse", methods=["POST"])
def api_browse():
    """List directory contents for the file browser dialog."""
    path = request.json.get("path", "").strip()
    if not path:
        path = os.path.expanduser("~")
    # If given a file path, start from its directory
    if os.path.isfile(path):
        path = os.path.dirname(path)
    # Walk up until we find a valid directory
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            path = os.path.expanduser("~")
            break
        path = parent
    try:
        names = os.listdir(path)
        entries = []
        for name in names:
            if name.startswith('.'):
                continue
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            if is_dir or not name.startswith('.'):
                entries.append({"name": name, "is_dir": is_dir, "path": full})
        entries.sort(key=lambda e: (0 if e["is_dir"] else 1, e["name"].lower()))
        parent_dir = os.path.dirname(path)
        return jsonify({
            "ok": True,
            "current": path,
            "parent": parent_dir if parent_dir != path else None,
            "entries": entries
        })
    except PermissionError:
        return jsonify({"error": "Permission denied"}), 403
    except Exception as e:
        return jsonify({"error": str(e)}), 400


if __name__ == "__main__":
    if len(sys.argv) > 1:
        filepath = sys.argv[1]
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            data, fmt = detect_and_parse(content)
            state["filepath"] = filepath
            state["data"] = data
            state["fmt"] = fmt
            print(f"Loaded: {filepath} (format: {fmt})")
        except Exception as e:
            print(f"Warning: could not load {filepath}: {e}")

    print("\nOpen http://localhost:5000 in your browser\n")
    app.run(debug=False, host="0.0.0.0", port=5000)
