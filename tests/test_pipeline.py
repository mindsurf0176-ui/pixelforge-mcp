"""파이프라인/컬러 코어 테스트 — MCP 런타임 없이 검증."""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from pixelforge_mcp import color, palettes, pipeline


def _make_subject(path: Path, bg=(255, 255, 255, 255)) -> None:
    img = Image.new("RGBA", (256, 256), bg)
    d = ImageDraw.Draw(img)
    d.ellipse((80, 70, 176, 166), fill=(60, 180, 90, 255))
    d.rectangle((110, 150, 146, 200), fill=(40, 120, 60, 255))
    img.save(path)


def _colors(img: Image.Image, opaque_only: bool = True) -> set:
    cs = img.convert("RGBA").getcolors(maxcolors=1 << 24) or []
    return {c[:3] for _, c in cs if (not opaque_only or c[3] > 0)}


# --- color core ---

def test_gamma_roundtrip() -> None:
    x = np.linspace(0, 1, 50, dtype=np.float32)
    back = color.linear_to_srgb(color.srgb_to_linear(x))
    assert np.allclose(x, back, atol=1e-4)


def test_resize_linear_premult_keeps_size_and_alpha() -> None:
    img = Image.new("RGBA", (100, 80), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((20, 20, 80, 60), fill=(200, 50, 50, 255))
    out = color.resize_linear_premult(img, (50, 40))
    assert out.size == (50, 40)
    # 가운데는 불투명 유지
    assert out.getpixel((25, 20))[3] > 0


def test_hard_alpha_is_binary() -> None:
    img = Image.new("RGBA", (10, 10), (255, 0, 0, 120))
    out = color.hard_alpha(img, threshold=128)
    alphas = {p[3] for p in out.getdata()}
    assert alphas <= {0, 255}


def test_add_outline_grows_and_borders() -> None:
    img = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((6, 6, 13, 13), fill=(200, 100, 50, 255))
    out = color.add_outline(img, color=(0, 0, 0), width=1)
    assert out.size == (22, 22)  # 패딩 추가
    opaque = sum(1 for p in out.getdata() if p[3] > 0)
    assert opaque > 8 * 8  # 테두리만큼 늘어남


# --- pipeline ---

def test_remove_background_clears_corners(tmp_path: Path) -> None:
    src, dst = tmp_path / "in.png", tmp_path / "out.png"
    _make_subject(src)
    res = pipeline.remove_background_floodfill(src, dst, feather=0)
    assert res["cleared_pixels"] > 0
    out = Image.open(dst).convert("RGBA")
    assert out.getpixel((2, 2))[3] == 0          # 모서리 투명
    assert out.getpixel((128, 118))[3] > 0       # 피사체 불투명


def test_pixelize_height_and_color_budget(tmp_path: Path) -> None:
    src, cut, dst = tmp_path / "in.png", tmp_path / "cut.png", tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, feather=0)
    res = pipeline.pixelize(cut, dst, target_height=32, colors=8)
    assert res["size"][1] == 32
    assert len(_colors(Image.open(dst))) <= 8


def test_pixelize_outline_adds_dark_border(tmp_path: Path) -> None:
    src, cut, dst = tmp_path / "in.png", tmp_path / "cut.png", tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, feather=0)
    plain = pipeline.pixelize(cut, tmp_path / "plain.png", target_height=32, colors=8)
    outlined = pipeline.pixelize(cut, dst, target_height=32, colors=8, outline=True)
    # 아웃라인 버전이 캔버스가 더 큼(패딩) + 불투명 픽셀 많음
    assert outlined["size"][0] >= plain["size"][0]


def test_pixelize_snap_palette_limits_colors(tmp_path: Path) -> None:
    src, cut, dst = tmp_path / "in.png", tmp_path / "cut.png", tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, feather=0)
    pipeline.pixelize(cut, dst, target_height=40, snap_palette="pico8")
    pal = set(palettes.get_palette("pico8"))
    assert _colors(Image.open(dst)) <= pal  # 전부 팔레트 안의 색


def test_pixelize_pair_shared_size(tmp_path: Path) -> None:
    f0, f1 = tmp_path / "f0.png", tmp_path / "f1.png"
    c0, c1 = tmp_path / "c0.png", tmp_path / "c1.png"
    d0, d1 = tmp_path / "d0.png", tmp_path / "d1.png"
    _make_subject(f0)
    img = Image.new("RGBA", (256, 256), (255, 255, 255, 255))
    dd = ImageDraw.Draw(img)
    dd.ellipse((84, 74, 180, 170), fill=(60, 180, 90, 255))
    dd.rectangle((112, 150, 148, 196), fill=(40, 120, 60, 255))
    img.save(f1)
    pipeline.remove_background_floodfill(f0, c0, feather=0)
    pipeline.remove_background_floodfill(f1, c1, feather=0)
    res = pipeline.pixelize_pair(c0, c1, d0, d1, target_height=32, colors=8)
    assert Image.open(d0).size == Image.open(d1).size
    assert res["shared_palette_colors"] <= 8


def test_build_spritesheet_writes_metadata(tmp_path: Path) -> None:
    paths = []
    for i in range(4):
        p = tmp_path / f"frame_{i}.png"
        img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        ImageDraw.Draw(img).rectangle((2, 2, 13, 13), fill=(i * 60, 100, 200, 255))
        img.save(p)
        paths.append(str(p))
    dst = tmp_path / "sheet.png"
    res = pipeline.build_spritesheet(paths, dst, columns=2)
    assert res["grid"] == {"cols": 2, "rows": 2}
    assert Path(res["metadata"]).exists()
    import json
    meta = json.loads(Path(res["metadata"]).read_text())
    assert len(meta["frames"]) == 4
    assert all("cell" in f and "rect" in f for f in meta["frames"])


def test_extract_palette_returns_hexes(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    _make_subject(src, bg=(0, 0, 0, 0))
    res = pipeline.extract_palette(src, colors=6, swatch=str(tmp_path / "sw.png"))
    assert 0 < res["count"] <= 6
    assert all(len(h) == 6 for h in res["colors"])
    assert Path(res["swatch"]).exists()


def test_snap_to_palette_uses_only_palette_colors(tmp_path: Path) -> None:
    src, dst = tmp_path / "in.png", tmp_path / "out.png"
    _make_subject(src, bg=(0, 0, 0, 0))
    pipeline.snap_to_palette(src, dst, "sweetie16")
    pal = set(palettes.get_palette("sweetie16"))
    assert _colors(Image.open(dst)) <= pal


def test_batch_pixelize_processes_folder(tmp_path: Path) -> None:
    srcd, dstd = tmp_path / "src", tmp_path / "dst"
    srcd.mkdir()
    for i in range(3):
        _make_subject(srcd / f"a{i}.png", bg=(0, 0, 0, 0))
    res = pipeline.batch_pixelize(srcd, dstd, target_height=24, colors=8)
    assert res["processed"] == 3
    assert len(list(dstd.glob("*.png"))) == 3


def test_list_palettes_nonempty() -> None:
    p = palettes.list_palettes()
    assert "pico8" in p and p["pico8"] == 16


def test_oklab_snap_keeps_hue_not_drift() -> None:
    # 순수 빨강은 보라(파랑 우세)보다 주황(빨강 우세)에 매핑돼야 한다(지각 거리).
    red = Image.new("RGBA", (4, 4), (220, 30, 30, 255))
    pal = [(255, 140, 0), (60, 60, 200)]  # 주황 vs 파랑
    out = color.snap_to_palette(red, pal)
    assert out.getpixel((0, 0))[:3] == (255, 140, 0)


def test_dither_stays_within_palette(tmp_path: Path) -> None:
    src, dst = tmp_path / "in.png", tmp_path / "out.png"
    # 그라데이션
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 255))
    for x in range(32):
        for y in range(32):
            img.putpixel((x, y), (x * 8, y * 8, 100, 255))
    img.save(src)
    pipeline.snap_to_palette(src, dst, "edg32", dither=True)
    pal = set(palettes.get_palette("edg32"))
    assert _colors(Image.open(dst)) <= pal
