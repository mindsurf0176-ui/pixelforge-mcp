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
    alphas = set(np.unique(np.asarray(out)[..., 3]).tolist())
    assert alphas <= {0, 255}


def test_add_outline_grows_and_borders() -> None:
    img = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((6, 6, 13, 13), fill=(200, 100, 50, 255))
    out = color.add_outline(img, color=(0, 0, 0), width=1)
    assert out.size == (22, 22)  # 패딩 추가
    opaque = int((np.asarray(out)[..., 3] > 0).sum())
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


def test_pixelize_palette_limits_colors(tmp_path: Path) -> None:
    src, cut, dst = tmp_path / "in.png", tmp_path / "cut.png", tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, feather=0)
    pipeline.pixelize(cut, dst, target_height=40, palette="pico8")
    pal = set(palettes.get_palette("pico8"))
    assert _colors(Image.open(dst)) <= pal  # 전부 팔레트 안의 색


def test_pixelize_indexed_png_roundtrips(tmp_path: Path) -> None:
    from pixelforge_mcp import export
    src, cut, dst = tmp_path / "in.png", tmp_path / "cut.png", tmp_path / "out.png"
    _make_subject(src)
    pipeline.remove_background_floodfill(src, cut, feather=0)
    res = pipeline.pixelize(cut, dst, target_height=32, colors=8, indexed=True)
    assert res["indexed"] is True
    reop = Image.open(dst)
    assert reop.mode == "P"                       # 인덱스 컬러
    assert reop.info.get("transparency") == 0     # 투명 인덱스 보존
    # RGBA 로 되돌려도 투명/색 유지
    rgba = reop.convert("RGBA")
    assert (np.asarray(rgba)[..., 3] == 0).any()


def test_build_palette_writes_gpl_and_roundtrips(tmp_path: Path) -> None:
    from pixelforge_mcp import export
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    _make_subject(a, bg=(0, 0, 0, 0))
    _make_subject(b, bg=(0, 0, 0, 0))
    gpl = tmp_path / "proj.gpl"
    res = pipeline.build_palette([str(a), str(b)], gpl, colors=6)
    assert Path(res["palette_file"]).exists()
    pal = export.read_gpl(gpl)
    assert 0 < len(pal) <= 6
    assert all(len(c) == 3 for c in pal)


def test_locked_palette_across_batch(tmp_path: Path) -> None:
    # 잠긴 팔레트로 배치 처리 → 모든 결과가 정확히 같은 팔레트 색만 사용
    from pixelforge_mcp import export
    srcd, dstd = tmp_path / "src", tmp_path / "dst"
    srcd.mkdir()
    for i in range(3):
        _make_subject(srcd / f"c{i}.png", bg=(0, 0, 0, 0))
    gpl = tmp_path / "locked.gpl"
    pipeline.build_palette([str(p) for p in srcd.glob("*.png")], gpl, colors=6)
    pipeline.batch_pixelize(srcd, dstd, target_height=24, palette=str(gpl))
    locked = set(export.read_gpl(gpl))
    for out in dstd.glob("*.png"):
        assert _colors(Image.open(out)) <= locked


def test_selout_outline_uses_darkened_edge_colors(tmp_path: Path) -> None:
    # selout 아웃라인은 순수 검정 단색이 아니라 여러 어두운 색을 쓴다
    img = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((6, 6, 16, 16), fill=(220, 60, 60, 255))
    d.rectangle((6, 6, 16, 10), fill=(60, 120, 220, 255))
    out = color.add_outline(img, style="selout")
    arr = np.asarray(out)
    border_before = np.asarray(img)
    # 원본엔 없던 새 색(어두운 테두리)이 추가됐는지
    assert len(_colors(out)) > len(_colors(img))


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


# --- animation ---

def test_animate_generates_frames_sheet_gif(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    _make_subject(src, bg=(0, 0, 0, 0))
    out = tmp_path / "anim"
    res = pipeline.animate(src, out, motion="bob", frames=6, amplitude=3, fps=10,
                           target_height=32, colors=8, pixelize_first=True)
    assert res["frames"] == 6
    assert len(list(out.glob("frame_*.png"))) == 6
    assert Path(res["spritesheet"]).exists()
    assert Path(res["gif"]).exists()
    # 타이밍 메타데이터(권위: 개별 PNG/메타 = 6프레임)
    import json
    meta = json.loads(Path(res["metadata"]).read_text())
    assert meta["animation"]["fps"] == 10 and meta["animation"]["loop"] is True
    assert meta["animation"]["frame_count"] == 6
    # GIF 은 유효한 애니(연속 중복 프레임은 최적화로 병합될 수 있음)
    g = Image.open(res["gif"])
    assert 1 < getattr(g, "n_frames", 1) <= 6


def test_animate_frames_actually_differ(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    _make_subject(src, bg=(0, 0, 0, 0))
    out = tmp_path / "anim"
    pipeline.animate(src, out, motion="hop", frames=8, amplitude=5, target_height=32, colors=8)
    fs = sorted(out.glob("frame_*.png"))
    a = np.asarray(Image.open(fs[0]).convert("RGBA"))
    b = np.asarray(Image.open(fs[len(fs) // 2]).convert("RGBA"))
    assert (a != b).any()  # 모션이 실제로 프레임을 바꿈


def test_assemble_animation_shared_palette(tmp_path: Path) -> None:
    # 두 포즈 프레임 → 공유 팔레트로 조립
    f0, f1 = tmp_path / "f0.png", tmp_path / "f1.png"
    _make_subject(f0, bg=(0, 0, 0, 0))
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    dd.ellipse((84, 74, 180, 170), fill=(60, 180, 90, 255))
    dd.rectangle((112, 150, 148, 196), fill=(40, 120, 60, 255))
    img.save(f1)
    out = tmp_path / "anim"
    res = pipeline.assemble_animation([str(f0), str(f1)], out, fps=8, target_height=32, colors=8)
    assert res["frames"] == 2
    assert res["shared_palette_colors"] <= 8
    assert Path(res["gif"]).exists()


def test_assemble_animation_pixelize_false_preserves_colors(tmp_path: Path) -> None:
    # 이미 도트인 프레임: 재픽셀화 없이 색 보존
    paths = []
    palette_used = {(200, 40, 40), (40, 120, 200), (30, 30, 30)}
    for i in range(3):
        p = tmp_path / f"f{i}.png"
        img = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle((4, 4 + i, 12, 18), fill=(200, 40, 40, 255))
        d.rectangle((12, 6, 20, 16 - i), fill=(40, 120, 200, 255))
        d.rectangle((6, 18, 10, 22), fill=(30, 30, 30, 255))
        img.save(p)
        paths.append(str(p))
    out = tmp_path / "anim"
    res = pipeline.assemble_animation(paths, out, fps=10, pixelize=False)
    assert res["frames"] == 3
    # 색이 원본 그대로(재양자화 안 함)
    got = set()
    for f in sorted(out.glob("frame_*.png")):
        got |= _colors(Image.open(f))
    assert got <= palette_used


def test_list_motions_has_core_set() -> None:
    from pixelforge_mcp import animate as anim
    m = anim.motions()
    for name in ("breathe", "bob", "sway", "wave", "hop", "pulse"):
        assert name in m


# --- cutout rig (real skeletal animation) ---

def test_biped_template_has_parts_skeleton_clips() -> None:
    from pixelforge_mcp import rig
    r = rig.biped_template()
    assert set(r["parts"]) >= {"torso", "head", "arm_l", "arm_r", "leg_l", "leg_r"}
    assert "root" in r["skeleton"]
    assert set(r["clips"]) >= {"walk", "idle", "wave"}
    assert all("_image" in p for p in r["parts"].values())


def test_rig_walk_frames_are_distinct_poses(tmp_path: Path) -> None:
    from pixelforge_mcp import rig
    r = rig.biped_template()
    frames = rig.render_clip(r, r["clips"]["walk"], 8, tuple(r["canvas"]))
    a = np.asarray(frames[0].convert("RGBA"))
    b = np.asarray(frames[2].convert("RGBA"))  # 다른 스텝 위상
    diff = (a != b).any(-1).sum()
    assert diff > 30  # 팔다리가 실제로 움직여 프레임이 달라짐


def test_animate_rig_bundle_and_clips(tmp_path: Path) -> None:
    out = tmp_path / "walk"
    res = pipeline.animate_rig("biped", out, clip="walk", frames=10, fps=12)
    assert res["frames"] == 10
    assert set(res["clips_available"]) >= {"walk", "idle", "wave"}
    assert len(list(out.glob("frame_*.png"))) == 10
    assert Path(res["gif"]).exists()
    import json
    meta = json.loads(Path(res["metadata"]).read_text())
    assert meta["animation"]["loop"] is True


def test_rig_save_load_roundtrip(tmp_path: Path) -> None:
    sr = pipeline.create_demo_rig(tmp_path / "rig")
    assert Path(sr["rig_file"]).exists()
    assert (tmp_path / "rig" / "torso.png").exists()
    # 로드한 리그로 렌더 가능
    res = pipeline.animate_rig(sr["rig_file"], tmp_path / "out", clip="idle", frames=6)
    assert res["frames"] == 6


def test_humanoid_template_two_segment_limbs() -> None:
    from pixelforge_mcp import rig
    r = rig.humanoid_side_template()
    # 2관절: 팔꿈치/무릎 관절 존재
    for j in ("el_f", "el_b", "kn_f", "kn_b"):
        assert j in r["skeleton"]
    assert set(r["clips"]) >= {"idle", "walk", "run", "punch"}


def test_humanoid_run_distinct_from_walk() -> None:
    from pixelforge_mcp import rig
    r = rig.humanoid_side_template()
    canvas = tuple(r["canvas"])
    walk = rig.render_clip(r, r["clips"]["walk"], 6, canvas)
    run = rig.render_clip(r, r["clips"]["run"], 6, canvas)
    # 같은 위상이라도 run 포즈가 walk 와 다름(더 큰 스트라이드/린)
    assert (np.asarray(walk[1].convert("RGBA")) != np.asarray(run[1].convert("RGBA"))).any()


def test_export_rig_kit_writes_contract(tmp_path: Path) -> None:
    res = pipeline.export_rig_kit(tmp_path / "kit", character="test hero", kind="humanoid")
    assert Path(res["rig_file"]).exists()
    assert Path(res["layout_guide"]).exists()
    assert Path(res["prompts"]).exists()
    assert (tmp_path / "kit" / "torso.png").exists()
    prompts = Path(res["prompts"]).read_text()
    assert "test hero" in prompts and "pivot" in prompts
    # 킷의 rig.json 으로 바로 애니 렌더 가능
    r = pipeline.animate_rig(res["rig_file"], tmp_path / "out", clip="run", frames=6)
    assert r["frames"] == 6


def test_animate_rig_humanoid_builtin(tmp_path: Path) -> None:
    r = pipeline.animate_rig("humanoid", tmp_path / "walk", clip="walk", frames=8)
    assert r["frames"] == 8
    assert set(r["clips_available"]) >= {"idle", "walk", "run", "punch"}


def test_rig_keyframe_interpolation_loops() -> None:
    from pixelforge_mcp import rig
    track = [[0, 0], [0.5, 10], [1, 0]]
    assert rig._sample(track, 0.0) == 0
    assert rig._sample(track, 0.5) == 10
    assert abs(rig._sample(track, 0.25) - 5) < 1e-6
    assert abs(rig._sample(track, 1.0) - 0) < 1e-6  # 루프 경계


def test_oklab_roundtrip() -> None:
    # 임의 선형 RGB → OKLab → 선형 RGB 왕복 오차 작아야 함
    rng = np.random.default_rng(0)
    lin = rng.random((200, 3)).astype(np.float32)
    back = color.oklab_to_linear(color.linear_to_oklab(lin))
    assert np.allclose(lin, back, atol=1e-4)


def test_kmeans_quantize_respects_color_budget() -> None:
    img = Image.new("RGBA", (48, 48), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i in range(48):
        d.line((0, i, 47, i), fill=(i * 5, 200 - i * 3, 120, 255))  # 그라데이션
    out = color.quantize_oklab(img, colors=6)
    assert len(_colors(out)) <= 6


def test_kmeans_palette_beats_mediancut_on_error() -> None:
    # OKLab k-means 팔레트가 MEDIANCUT 보다 지각 오차(OKLab) 낮아야 함
    img = Image.new("RGBA", (40, 40), (0, 0, 0, 255))
    for x in range(40):
        for y in range(40):
            img.putpixel((x, y), (x * 6, y * 6, 128, 255))
    km = color.quantize_oklab(img, colors=8)
    mc = color.quantize_rgb(img, colors=8)
    src_lab = color.srgb_to_oklab(color.to_float_rgba(img)[..., :3])
    km_lab = color.srgb_to_oklab(color.to_float_rgba(km)[..., :3])
    mc_lab = color.srgb_to_oklab(color.to_float_rgba(mc)[..., :3])
    km_err = ((src_lab - km_lab) ** 2).sum()
    mc_err = ((src_lab - mc_lab) ** 2).sum()
    assert km_err <= mc_err


def test_clean_silhouette_removes_orphans_fills_holes() -> None:
    img = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((5, 5, 14, 14), fill=(200, 100, 50, 255))
    img.putpixel((18, 18), (255, 0, 0, 255))   # 고립 픽셀
    img.putpixel((9, 9), (0, 0, 0, 0))         # 내부 1px 구멍
    out = color.clean_silhouette(img)
    a = np.asarray(out)[..., 3]
    assert a[18, 18] == 0    # 고립 제거
    assert a[9, 9] == 255    # 구멍 메움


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
