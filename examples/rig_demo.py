"""컷아웃 리깅 데모: 파트 분리 캐릭터 → 스켈레톤 → 실제 걷기/대기/손흔들기 애니.

파트(머리·몸통·팔·다리)를 뼈에 붙여 관절 회전을 키프레임으로 돌린다. 절차적 워프가
아니라 진짜 프레임별 포즈 애니메이션(Spine/Godot 컷아웃 방식). 빌트인 2족 템플릿 사용.

실행:
    uv run python examples/rig_demo.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

from pixelforge_mcp import animate as animmod
from pixelforge_mcp import rig

OUT = Path(__file__).parent / "sample"


def filmstrip(frames, title, dst, f=4):
    W = max(i.width for i in frames)
    H = max(i.height for i in frames)
    gap = 6
    out = Image.new("RGBA", ((W * f + gap) * len(frames), H * f + 24), (246, 246, 249, 255))
    for k, im in enumerate(frames):
        u = im.resize((im.width * f, im.height * f), Image.NEAREST)
        out.alpha_composite(u, (k * (W * f + gap) + (W * f - u.width) // 2, 24 + (H * f - u.height) // 2))
    ImageDraw.Draw(out).text((4, 4), title, fill=(60, 60, 70, 255))
    out.save(dst)


def main() -> None:
    r = rig.biped_template()
    canvas = tuple(r["canvas"])
    rig.render_frame(r, {"tracks": {}}, 0.0, canvas).resize(
        (canvas[0] * 5, canvas[1] * 5), Image.NEAREST).save(OUT / "rig_restpose.png")

    for name, clip in r["clips"].items():
        n = 12 if name != "idle" else 8
        frames = rig.render_clip(r, clip, n, canvas)
        animmod.render_gif(frames, str(OUT / f"anim_rig_{name}.gif"), fps=clip["fps"], upscale=4)
        filmstrip(frames, f"{name} (cutout rig)", OUT / f"anim_rig_{name}_strip.png")
        print(f"{name:5s} → anim_rig_{name}.gif ({n} frames)")


if __name__ == "__main__":
    main()
