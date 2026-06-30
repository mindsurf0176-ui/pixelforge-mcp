"""파이프라인 순수 함수 테스트 — MCP 런타임 없이 검증.

합성 이미지(흰 배경 + 가운데 색 도형)를 생성해 각 단계가 의도대로 동작하는지 확인.
"""

from pathlib import Path

from PIL import Image, ImageDraw

from pixelforge_mcp import pipeline


def _make_subject(path: Path, bg=(255, 255, 255, 255)) -> None:
    """흰 배경 256x256 캔버스 가운데에 색 원/사각을 그린 합성 일러스트."""
    img = Image.new("RGBA", (256, 256), bg)
    d = ImageDraw.Draw(img)
    d.ellipse((80, 70, 176, 166), fill=(60, 180, 90, 255))
    d.rectangle((110, 150, 146, 200), fill=(40, 120, 60, 255))
    img.save(path)


def test_autocrop_trims_border(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    dst = tmp_path / "out.png"
    # 투명 배경 + 작은 도형
    img = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((90, 90, 120, 130), fill=(255, 0, 0, 255))
    img.save(src)

    res = pipeline.autocrop(src, dst)
    assert res["cropped"] is True
    w, h = res["size"]
    assert w <= 32 and h <= 42  # 도형 크기 근처로 잘렸는지


def test_remove_background_clears_corners(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    dst = tmp_path / "out.png"
    _make_subject(src)

    res = pipeline.remove_background_floodfill(src, dst, blur=0)
    assert res["cleared_pixels"] > 0

    out = Image.open(dst).convert("RGBA")
    # 모서리는 투명, 가운데 도형은 불투명
    assert out.getpixel((2, 2))[3] == 0
    assert out.getpixel((128, 118))[3] > 0


def test_pixelize_downscales_and_quantizes(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    cut = tmp_path / "cut.png"
    dst = tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, blur=0)

    res = pipeline.pixelize(cut, dst, target_height=32, colors=8)
    assert res["size"][1] == 32

    out = Image.open(dst).convert("RGBA")
    # 색 수가 팔레트 한도 이하인지 (불투명 픽셀 기준)
    opaque = [c for _, c in (out.getcolors(maxcolors=1 << 24) or []) if c[3] > 0]
    colors = {c[:3] for c in opaque}
    assert len(colors) <= 8


def test_pixelize_pair_shares_size_and_palette(tmp_path: Path) -> None:
    f0, f1 = tmp_path / "f0.png", tmp_path / "f1.png"
    c0, c1 = tmp_path / "c0.png", tmp_path / "c1.png"
    d0, d1 = tmp_path / "d0.png", tmp_path / "d1.png"

    _make_subject(f0)
    # frame1 = 살짝 다른 포즈(도형 위치 이동)
    img = Image.new("RGBA", (256, 256), (255, 255, 255, 255))
    dd = ImageDraw.Draw(img)
    dd.ellipse((84, 74, 180, 170), fill=(60, 180, 90, 255))
    dd.rectangle((112, 150, 148, 196), fill=(40, 120, 60, 255))
    img.save(f1)

    pipeline.remove_background_floodfill(f0, c0, blur=0)
    pipeline.remove_background_floodfill(f1, c1, blur=0)
    res = pipeline.pixelize_pair(c0, c1, d0, d1, target_height=32, colors=8)

    a = Image.open(d0)
    b = Image.open(d1)
    assert a.size == b.size  # 공통 스케일
    assert res["shared_palette"] is True


def test_build_spritesheet_packs_frames(tmp_path: Path) -> None:
    paths = []
    for i in range(4):
        p = tmp_path / f"frame_{i}.png"
        img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        ImageDraw.Draw(img).rectangle((2, 2, 13, 13), fill=(i * 60, 100, 200, 255))
        img.save(p)
        paths.append(str(p))

    dst = tmp_path / "sheet.png"
    res = pipeline.build_spritesheet(paths, dst, columns=2)
    assert res["frames"] == 4
    assert res["grid"] == {"cols": 2, "rows": 2}
    sheet = Image.open(dst)
    assert sheet.size == (32, 32)


def test_quantize_palette_reduces_colors(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    dst = tmp_path / "out.png"
    # 그라데이션(색 많음)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 255))
    for x in range(64):
        for y in range(64):
            img.putpixel((x, y), (x * 4, y * 4, 128, 255))
    img.save(src)

    pipeline.quantize_palette(src, dst, colors=8)
    out = Image.open(dst).convert("RGBA")
    colors = {c[:3] for _, c in (out.getcolors(maxcolors=1 << 24) or [])}
    assert len(colors) <= 8
