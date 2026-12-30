#!/usr/bin/env python3
"""检查一个 lane 的结果：里面要有一个带 findings 或 verdicts 数组的 JSON 对象。

用法：check-output.py <结果文件>

JSON 前后有别的文字或 markdown 围栏时，把 JSON 挑出来写回原文件，原文留在同名的 .raw。
退出码：0 能用；1 不能用（没有 JSON、被截断、引号没转义等），文件不动。
"""
import json
import re
import sys
from pathlib import Path


def find_result(text):
    """有好几个时取最后一个不空的，都空才取空的：{"findings":[]} 可能只是它在说明里提到的。"""
    decoder = json.JSONDecoder()
    found = None
    start = text.find("{")
    while start != -1:
        try:
            value, end = decoder.raw_decode(text, start)
        except ValueError:
            # 看着是 JSON 却解析不了，多半就是坏掉的结果。不能再往它里面找：
            # 正文里引用的 {"findings":[]} 会被当成结果，真正的问题就丢了。
            if re.match(r'\{\s*"', text[start:]):
                return None
            value, end = None, start + 1
        if isinstance(value, dict) and any(isinstance(value.get(key), list) for key in ("findings", "verdicts")):
            if found is None or any(isinstance(item, list) and item for item in value.values()):
                found = value
        start = text.find("{", end)
    return found


def main():
    path = Path(sys.argv[1])
    text = path.read_text(encoding="utf-8", errors="replace")
    result = find_result(text)
    if result is None:
        return 1
    try:
        json.loads(text)
    except ValueError:
        path.with_suffix(".raw").write_text(text, encoding="utf-8")
        path.write_text(json.dumps(result, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
