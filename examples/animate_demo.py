"""애니메이션 데모: 정적 캐릭터 → 절차적 루프 GIF (추가 아트 0).

실행:
    uv run python examples/animate_demo.py

examples/sample/ 에 모션별 GIF + 필름스트립 PNG 를 생성한다.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "sample"


def filmstrip(frame_dir: Path, title: str, dst: Path, f: int = 3) -> None:
    frames = sorted(frame_dir.glob("frame_*.png"))
    imgs = [Image.open(p).convert("RGBA") for p in frames]
    W = max(i.width for i in imgs)
    H = max(i.height for i in imgs)
    gap = 6
    out = Image.new("RGBA", ((W * f + gap) * len(imgs), H * f + 24), (246, 246, 249, 255))
    for k, im in enumerate(imgs):
        u = im.resize((im.width * f, im.height * f), Image.NEAREST)
        out.alpha_composite(u, (k * (W * f + gap) + (W * f - u.width) // 2, 24 + (H * f - u.height) // 2))
    ImageDraw.Draw(out).text((4, 4), title, fill=(60, 60, 70, 255))
    out.save(dst)


def main() -> None:
    from pixelforge_mcp import pipeline as pl

    jobs = [
        ("creature_slime.png", "hop", 10, 6, OUT / "anim_slime_hop"),
        ("source0.png", "breathe", 10, 3, OUT / "anim_dragon_breathe"),
        ("creature_cat.png", "sway", 10, 3, OUT / "anim_cat_sway"),
    ]
    for src, motion, frames, amp, odir in jobs:
        s = OUT / src
        if not s.exists():
            print("skip(없음):", src)
            continue
        r = pl.animate(s, odir, motion=motion, frames=frames, amplitude=amp, fps=12,
                       target_height=56, colors=22, outline=True, gif=True, gif_upscale=4)
        # GIF 를 sample 루트로 복사(README 참조용)
        gif_name = OUT / f"anim_{s.stem}_{motion}.gif"
        Image.open(r["gif"])  # 유효성
        Path(r["gif"]).replace(gif_name)
        filmstrip(odir, f"{motion} ({s.stem})", OUT / f"anim_{s.stem}_{motion}_strip.png")
        print(f"{motion:8s} {s.stem:16s} → {gif_name.name}")


if __name__ == "__main__":
    main()
