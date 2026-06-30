"""엔드투엔드 데모: 합성 일러스트 → 배경제거 → 도트화 → 스프라이트시트.

실행:
    uv run python examples/demo.py

examples/sample/ 에 단계별 결과 + before/after 비교 스트립을 생성한다.
"""

from pathlib import Path

from PIL import Image, ImageDraw

from pixelforge_mcp import pipeline

OUT = Path(__file__).parent / "sample"
OUT.mkdir(exist_ok=True)


def make_character(path: Path, hop: int = 0) -> None:
    """흰 배경 위에 슬라임 캐릭터 한 마리(2프레임용 hop 오프셋)."""
    img = Image.new("RGBA", (256, 256), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    y = 150 - hop
    # 몸통
    d.ellipse((70, y - 70, 186, y + 30), fill=(80, 200, 120, 255))
    # 하이라이트
    d.ellipse((96, y - 56, 130, y - 26), fill=(170, 240, 190, 255))
    # 눈
    d.ellipse((104, y - 36, 120, y - 16), fill=(30, 40, 35, 255))
    d.ellipse((140, y - 36, 156, y - 16), fill=(30, 40, 35, 255))
    # 볼터치
    d.ellipse((92, y - 14, 104, y - 4), fill=(245, 160, 175, 255))
    d.ellipse((156, y - 14, 168, y - 4), fill=(245, 160, 175, 255))
    img.save(path)


def upscale_nearest(path: Path, factor: int = 6) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    return im.resize((im.width * factor, im.height * factor), Image.NEAREST)


def main() -> None:
    raw0 = OUT / "raw_frame0.png"
    raw1 = OUT / "raw_frame1.png"
    make_character(raw0, hop=0)
    make_character(raw1, hop=14)  # 살짝 점프한 idle 프레임

    cut0 = OUT / "cut_frame0.png"
    cut1 = OUT / "cut_frame1.png"
    print("배경제거:", pipeline.remove_background_floodfill(raw0, cut0, blur=0)["cleared_pixels"], "px")
    pipeline.remove_background_floodfill(raw1, cut1, blur=0)

    dot0 = OUT / "dot_frame0.png"
    dot1 = OUT / "dot_frame1.png"
    res = pipeline.pixelize_pair(cut0, cut1, dot0, dot1, target_height=48, colors=12)
    print("페어 도트화:", res["size"], "공유팔레트:", res["shared_palette"])

    sheet = OUT / "spritesheet.png"
    sres = pipeline.build_spritesheet([str(dot0), str(dot1)], sheet, columns=2, cell_padding=2)
    print("스프라이트시트:", sres["sheet_size"], sres["grid"])

    # before/after 비교 스트립 (원본 축소 vs 도트 nearest 업스케일)
    before = Image.open(raw0).convert("RGBA").resize((288, 288), Image.LANCZOS)
    after = upscale_nearest(dot0, factor=6)
    strip = Image.new("RGBA", (before.width + after.width + 24, max(before.height, after.height)), (245, 245, 248, 255))
    strip.alpha_composite(before, (0, (strip.height - before.height) // 2))
    strip.alpha_composite(after, (before.width + 24, (strip.height - after.height) // 2))
    cmp = OUT / "before_after.png"
    strip.save(cmp)
    print("비교 스트립:", cmp)


if __name__ == "__main__":
    main()
