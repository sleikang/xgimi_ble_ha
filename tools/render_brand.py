"""从 APK 的矢量图标 (ic_xgimi_launcher.xml) 重新渲染品牌图。

Android VectorDrawable 只有 4 段 path（黑色 X）+ 一个圆角矩形底，
这里用最小解析器把 M/L/C/Z 命令拍平成多边形，再用 PIL 高倍超采样绘制。
"""

import math
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw

SRC = Path(
    r"C:\Users\sleik\AppData\Local\Doubao\User Data\Default\.doubao\agent_mode\workspace"
    r"\.sessions\38457533539691266\agents\m_0cwGBmQ69ob\work\apk_res\res\drawable\ic_xgimi_launcher.xml"
)
OUT = Path(r"C:\Users\sleik\Doubao\chats\2026-12-01\new-chat\xgimi_ble\custom_components\xgimi_ble\brand")

NS = "{http://schemas.android.com/apk/res/android}"
SS = 8  # 超采样倍数


def flatten_path(data: str, steps: int = 24) -> list[tuple[float, float]]:
    """解析 M/L/C 绝对坐标路径，返回多边形顶点。"""
    tokens = re.findall(r"[MLCZHVmlczhv]|-?\d+(?:\.\d+)?", data)
    pts: list[tuple[float, float]] = []
    i = 0
    cur = (0.0, 0.0)
    while i < len(tokens):
        cmd = tokens[i]
        i += 1
        if cmd in "Zz":
            break
        if cmd == "M":
            cur = (float(tokens[i]), float(tokens[i + 1]))
            pts.append(cur)
            i += 2
        elif cmd == "L":
            cur = (float(tokens[i]), float(tokens[i + 1]))
            pts.append(cur)
            i += 2
        elif cmd in "Vv":
            cur = (cur[0], float(tokens[i]))
            pts.append(cur)
            i += 1
        elif cmd in "Hh":
            cur = (float(tokens[i]), cur[1])
            pts.append(cur)
            i += 1
        elif cmd == "C":
            x1, y1, x2, y2, x3, y3 = (float(v) for v in tokens[i : i + 6])
            i += 6
            p0 = cur
            for n in range(1, steps + 1):
                t = n / steps
                x = (
                    (1 - t) ** 3 * p0[0]
                    + 3 * (1 - t) ** 2 * t * x1
                    + 3 * (1 - t) * t**2 * x2
                    + t**3 * x3
                )
                y = (
                    (1 - t) ** 3 * p0[1]
                    + 3 * (1 - t) ** 2 * t * y1
                    + 3 * (1 - t) * t**2 * y2
                    + t**3 * y3
                )
                pts.append((x, y))
            cur = (x3, y3)
        else:
            raise ValueError(f"不支持的命令 {cmd}")
    return pts


def load_shapes() -> list[list[tuple[float, float]]]:
    tree = ET.parse(SRC)
    shapes: list[list[tuple[float, float]]] = []
    for path in tree.iter("path"):
        fill = path.get(f"{NS}fillColor", "")
        data = path.get(f"{NS}pathData", "")
        if fill.lower() == "#040000" and data:
            shapes.append(flatten_path(data))
    return shapes


def render(size: int, background: str | None, fill: str, radius_ratio: float | None) -> Image.Image:
    w = size * SS
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    scale = w / 84.0
    if background:
        radius = int(20 * scale) if radius_ratio is None else int(radius_ratio * w)
        d.rounded_rectangle([0, 0, w - 1, w - 1], radius=radius, fill=background)
    shapes = load_shapes()
    for pts in shapes:
        d.polygon([(x * scale, y * scale) for x, y in pts], fill=fill)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # 应用图标：白色圆角底 + 黑色 X（与 APK 启动图完全一致）
    render(512, "#FFFFFF", "#040000", None).save(OUT / "icon@2x.png")
    render(256, "#FFFFFF", "#040000", None).save(OUT / "icon.png")
    render(512, "#FFFFFF", "#040000", None).save(OUT / "logo.png")
    # 深色主题：透明底 + 白色 X
    render(256, None, "#FFFFFF", None).save(OUT / "dark_icon.png")
    # 透明的黑色 X，供自定义主题或文档使用
    render(512, None, "#040000", None).save(OUT / "logo_transparent.png")
    print("done")


if __name__ == "__main__":
    main()
