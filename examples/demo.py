"""엔드투엔드 데모: 실제 AI 일러스트(1024px) → 인게임 도트 스프라이트.

실행:
    uv run python examples/demo.py [input.png] [input_frame1.png]

인자 없으면 examples/sample/source*.png 를 사용한다.
examples/sample/ 에 단계별 결과 + before/after 비교 스트립을 생성한다.
"""

import sys
from pathlib import Path

from PIL import Image

from pixelforge_mcp import pipeline

OUT = Path(__file__).parent / "sample"
OUT.mkdir(exist_ok=True)


def nearest_upscale(path: Path, factor: int) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    return im.resize((im.width * factor, im.height * factor), Image.NEAREST)


def label(text: str, w: int) -> Image.Image:
    from PIL import ImageDraw
    strip = Image.new("RGBA", (w, 22), (0, 0, 0, 0))
    ImageDraw.Draw(strip).text((4, 4), text, fill=(70, 70, 80, 255))
    return strip


def main() -> None:
    args = sys.argv[1:]
    src0 = Path(args[0]) if len(args) > 0 else OUT / "source0.png"
    src1 = Path(args[1]) if len(args) > 1 else OUT / "source1.png"

    if not src0.exists():
        print(f"입력 없음: {src0}. 경로를 인자로 주거나 examples/sample/source0.png 를 두세요.")
        return

    th = 56  # 도트 높이

    # 1) 단일 프레임: 양자화+아웃라인 vs 큐레이션 팔레트 스냅(OKLab + 디더)
    dot_outline = OUT / "dot_outline.png"
    dot_edg = OUT / "dot_edg32.png"
    dot_pico = OUT / "dot_pico8.png"
    print("outline :", pipeline.pixelize(src0, dot_outline, target_height=th, colors=24, outline=True)["size"])
    print("edg32   :", pipeline.pixelize(src0, dot_edg, target_height=th, snap_palette="edg32", outline=True)["palette"])
    print("pico8   :", pipeline.pixelize(src0, dot_pico, target_height=th, snap_palette="pico8", outline=True)["palette"])

    # 2) 2프레임 애니 → 공유 팔레트 도트화 → 스프라이트시트 + 메타데이터
    sheet_meta = None
    if src1.exists():
        f0, f1 = OUT / "anim_0.png", OUT / "anim_1.png"
        pr = pipeline.pixelize_pair(src0, src1, f0, f1, target_height=th, colors=24, outline=True)
        print("pair    :", pr["size"], "공유색", pr["shared_palette_colors"])
        sr = pipeline.build_spritesheet([str(f0), str(f1)], OUT / "spritesheet.png", columns=2, cell_padding=1)
        sheet_meta = sr["metadata"]
        print("sheet   :", sr["sheet_size"], "메타", Path(sr["metadata"]).name)

    # 3) before/after 비교 스트립 (원본 vs plain vs outline vs pico8, 모두 동일 배율 nearest 업스케일)
    factor = 5
    panels = [
        ("source", Image.open(src0).convert("RGBA").resize((th * factor, th * factor), Image.LANCZOS)),
        ("pixelize + outline", nearest_upscale(dot_outline, factor)),
        ("EDG32 snap (OKLab)", nearest_upscale(dot_edg, factor)),
        ("PICO-8 snap (OKLab)", nearest_upscale(dot_pico, factor)),
    ]
    gap = 18
    pw = max(p.width for _, p in panels)
    ph = max(p.height for _, p in panels)
    total_w = pw * len(panels) + gap * (len(panels) - 1)
    strip = Image.new("RGBA", (total_w, ph + 26), (246, 246, 249, 255))
    x = 0
    for name, p in panels:
        strip.alpha_composite(p, (x + (pw - p.width) // 2, 26 + (ph - p.height) // 2))
        strip.alpha_composite(label(name, pw), (x, 2))
        x += pw + gap
    cmp = OUT / "before_after.png"
    strip.save(cmp)
    print("비교 스트립:", cmp)


if __name__ == "__main__":
    main()
