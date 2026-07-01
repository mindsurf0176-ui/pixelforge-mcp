"""팔레트/인덱스 출력 — 실제 도트 스튜디오 워크플로우(Aseprite·엔진) 연동.

- 인덱스 컬러 PNG: 픽셀아트의 표준 저장 형식(Aseprite 에서 바로 편집, 용량 작음,
  팔레트 스왑 가능). 인덱스 0 = 투명.
- GIMP `.gpl` 팔레트: Aseprite / GIMP / 다수 도구가 임포트하는 표준 팔레트 포맷.
- `.hex` 팔레트: lospec 등에서 쓰는 한 줄 한 색 헥스 포맷.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from . import palettes


def to_indexed(img: Image.Image, palette: list[tuple[int, int, int]] | None = None):
    """RGBA 이미지를 인덱스 컬러('P') 이미지로. 인덱스 0 = 투명.

    palette 를 주면 그 팔레트로 인덱싱(색이 팔레트에 없으면 최근접). 안 주면
    이미지의 실제 사용색을 팔레트로 삼는다(정확, 재양자화 없음).
    반환: (P 이미지, 팔레트 RGB 리스트).
    """
    from . import color as _color

    rgba = img.convert("RGBA")
    arr = np.array(rgba)
    a = arr[..., 3]
    rgb = arr[..., :3]
    opaque = a > 0

    if palette is None:
        cols = np.unique(rgb[opaque].reshape(-1, 3), axis=0) if opaque.any() else np.zeros((0, 3), np.uint8)
        pal = [tuple(int(v) for v in c) for c in cols]
    else:
        pal = list(palette)

    if len(pal) > 255:
        raise ValueError(f"인덱스 PNG 는 최대 255색(+투명). 현재 {len(pal)}색 — colors 를 줄이세요.")

    idx = np.zeros(a.shape, dtype=np.uint8)  # 0 = 투명
    if pal and opaque.any():
        if palette is None:
            for i, c in enumerate(pal):
                m = opaque & (rgb[..., 0] == c[0]) & (rgb[..., 1] == c[1]) & (rgb[..., 2] == c[2])
                idx[m] = i + 1
        else:
            pal_lab = _color.srgb_to_oklab(np.array(pal, np.float32) / 255.0)
            lab = _color.srgb_to_oklab(rgb.astype(np.float32) / 255.0).reshape(-1, 3)
            nearest = _color._nearest_oklab(lab, pal_lab).reshape(a.shape) + 1
            idx[opaque] = nearest[opaque].astype(np.uint8)

    p_img = Image.fromarray(idx, "P")
    flat: list[int] = [0, 0, 0]  # 인덱스 0 = 투명 슬롯
    for c in pal:
        flat += list(c)
    flat += [0] * (768 - len(flat))
    p_img.putpalette(flat[:768])
    p_img.info["transparency"] = 0
    return p_img, pal


def save_indexed_png(img: Image.Image, dst: str | Path, palette: list[tuple[int, int, int]] | None = None) -> dict:
    """인덱스 컬러 PNG 로 저장(투명 보존)."""
    p_img, pal = to_indexed(img, palette)
    p_img.save(dst, optimize=True)
    return {"output": str(dst), "indexed": True, "colors": len(pal)}


def write_gpl(palette: list[tuple[int, int, int]], dst: str | Path, name: str = "PixelForge") -> str:
    """GIMP `.gpl` 팔레트 파일 작성(Aseprite/GIMP 임포트 가능)."""
    lines = ["GIMP Palette", f"Name: {name}", "Columns: 0", "#"]
    for r, g, b in palette:
        lines.append(f"{r:3d} {g:3d} {b:3d}\t#{r:02X}{g:02X}{b:02X}")
    Path(dst).write_text("\n".join(lines) + "\n")
    return str(dst)


def read_gpl(path: str | Path) -> list[tuple[int, int, int]]:
    """GIMP `.gpl` 팔레트 읽기."""
    out: list[tuple[int, int, int]] = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.lower().startswith(("gimp", "name:", "columns:")):
            continue
        parts = line.split()
        if len(parts) >= 3 and all(p.isdigit() for p in parts[:3]):
            out.append((int(parts[0]), int(parts[1]), int(parts[2])))
    return out


def write_hex(palette: list[tuple[int, int, int]], dst: str | Path) -> str:
    """lospec 스타일 `.hex` 팔레트(한 줄 한 색)."""
    Path(dst).write_text("\n".join("%02X%02X%02X" % c for c in palette) + "\n")
    return str(dst)


def read_hex(path: str | Path) -> list[tuple[int, int, int]]:
    out = []
    for line in Path(path).read_text().splitlines():
        h = line.strip().lstrip("#")
        if len(h) == 6:
            out.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
    return out


def write_swatch_png(palette: list[tuple[int, int, int]], dst: str | Path, cell: int = 24) -> str:
    """팔레트 스와치 PNG(검수용)."""
    n = max(1, len(palette))
    img = Image.new("RGBA", (cell * n, cell), (0, 0, 0, 255))
    for i, c in enumerate(palette):
        img.paste((*c, 255), (i * cell, 0, (i + 1) * cell, cell))
    img.save(dst)
    return str(dst)


def resolve_palette(spec: str | None) -> list[tuple[int, int, int]] | None:
    """팔레트 스펙 → RGB 리스트. None|builtin이름|.gpl/.hex 경로 모두 처리."""
    if spec is None:
        return None
    if spec.lower() in palettes.PALETTES:
        return palettes.get_palette(spec)
    p = Path(spec)
    if p.exists():
        if p.suffix.lower() == ".gpl":
            return read_gpl(p)
        if p.suffix.lower() == ".hex":
            return read_hex(p)
    raise ValueError(f"팔레트 스펙을 해석할 수 없음: {spec} (builtin 이름 또는 .gpl/.hex 경로)")
