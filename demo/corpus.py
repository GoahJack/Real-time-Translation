"""演示用英文对话语料（模拟 Claude 的回复）。"""

from __future__ import annotations

PAIRS: list[tuple[str, str]] = [
    ("Sure, let's debug it together. What error do you see?", "当然，我们一起调试。你看到什么报错？"),
    ("The module is not installed in this virtual environment.", "这个虚拟环境里没有安装该模块。"),
    ("Try running pip install requests and then restart the script.", "试试运行 pip install requests，然后重启脚本。"),
    ("I think the problem is your Python version is too old.", "我觉得问题在于你的 Python 版本太旧了。"),
    ("Copy the full traceback here so I can read it.", "把完整报错贴过来，我看一下。"),
    ("That should work. Let me know if it still fails.", "这样应该可以了。如果还是不行告诉我。"),
    ("Your code looks correct, but the path is wrong.", "你的代码没问题，但是路径写错了。"),
    ("Let's write a small test first to confirm the behavior.", "我们先写个小测试确认一下行为。"),
    ("Great question. Short answer: yes, it is safe.", "好问题。简单回答：是的，安全。"),
    ("Can you paste the screenshot of the settings page?", "能把设置页面的截图贴过来吗？"),
]

_LOOKUP = {en: zh for en, zh in PAIRS}


def translate_line(line: str) -> str:
    """把演示语料翻成中文；未知句子给出可识别的假译文。"""
    text = line.strip()
    if text in _LOOKUP:
        return _LOOKUP[text]
    for en, zh in PAIRS:
        if text and (text in en or en in text):
            return zh
    return f"（假翻译）{text}"


def translate_block(text: str) -> str:
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        out.append(translate_line(line))
    return "\n".join(out)
