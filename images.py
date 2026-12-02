"""为每篇文章生成一张与内容匹配的封面图。

设计原则：
- 图上的文字、图标全部来自文章本身（标题、场景、步骤），不联网抓图，
  避免版权问题，也避免图库图和内容对不上。
- 中文用系统自带字体（msyh / simhei），Linux 上退回常见路径。
- 头条推荐 16:9 或 4:3，这里出 1280x720。
"""

import json
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - 缺依赖时静默降级
    Image = None


ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "images"

# 每个场景一组主题色与图标符号，让配图和内容气质一致
SCENE_STYLE = {
    "两小时会议记录，用 AI 十分钟整理成纪要": ("会议", "\u2630", (34, 66, 120), (86, 148, 230)),
    "周报不用硬编，用 AI 把你的一周捋顺": ("周报", "\u270e", (48, 84, 72), (108, 196, 148)),
    # 长文档用蓝紫：和"表达"(紫)、"核实"(品红)同区但明度拉开，避免和橙系冲突
    "一份 PDF 太长看不完，让 AI 先给你三条结论": ("长文档", "\u2331", (44, 44, 88), (124, 128, 232)),
    "把一段大白话，改成能发出去的正式通知": ("表达", "\u2709", (60, 52, 96), (150, 132, 232)),
    "简历投出去没回音，先用 AI 做个自查": ("简历", "\u21a9", (44, 74, 92), (104, 172, 210)),
    # 表格用金色系：色相 45，和长文档(25)、提问(32)在明度与饱和度上区分
    "做表格不会用公式，直接告诉 AI 你要什么结果": ("表格", "\u25a6", (62, 56, 26), (206, 176, 72)),
    "不会写提示词也没关系，先把这四件事说清楚": ("提问", "\u26a1", (96, 44, 22), (232, 112, 52)),
    "要查资料又怕它编，三个动作降低出错率": ("核实", "\u2713", (66, 46, 66), (200, 130, 190)),
    # 演示类：暖橙偏棕，和蓝绿系拉开距离，视觉上更接近"舞台/展示"
    # 演示用正红：和"提问"的橙黄拉开色相，信息流里更容易一眼区分
    "用 WPS AI 做汇报 PPT，半小时出初稿": ("演示", "\u25b6", (76, 30, 40), (226, 96, 110)),
    # 报表面向数据，用深青绿：和"简历"的天蓝、"表格"的薄荷绿都区分得开
    "合并 12 张月报，用 WPS AI 一次算完": ("报表", "\u25a6", (22, 66, 76), (86, 200, 186)),
}

# 封面底部标语：不放「普通人」这类自我标签，改成对读者有用的承诺
FOOTER_TEXT = "实操步骤 · 可复制的提示词 · 配套工具"

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def _font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _dot(draw, cx, cy, radius, fill):
    """用实心圆点代替字体图标，避免符号在部分字体里显示成方块。"""
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=fill)


def _wrap(text, font, max_width, draw):
    """按像素宽度折行，返回行列表。"""
    lines, current = [], ""
    for char in text:
        trial = current + char
        width = draw.textbbox((0, 0), trial, font=font)[2]
        if width > max_width and current:
            lines.append(current)
            current = char
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


BREAK_CHARS = "，。、；：！？,.;:!?"


def _wrap_title(text, font, max_width, draw):
    """标题折行时优先在标点后断开，实在放不下才按字符硬切。"""
    pieces, current = [], ""
    for char in text:
        current += char
        if char in BREAK_CHARS:
            pieces.append(current)
            current = ""
    if current:
        pieces.append(current)

    lines, line = [], ""
    for piece in pieces:
        trial = line + piece
        if draw.textbbox((0, 0), trial, font=font)[2] <= max_width or not line:
            line = trial
        else:
            lines.append(line)
            line = piece
        # 单行仍然超宽时，按字符继续切
        while draw.textbbox((0, 0), line, font=font)[2] > max_width:
            cut = len(line)
            while cut > 1 and draw.textbbox((0, 0), line[:cut], font=font)[2] > max_width:
                cut -= 1
            lines.append(line[:cut])
            line = line[cut:]
    if line:
        lines.append(line)
    return [ln.strip() for ln in lines if ln.strip()]


def _image_style():
    """读取复盘给出的图片风格，决定封面强调哪类信息。"""
    path = ROOT / "storage" / "content_advice.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    style = data.get("image_style") or ""
    return style if isinstance(style, str) else ""


def build_cover(article, scene_title, out_path=None):
    """按文章内容画一张 1280x720 的封面。返回图片路径。"""
    if Image is None:
        return None

    label, glyph, dark, accent = SCENE_STYLE.get(
        scene_title, ("AI", "\u2726", (32, 40, 60), (100, 140, 220))
    )

    width, height = 1280, 720
    img = Image.new("RGB", (width, height), dark)
    draw = ImageDraw.Draw(img)

    # 背景：深色底 + 右下角一圈渐变光斑，避免纯色单调
    for i in range(240):
        radius = 520 - i * 2
        alpha_color = tuple(
            int(dark[c] + (accent[c] - dark[c]) * (i / 260.0)) for c in range(3)
        )
        draw.ellipse(
            [width - radius + 120, height - radius + 130, width + 120, height + 130],
            fill=None,
            outline=alpha_color,
            width=2,
        )

    # 左侧主题色竖条，告诉读者这篇属于哪个场景
    draw.rectangle([0, 0, 14, height], fill=accent)

    title_font = _font(64)
    label_font = _font(30)
    body_font = _font(34)

    # 顶部场景标签（圆点 + 文字，不用字形图标）
    _dot(draw, 92, 92, 9, accent)
    draw.text((114, 66), label, font=label_font, fill=accent)

    # 主标题，最多折成三行
    title_text = article.splitlines()[0].lstrip("# ").strip()
    lines = _wrap_title(title_text, title_font, width - 220, draw)
    y = 150
    for line in lines[:3]:
        draw.text((80, y), line, font=title_font, fill=(255, 255, 255))
        y += 88

    # 正文首句，作为副标题。按标点折行，避免句号被挤到下一行开头。
    # 图片风格为"放大痛点场景描述"时多留一行，为"突出工具与结果"时只留一行更聚焦
    style_hint = _image_style()
    max_subtitle_lines = 1 if "突出工具名" in style_hint or "突出工具" in style_hint else 2
    body_lines = [ln for ln in article.splitlines()[1:] if ln.strip()]
    if body_lines:
        subtitle = _wrap_title(body_lines[0].strip(), body_font, width - 220, draw)[:max_subtitle_lines]
        subtitle = [ln.strip("，。、；：！？,.;:!? ") for ln in subtitle]
        y += 16
        for line in subtitle:
            draw.text((80, y), line, font=body_font, fill=(198, 206, 224))
            y += 50

    # 底部提示条
    draw.rectangle([80, height - 92, width - 80, height - 90], fill=accent)
    draw.text(
        (80, height - 78),
        FOOTER_TEXT,
        font=_font(28),
        fill=(168, 178, 200),
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if out_path is None:
        out_path = OUTPUT_DIR / f"cover_{abs(hash(title_text)) % 10**8}.png"
    img.save(out_path, "PNG")
    return str(out_path)


def build_body_image(article, scene_title, out_path=None):
    """正文插图：把这篇的三个步骤画成卡片，放在文中穿插。"""
    if Image is None:
        return None
    label, glyph, dark, accent = SCENE_STYLE.get(
        scene_title, ("AI", "\u2726", (32, 40, 60), (100, 140, 220))
    )
    headings = [ln[2:].strip() for ln in article.splitlines() if ln.startswith("## ")][:3]
    if not headings:
        return None
    width = 1080
    height = 160 + len(headings) * 108
    img = Image.new("RGB", (width, height), (246, 247, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, 10], fill=accent)
    _dot(draw, 62, 66, 8, accent)
    draw.text((84, 40), f"{label} · 三步走", font=_font(34), fill=tuple(dark))
    step_font = _font(32)
    num_font = _font(30)
    y = 140
    for index, heading in enumerate(headings, 1):
        draw.ellipse([48, y - 4, 92, y + 40], fill=accent)
        draw.text((60, y + 2), str(index), font=num_font, fill=(255, 255, 255))
        draw.text((110, y), heading, font=step_font, fill=(40, 46, 60))
        y += 108
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if out_path is None:
        out_path = OUTPUT_DIR / f"steps_{abs(hash(''.join(headings))) % 10**8}.png"
    img.save(out_path, "PNG")
    return str(out_path)


if __name__ == "__main__":
    import sys

    article = "# 两小时会议记录，用 AI 十分钟整理成纪要\n\n开完两个小时的会，录音一大段。"
    print(build_cover(article, "两小时会议记录，用 AI 十分钟整理成纪要"))