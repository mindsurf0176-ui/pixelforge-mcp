"""스튜디오 워크플로우 데모: 캐릭터셋 → 잠긴 공통 팔레트 → 일관된 스프라이트.

여러 캐릭터 키아트에서 공통 팔레트(.gpl)를 뽑고, 그 팔레트로 전부 픽셀화하면
색이 통일된 에셋셋이 나온다. 아트 코히어런스 = TA 자동화의 실제 가치.

실행:
    uv run python examples/palette_workflow.py [creature1.png creature2.png ...]
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

from pixelforge_mcp import export, pipeline

OUT = Path(__file__).parent / "sample"
OUT.mkdir(exist_ok=True)

DEFAULT_SET = [
    str(OUT / "creature_slime.png"),
    str(OUT / "creature_cat.png"),
    str(OUT / "source0.png"),  # dragon
]


def up(im, f):
    return im.resize((im.width * f, im.height * f), Image.NEAREST)


def lbl(t, w):
    s = Image.new("RGBA", (w, 22), (0, 0, 0, 0))
    ImageDraw.Draw(s).text((4, 4), t, fill=(60, 60, 70, 255))
    return s


def main() -> None:
    srcs = sys.argv[1:] or [p for p in DEFAULT_SET if Path(p).exists()]
    if not srcs:
        print("소스 없음. 캐릭터 이미지 경로를 인자로 주세요.")
        return

    # 1) 캐릭터셋 공통 팔레트(.gpl) 빌드
    gpl = OUT / "project.gpl"
    swatch = OUT / "project_swatch.png"
    res = pipeline.build_palette(srcs, gpl, colors=20, swatch=swatch)
    print("팔레트:", res["colors"], "색 →", Path(res["palette_file"]).name)

    th = 64
    # 2) 개별 k-means(팔레트 제각각) vs 3) 잠긴 공통 팔레트 — 둘 다 인덱스 PNG 로
    per_imgs, lock_imgs = [], []
    for i, s in enumerate(srcs):
        pipeline.pixelize(s, OUT / f"set_indep_{i}.png", target_height=th, colors=20, outline=True)
        pipeline.pixelize(s, OUT / f"set_locked_{i}.png", target_height=th, palette=str(gpl), outline=True, indexed=True)
        per_imgs.append(Image.open(OUT / f"set_indep_{i}.png").convert("RGBA"))
        lock_imgs.append(Image.open(OUT / f"set_locked_{i}.png").convert("RGBA"))
    print("인덱스 PNG:", [f"set_locked_{i}.png" for i in range(len(srcs))])

    # 4) 비교 이미지: 위=개별 팔레트, 아래=잠긴 공통 팔레트
    f = 4
    cell_w = max(max(i.width for i in per_imgs), max(i.width for i in lock_imgs)) * f + 16
    cell_h = max(max(i.height for i in per_imgs), max(i.height for i in lock_imgs)) * f + 16
    n = len(srcs)
    W = cell_w * n
    H = cell_h * 2 + 48
    strip = Image.new("RGBA", (W, H), (246, 246, 249, 255))
    strip.alpha_composite(lbl("independent palettes (제각각)", W), (4, 2))
    for i, im in enumerate(per_imgs):
        u = up(im, f)
        strip.alpha_composite(u, (i * cell_w + (cell_w - u.width) // 2, 24 + (cell_h - u.height) // 2))
    strip.alpha_composite(lbl("locked shared palette (통일)", W), (4, cell_h + 28))
    for i, im in enumerate(lock_imgs):
        u = up(im, f)
        strip.alpha_composite(u, (i * cell_w + (cell_w - u.width) // 2, cell_h + 50 + (cell_h - u.height) // 2))

    # 팔레트 스와치 하단 첨부
    sw = Image.open(swatch).convert("RGBA")
    out = Image.new("RGBA", (max(W, sw.width * 6), H + sw.height * 6 + 12), (246, 246, 249, 255))
    out.alpha_composite(strip, (0, 0))
    out.alpha_composite(up(sw, 6), (0, H + 8))
    cmp = OUT / "palette_workflow.png"
    out.save(cmp)
    print("워크플로우 비교:", cmp)


if __name__ == "__main__":
    main()
