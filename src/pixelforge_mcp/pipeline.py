"""게임 픽셀아트 에셋 파이프라인 — 순수 함수 (MCP 비의존, 단위 테스트 대상).

AI 생성 일러스트를 인게임 도트 스프라이트로 바꾸는 반복 작업을 코드화한 것.
색 공간/리샘플링 코어는 color.py, 큐레이션 팔레트는 palettes.py 에 있다.
server.py 의 MCP 툴은 이 함수들의 얇은 래퍼다.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import animate as _animate
from . import color, export, palettes
from . import rig as _rig


def _load(path: str | Path) -> Image.Image:
    return Image.open(path).convert("RGBA")


def autocrop(src: str | Path, dst: str | Path, padding: int = 0) -> dict:
    """투명 여백을 잘라 피사체만 남긴다(알파 bbox 기준)."""
    img = _load(src)
    bbox = img.getchannel("A").getbbox()
    if bbox is None:
        img.save(dst)
        return {"cropped": False, "size": img.size, "output": str(dst)}
    left, top, right, bottom = bbox
    if padding:
        left, top = max(0, left - padding), max(0, top - padding)
        right, bottom = min(img.width, right + padding), min(img.height, bottom + padding)
    out = img.crop((left, top, right, bottom))
    out.save(dst)
    return {"cropped": True, "size": out.size, "output": str(dst)}


def remove_background_floodfill(
    src: str | Path, dst: str | Path, tolerance: int = 42, feather: float = 0.6
) -> dict:
    """네 모서리 flood fill 로 단색/오프화이트 배경을 투명화(배경제거 모델 폴백).

    벡터화된 반복 팽창 방식: 모서리 시드에서 tolerance 안의 연결 영역을 넓혀간다.
    """
    img = _load(src)
    arr = np.asarray(img).astype(np.int16)
    rgb = arr[..., :3]
    h, w = rgb.shape[:2]

    seeds_xy = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    bg = np.zeros((h, w), dtype=bool)
    for sx, sy in seeds_xy:
        ref = rgb[sy, sx]
        similar = (np.abs(rgb - ref).max(axis=2) <= tolerance)
        # ref 시드에서 연결된 영역만: 반복 팽창 ∩ similar
        region = np.zeros((h, w), dtype=bool)
        region[sy, sx] = True
        while True:
            grown = color._dilate(region, diagonal=False) & similar
            if grown.sum() == region.sum():
                break
            region = grown
        bg |= region

    out = arr.astype(np.uint8).copy()
    a = out[..., 3].astype(np.float32)
    a[bg] = 0.0
    if feather:
        edge = color._dilate(bg, diagonal=True) & ~bg
        a[edge] *= 1.0 - min(max(feather, 0.0), 1.0)
    out[..., 3] = a.astype(np.uint8)
    Image.fromarray(out, "RGBA").save(dst)
    return {"output": str(dst), "cleared_pixels": int(bg.sum()), "total_pixels": w * h}


def render_sprite(
    src: str | Path | Image.Image,
    target_height: int = 64,
    colors: int = 24,
    dither: bool = False,
    outline: bool = False,
    outline_width: int = 1,
    outline_style: str = "selout",
    clean: bool = True,
    palette: str | None = None,
) -> Image.Image:
    """픽셀화 코어 — 파일 저장 없이 스프라이트 PIL 이미지를 반환(애니 등에서 재사용)."""
    img = src if isinstance(src, Image.Image) else _load(src)
    img = img.convert("RGBA")
    bbox = img.getchannel("A").getbbox()
    if bbox:
        img = img.crop(bbox)
    w, h = img.size
    if h == 0 or w == 0:
        raise ValueError("빈 이미지")
    target_w = max(1, round(w * (target_height / h)))

    small = color.resize_linear_premult(img, (target_w, target_height))
    small = color.hard_alpha(small, threshold=128)
    if clean:
        small = color.clean_silhouette(small, despeckle=True, fill_holes=True)

    pal = export.resolve_palette(palette)
    if pal is not None:
        small = color.hard_alpha(color.snap_to_palette(small, pal, dither=dither), 128)
    else:
        small = color.quantize_oklab(small, colors=colors, dither=0.06 if dither else 0.0)

    if outline:
        small = color.add_outline(small, width=outline_width, style=outline_style)
    return small


def pixelize(
    src: str | Path,
    dst: str | Path,
    target_height: int = 64,
    colors: int = 24,
    dither: bool = False,
    outline: bool = False,
    outline_width: int = 1,
    outline_style: str = "selout",
    clean: bool = True,
    palette: str | None = None,
    indexed: bool = False,
    upscale: int = 1,
) -> dict:
    """일러스트를 고품질 도트 스프라이트로 변환.

    파이프라인: autocrop → 감마보정 선형광 다운스케일 → 하드 알파 → 실루엣 정리 →
    OKLab k-means 양자화(또는 고정 팔레트 스냅) → (옵션) selout 아웃라인 →
    (옵션) 인덱스 PNG / nearest 업스케일.

    palette: None=이미지별 k-means / builtin 이름(pico8 등) / .gpl·.hex 파일 경로.
    indexed: 인덱스 컬러 PNG 로 저장(Aseprite/엔진 표준, upscale 미적용).
    """
    small = render_sprite(
        src, target_height=target_height, colors=colors, dither=dither,
        outline=outline, outline_width=outline_width, outline_style=outline_style,
        clean=clean, palette=palette,
    )
    used = palette if palette is not None else colors

    if indexed:
        info = export.save_indexed_png(small, dst)
        return {"output": str(dst), "size": small.size, "palette": used, "outline": outline, "indexed": True, "colors": info["colors"]}

    if upscale > 1:
        small = small.resize((small.width * upscale, small.height * upscale), Image.NEAREST)
    small.save(dst)
    return {"output": str(dst), "size": small.size, "palette": used, "outline": outline, "upscale": upscale}


def pixelize_pair(
    frame0: str | Path,
    frame1: str | Path,
    dst0: str | Path,
    dst1: str | Path,
    target_height: int = 64,
    colors: int = 24,
    outline: bool = False,
    outline_style: str = "selout",
    indexed: bool = False,
) -> dict:
    """2프레임 애니를 공통 스케일·공유 팔레트로 함께 도트화(깜빡임 방지).

    두 프레임 bbox 를 합쳐 스케일을 통일하고, 합쳐서 단일 팔레트를 만들어
    양쪽에 동일 적용한다. idle/숨쉬기 같은 루프 애니에 필수.
    """
    img0, img1 = _load(frame0), _load(frame1)
    b0, b1 = img0.getchannel("A").getbbox(), img1.getchannel("A").getbbox()
    if b0 and b1:
        box = (min(b0[0], b1[0]), min(b0[1], b1[1]), max(b0[2], b1[2]), max(b0[3], b1[3]))
        img0, img1 = img0.crop(box), img1.crop(box)

    w, h = img0.size
    tw = max(1, round(w * (target_height / h)))
    s0 = color.clean_silhouette(color.hard_alpha(color.resize_linear_premult(img0, (tw, target_height))))
    s1 = color.clean_silhouette(color.hard_alpha(color.resize_linear_premult(img1, (tw, target_height))))

    # 두 프레임을 합쳐 단일 OKLab k-means 팔레트 → 양쪽에 동일 스냅(깜빡임 방지)
    combo = Image.new("RGBA", (tw * 2, target_height), (0, 0, 0, 0))
    combo.alpha_composite(s0, (0, 0))
    combo.alpha_composite(s1, (tw, 0))
    shared = color.extract_palette_kmeans(combo, colors)
    q0 = color.hard_alpha(color.snap_to_palette(s0, shared))
    q1 = color.hard_alpha(color.snap_to_palette(s1, shared))
    if outline:
        q0, q1 = color.add_outline(q0, style=outline_style), color.add_outline(q1, style=outline_style)

    if indexed:
        export.save_indexed_png(q0, dst0, shared)
        export.save_indexed_png(q1, dst1, shared)
    else:
        q0.save(dst0)
        q1.save(dst1)
    return {"outputs": [str(dst0), str(dst1)], "size": q0.size, "shared_palette_colors": len(shared)}


def build_spritesheet(
    frames: list[str], dst: str | Path, columns: int = 0, cell_padding: int = 0, write_metadata: bool = True
) -> dict:
    """여러 프레임을 균일 격자 스프라이트시트로 패킹 + JSON 메타데이터 생성.

    메타데이터(프레임별 좌표/크기)는 Godot·Unity 임포트에 그대로 쓸 수 있다.
    """
    if not frames:
        raise ValueError("프레임이 비어 있음")
    imgs = [_load(f) for f in frames]
    cell_w = max(i.width for i in imgs) + cell_padding * 2
    cell_h = max(i.height for i in imgs) + cell_padding * 2
    n = len(imgs)
    cols = columns if columns > 0 else n
    rows = (n + cols - 1) // cols

    sheet = Image.new("RGBA", (cell_w * cols, cell_h * rows), (0, 0, 0, 0))
    meta_frames = []
    for idx, im in enumerate(imgs):
        r, c = divmod(idx, cols)
        cx, cy = c * cell_w, r * cell_h
        ox = cx + (cell_w - im.width) // 2
        oy = cy + (cell_h - im.height) // 2
        sheet.alpha_composite(im, (ox, oy))
        meta_frames.append({
            "name": Path(frames[idx]).stem,
            "cell": [cx, cy, cell_w, cell_h],
            "rect": [ox, oy, im.width, im.height],
        })
    sheet.save(dst)

    meta = {
        "image": Path(dst).name,
        "cell": {"w": cell_w, "h": cell_h},
        "grid": {"cols": cols, "rows": rows},
        "frames": meta_frames,
    }
    meta_path = None
    if write_metadata:
        meta_path = str(Path(dst).with_suffix(".json"))
        Path(meta_path).write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    return {
        "output": str(dst),
        "metadata": meta_path,
        "frames": n,
        "grid": meta["grid"],
        "cell": meta["cell"],
        "sheet_size": sheet.size,
    }


def quantize_palette(src: str | Path, dst: str | Path, colors: int = 16, dither: bool = False) -> dict:
    """해상도 유지한 채 색 수만 줄인다(팔레트 통일/용량 절감)."""
    img = _load(src)
    out = color.quantize_rgb(img, colors=colors, dither=dither)
    out.save(dst)
    return {"output": str(dst), "colors": colors, "size": img.size}


def extract_palette(src: str | Path, colors: int = 16, swatch: str | Path | None = None) -> dict:
    """이미지에서 대표 팔레트를 추출(헥스 리스트) + 옵션 스와치 PNG 저장."""
    img = _load(src)
    pal = color.extract_palette(img, colors)
    hexes = ["%02X%02X%02X" % c for c in pal]
    swatch_path = None
    if swatch and pal:
        sw = 32
        strip = Image.new("RGBA", (sw * len(pal), sw), (0, 0, 0, 255))
        for i, c in enumerate(pal):
            for x in range(sw):
                for y in range(sw):
                    strip.putpixel((i * sw + x, y), (*c, 255))
        strip.save(swatch)
        swatch_path = str(swatch)
    return {"colors": hexes, "count": len(hexes), "swatch": swatch_path}


def snap_to_palette(src: str | Path, dst: str | Path, palette: str, dither: bool = False) -> dict:
    """이미지를 큐레이션 팔레트(pico8/sweetie16/db16/edg32)로 스냅(OKLab 최근접)."""
    img = _load(src)
    pal = palettes.get_palette(palette)
    out = color.snap_to_palette(img, pal, dither=dither)
    out.save(dst)
    return {"output": str(dst), "palette": palette, "colors": len(pal), "dither": dither}


def batch_pixelize(src_dir: str | Path, dst_dir: str | Path, pattern: str = "*.png", **kwargs) -> dict:
    """폴더 전체를 동일 설정으로 픽셀화(아트 일관성). pixelize 인자 그대로 전달.

    palette 에 잠긴 팔레트(.gpl/.hex/builtin)를 주면 캐릭터셋 전체가 정확히 같은
    색을 공유한다 — 스튜디오에서 에셋 일관성을 유지하는 정석 워크플로우.
    """
    src_dir, dst_dir = Path(src_dir), Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for f in sorted(src_dir.glob(pattern)):
        out = dst_dir / f.name
        try:
            r = pixelize(f, out, **kwargs)
            results.append({"input": f.name, "size": r["size"]})
        except Exception as e:  # noqa: BLE001
            results.append({"input": f.name, "error": str(e)})
    return {"processed": len(results), "output_dir": str(dst_dir), "items": results}


def build_palette(
    sources: list[str],
    out: str | Path,
    colors: int = 16,
    swatch: str | Path | None = None,
) -> dict:
    """여러 레퍼런스 이미지에서 잠긴 공통 팔레트를 만든다(OKLab k-means) → .gpl/.hex 저장.

    캐릭터 키아트 몇 장을 넣어 프로젝트 팔레트를 뽑고, batch_pixelize/pixelize 의
    palette 인자로 그 파일을 넘겨 모든 에셋을 정확히 같은 색으로 통일하는 용도.
    """
    imgs = [_load(s) for s in sources if Path(s).exists()]
    if not imgs:
        raise ValueError("유효한 소스 이미지가 없음")

    # 모든 소스를 한 캔버스에 이어붙여 통합 k-means
    tw = max(i.width for i in imgs)
    total_h = sum(i.height for i in imgs)
    canvas = Image.new("RGBA", (tw, total_h), (0, 0, 0, 0))
    y = 0
    for i in imgs:
        canvas.alpha_composite(i, (0, y))
        y += i.height
    pal = color.extract_palette_kmeans(canvas, colors)

    out = Path(out)
    if out.suffix.lower() == ".hex":
        export.write_hex(pal, out)
    else:
        out = out.with_suffix(".gpl")
        export.write_gpl(pal, out, name=out.stem)
    result = {"palette_file": str(out), "colors": len(pal), "hex": ["%02X%02X%02X" % c for c in pal]}
    if swatch:
        result["swatch"] = export.write_swatch_png(pal, swatch)
    return result


def export_palette(src: str | Path, out: str | Path, colors: int = 16) -> dict:
    """단일 이미지에서 팔레트를 추출해 .gpl/.hex 로 저장."""
    return build_palette([str(src)], out, colors=colors)


def _write_anim_bundle(frames: list[Image.Image], out_dir: Path, fps: int, motion: str,
                       indexed: bool, gif: bool, gif_upscale: int) -> dict:
    """프레임 리스트 → 개별 PNG + 스프라이트시트(+타이밍 JSON) + GIF 미리보기."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shared = _animate.shared_palette(frames)
    paths = []
    for i, f in enumerate(frames):
        p = out_dir / f"frame_{i:02d}.png"
        if indexed:
            export.save_indexed_png(f, p, shared)
        else:
            f.save(p)
        paths.append(str(p))

    sr = build_spritesheet(paths, out_dir / "spritesheet.png", columns=len(frames))
    # 애니 타이밍을 메타데이터에 주입
    meta_path = Path(sr["metadata"])
    meta = json.loads(meta_path.read_text())
    meta["animation"] = {"fps": fps, "loop": True, "motion": motion, "frame_count": len(frames)}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    result = {
        "output_dir": str(out_dir),
        "frames": len(frames),
        "spritesheet": sr["output"],
        "metadata": str(meta_path),
        "fps": fps,
    }
    if gif:
        g = _animate.render_gif(frames, str(out_dir / "preview.gif"), fps=fps, upscale=gif_upscale)
        result["gif"] = g["output"]
    return result


def animate(
    src: str | Path,
    out_dir: str | Path,
    motion: str = "breathe",
    frames: int = 8,
    amplitude: float = 2.0,
    fps: int = 12,
    target_height: int = 64,
    colors: int = 24,
    outline: bool = True,
    pixelize_first: bool = True,
    palette: str | None = None,
    indexed: bool = False,
    gif: bool = True,
    gif_upscale: int = 4,
) -> dict:
    """정적 이미지 한 장에서 절차적 루프 애니를 자동 생성.

    pixelize_first=True 면 원본 일러를 먼저 도트 스프라이트로 만든 뒤 리깅한다
    (1024px 일러 → 애니 스프라이트를 한 번에). motion: breathe/bob/sway/wave/hop/pulse.
    개별 프레임 PNG + 스프라이트시트 + 타이밍 JSON + 루프 GIF 를 출력.
    """
    if pixelize_first:
        sprite = render_sprite(src, target_height=target_height, colors=colors,
                               outline=outline, palette=palette)
    else:
        sprite = _load(src)
    frames_list = _animate.generate_frames(sprite, motion=motion, frames=frames, amplitude=amplitude)
    res = _write_anim_bundle(frames_list, Path(out_dir), fps, motion, indexed, gif, gif_upscale)
    res["motion"] = motion
    return res


def assemble_animation(
    frame_sources: list[str],
    out_dir: str | Path,
    fps: int = 12,
    target_height: int = 64,
    colors: int = 28,
    outline: bool = True,
    indexed: bool = False,
    gif: bool = True,
    gif_upscale: int = 4,
    pixelize: bool = True,
    palette: str | None = None,
) -> dict:
    """여러 포즈 프레임(아티스트/AI 생성)을 공유 팔레트·공통 스케일로 애니로 조립.

    N 프레임을 공통 bbox 로 정렬하고 단일 팔레트를 공유(깜빡임 방지) → 개별 PNG +
    스프라이트시트 + 타이밍 JSON + 루프 GIF.

    pixelize=True(기본): 일러스트 프레임을 target_height 로 감마보정 다운스케일 +
      OKLab k-means 팔레트 + (옵션)selout 아웃라인. (256px 일러 → 게임 스프라이트)
    pixelize=False: 이미 도트인 프레임을 원해상도로 정렬·팩만(재픽셀화·아웃라인 없음).
      palette 를 주면 그 팔레트로 스냅해 통일, 없으면 색 그대로 유지.
    """
    imgs = [_load(s) for s in frame_sources if Path(s).exists()]
    if len(imgs) < 2:
        raise ValueError("최소 2개 프레임 필요")

    # 공통 bbox 로 크롭(정렬)
    boxes = [b for b in (im.getchannel("A").getbbox() for im in imgs) if b]
    if boxes:
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
               max(b[2] for b in boxes), max(b[3] for b in boxes))
        imgs = [im.crop(box) for im in imgs]

    if pixelize:
        w, h = imgs[0].size
        tw = max(1, round(w * (target_height / h)))
        smalls = [color.clean_silhouette(color.hard_alpha(color.resize_linear_premult(im, (tw, target_height)))) for im in imgs]
        pal = export.resolve_palette(palette)
        if pal is None:
            combo = Image.new("RGBA", (tw * len(smalls), target_height), (0, 0, 0, 0))
            for i, s in enumerate(smalls):
                combo.alpha_composite(s, (i * tw, 0))
            pal = color.extract_palette_kmeans(combo, colors)
        frames_list = []
        for s in smalls:
            q = color.hard_alpha(color.snap_to_palette(s, pal))
            if outline:
                q = color.add_outline(q, style="selout")
            frames_list.append(q)
        shared_n = len(pal)
    else:
        # 이미 도트: 원해상도 유지, 필요 시에만 팔레트 스냅
        pal = export.resolve_palette(palette)
        frames_list = []
        for im in imgs:
            f = color.hard_alpha(im, 128)
            if pal is not None:
                f = color.hard_alpha(color.snap_to_palette(f, pal))
            frames_list.append(f)
        shared_n = len(pal) if pal else None

    # 캔버스 크기 통일(중앙 정렬)
    W = max(f.width for f in frames_list)
    H = max(f.height for f in frames_list)
    norm = []
    for f in frames_list:
        c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        c.alpha_composite(f, ((W - f.width) // 2, (H - f.height) // 2))
        norm.append(c)

    res = _write_anim_bundle(norm, Path(out_dir), fps, "assembled", indexed, gif, gif_upscale)
    res["shared_palette_colors"] = shared_n
    return res


# ---------- 컷아웃 스켈레탈 애니메이션 ----------

def save_rig(rig: dict, path: str | Path) -> dict:
    """리그를 JSON + 파트 PNG 로 저장(사용자 저작/버전관리 가능)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    spec = {"canvas": rig.get("canvas", [64, 64]), "parts": {}, "skeleton": rig["skeleton"],
            "clips": rig.get("clips", {})}
    for name, p in rig["parts"].items():
        img = p.get("_image")
        if img is not None:
            img.save(path.parent / p["image"])
        spec["parts"][name] = {k: v for k, v in p.items() if k != "_image"}
    path.write_text(json.dumps(spec, indent=2, ensure_ascii=False))
    return {"rig_file": str(path), "parts": list(spec["parts"]), "clips": list(spec["clips"])}


def load_rig(path: str | Path) -> dict:
    """JSON 리그를 읽고 파트 이미지를 로드('_image' 채움)."""
    path = Path(path)
    spec = json.loads(path.read_text())
    _rig.load_part_images(spec, lambda rel: Image.open(path.parent / rel))
    return spec


_BUILTIN_RIGS = {"biped": _rig.biped_template, "humanoid": _rig.humanoid_side_template}


def create_demo_rig(out_dir: str | Path) -> dict:
    """빌트인 2족 캐릭터 리그(파트+스켈레톤+walk/idle/wave)를 디스크에 저장(시작 템플릿)."""
    out_dir = Path(out_dir)
    rig = _rig.biped_template()
    return save_rig(rig, out_dir / "rig.json")


def export_rig_kit(out_dir: str | Path, character: str = "a character", kind: str = "humanoid") -> dict:
    """리그 킷(계약서) 저장 — rig.json + 파츠 PNG + 배치 가이드 + 생성 프롬프트 + README.

    아티스트/AI 가 이 규격(파츠 슬롯·크기·피벗)에 맞춰 아트만 그리거나 생성하면
    리그가 자동으로 물린다. '리깅용 스프라이트를 처음부터 규격에 맞게 뽑는' 워크플로우.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if kind not in _BUILTIN_RIGS:
        raise KeyError(f"kind '{kind}' 없음. 사용 가능: {', '.join(_BUILTIN_RIGS)}")
    rig = _BUILTIN_RIGS[kind]()

    save_rig(rig, out_dir / "rig.json")
    _rig.render_rig_guide(rig).save(out_dir / "layout_guide.png")
    prompts = _rig.part_prompts(rig, character)

    lines = [f"# {kind} 리그 킷 — {character}", "",
             "이 규격에 맞춰 각 파츠를 그리거나 생성해 `rig.json` 옆 PNG 를 교체하면,",
             "`animate_rig` 이 그대로 walk/run/idle/attack 을 렌더한다.",
             "", "## 파츠 슬롯 (layout_guide.png 참고)", ""]
    for name, prompt in prompts.items():
        lines.append(f"### {name}\n{prompt}\n")
    lines += ["## 사용", "```", f"# 파츠 PNG 교체 후",
              f"animate_rig('{out_dir}/rig.json', out_dir, clip='walk')", "```"]
    (out_dir / "prompts.md").write_text("\n".join(lines))

    return {
        "kit_dir": str(out_dir),
        "rig_file": str(out_dir / "rig.json"),
        "layout_guide": str(out_dir / "layout_guide.png"),
        "prompts": str(out_dir / "prompts.md"),
        "parts": list(rig["parts"]),
        "clips": list(rig["clips"]),
    }


def animate_rig(
    rig: str | Path | dict,
    out_dir: str | Path,
    clip: str = "walk",
    frames: int = 12,
    fps: int | None = None,
    palette: str | None = None,
    indexed: bool = False,
    gif: bool = True,
    gif_upscale: int = 4,
) -> dict:
    """컷아웃 리그로 실제 프레임별 포즈 애니를 렌더(진짜 애니메이션).

    rig: 리그 dict, 또는 rig.json 경로, 또는 "biped"(빌트인 템플릿).
    clip: 리그에 정의된 클립 이름(빌트인은 walk/idle/wave).
    출력 = 프레임 PNG + 스프라이트시트 + 타이밍 JSON + 루프 GIF.
    """
    if isinstance(rig, str) and rig in _BUILTIN_RIGS:
        rig = _BUILTIN_RIGS[rig]()
    elif isinstance(rig, (str, Path)):
        rig = load_rig(rig)

    canvas = tuple(rig.get("canvas", [64, 64]))
    if clip not in rig.get("clips", {}):
        raise KeyError(f"클립 '{clip}' 없음. 사용 가능: {', '.join(rig.get('clips', {}))}")
    clip_def = rig["clips"][clip]
    fps = fps or clip_def.get("fps", 12)

    frames_list = _rig.render_clip(rig, clip_def, frames, canvas)
    pal = export.resolve_palette(palette)
    cleaned = []
    for f in frames_list:
        f = color.hard_alpha(f, 128)
        if pal is not None:
            f = color.hard_alpha(color.snap_to_palette(f, pal), 128)
        cleaned.append(f)

    res = _write_anim_bundle(cleaned, Path(out_dir), fps, f"rig:{clip}", indexed, gif, gif_upscale)
    res["clip"] = clip
    res["clips_available"] = list(rig.get("clips", {}))
    return res
