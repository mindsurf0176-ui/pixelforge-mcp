"""컷아웃(퍼펫) 스켈레탈 애니메이션 — 파트 레이어를 뼈로 묶어 실제 움직임을 만든다.

Spine/DragonBones/Godot Cutout 과 같은 방식: 캐릭터를 파트(몸통·머리·팔·다리)로
나누고, 부모-자식 관절 트리(FK)에 붙인 뒤, 관절 회전/이동을 키프레임으로 돌려
프레임별로 서로 다른 포즈를 합성한다. 절차적 워프가 아니라 진짜 프레임 애니메이션.

리그/클립은 순수 dict(JSON 직렬화 가능)라 사용자가 직접 저작할 수 있다.
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

from . import color


# ---------- 키프레임 샘플링 ----------

def _sample(track: list[list[float]] | None, t: float, default: float = 0.0) -> float:
    """[[time, value], ...] 트랙을 t∈[0,1] 에서 선형 보간(루프)."""
    if not track:
        return default
    if len(track) == 1:
        return track[0][1]
    # t 를 [0,1) 로 래핑
    t = t % 1.0
    for i in range(len(track) - 1):
        t0, v0 = track[i]
        t1, v1 = track[i + 1]
        if t0 <= t <= t1:
            f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            return v0 + (v1 - v0) * f
    return track[-1][1]


# ---------- FK: 관절 월드 변환 ----------

def _world_transforms(skeleton: dict, clip: dict, t: float) -> dict:
    """각 관절의 월드 (angle_deg, x, y) 를 FK 로 계산."""
    tracks = clip.get("tracks", {})
    out: dict[str, tuple[float, float, float]] = {}

    def solve(name: str) -> tuple[float, float, float]:
        if name in out:
            return out[name]
        j = skeleton[name]
        tr = tracks.get(name, {})
        local_angle = _sample(tr.get("rotation"), t, 0.0)
        ox, oy = j.get("offset", [0.0, 0.0])
        oax = _sample(tr.get("offset_x"), t, 0.0)
        oay = _sample(tr.get("offset_y"), t, 0.0)
        parent = j.get("parent")
        if parent is None:
            out[name] = (local_angle, ox + oax, oy + oay)
        else:
            pa, px, py = solve(parent)
            a = math.radians(pa)
            rx = ox * math.cos(a) - oy * math.sin(a)
            ry = ox * math.sin(a) + oy * math.cos(a)
            out[name] = (pa + local_angle, px + rx + oax, py + ry + oay)
        return out[name]

    for n in skeleton:
        solve(n)
    return out


# ---------- 파트 회전(피벗 기준, nearest) ----------

def _rot_about_pivot(img: Image.Image, angle: float, pivot: tuple[float, float]):
    """파트를 피벗 중심으로 nearest 회전. (회전이미지, 회전후 피벗좌표) 반환."""
    w, h = img.size
    px, py = pivot
    d = int(math.ceil(math.hypot(w, h))) * 2 + 2
    canvas = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    cx, cy = d // 2, d // 2
    canvas.alpha_composite(img, (int(round(cx - px)), int(round(cy - py))))
    if angle % 360 != 0:
        canvas = canvas.rotate(angle, resample=Image.NEAREST, center=(cx, cy))
    return canvas, (cx, cy)


# ---------- 프레임 / 클립 렌더 ----------

def render_frame(rig: dict, clip: dict, t: float, size: tuple[int, int]) -> Image.Image:
    """t∈[0,1] 에서 한 프레임 합성(z 순 정렬)."""
    tf = _world_transforms(rig["skeleton"], clip, t)
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    parts = sorted(rig["parts"].items(), key=lambda kv: kv[1].get("z", 0))
    for _, part in parts:
        joint = tf[part["joint"]]
        angle, wx, wy = joint
        rot, piv = _rot_about_pivot(part["_image"], angle, part["pivot"])
        canvas.alpha_composite(rot, (int(round(wx - piv[0])), int(round(wy - piv[1]))))
    return canvas


def render_clip(rig: dict, clip: dict, frames: int, size: tuple[int, int]) -> list[Image.Image]:
    """루프 클립을 frames 장으로 렌더."""
    return [render_frame(rig, clip, i / frames, size) for i in range(frames)]


def load_part_images(rig: dict, resolver) -> dict:
    """rig['parts'][*]['image'] 경로를 resolver(path)->PIL 로 읽어 '_image' 에 채운다."""
    for part in rig["parts"].values():
        if "_image" not in part:
            part["_image"] = resolver(part["image"]).convert("RGBA")
    return rig


# ---------- 빌트인 리그 템플릿 (자체 완결 데모/시작점) ----------

def _biped_parts() -> dict[str, Image.Image]:
    BODY, BODY_L, BELLY = (86, 170, 178), (150, 214, 214), (232, 240, 226)
    LIMB, OUT_C, CHEEK = (78, 150, 158), (36, 54, 62), (240, 170, 180)

    def outline(im):
        return color.add_outline(im, color=OUT_C, width=1, style="solid")

    torso = Image.new("RGBA", (22, 26), (0, 0, 0, 0))
    d = ImageDraw.Draw(torso)
    d.rounded_rectangle((2, 2, 19, 23), radius=8, fill=BODY)
    d.ellipse((6, 8, 15, 22), fill=BELLY)
    d.rounded_rectangle((4, 2, 17, 8), radius=5, fill=BODY_L)

    head = Image.new("RGBA", (24, 22), (0, 0, 0, 0))
    d = ImageDraw.Draw(head)
    d.ellipse((2, 2, 21, 20), fill=BODY)
    d.ellipse((5, 3, 18, 12), fill=BODY_L)
    d.ellipse((8, 9, 11, 13), fill=OUT_C)
    d.ellipse((14, 9, 17, 13), fill=OUT_C)
    d.ellipse((6, 13, 9, 16), fill=CHEEK)
    d.ellipse((16, 13, 19, 16), fill=CHEEK)

    def limb(w, h, foot=False):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dd = ImageDraw.Draw(im)
        dd.rounded_rectangle((1, 1, w - 2, h - 2), radius=(w - 2) // 2, fill=LIMB)
        if foot:
            dd.ellipse((0, h - 7, w - 1, h - 1), fill=BODY_L)
        return im

    return {
        "torso": outline(torso),
        "head": outline(head),
        "arm_l": outline(limb(8, 18)),
        "arm_r": outline(limb(8, 18)),
        "leg_l": outline(limb(9, 18, foot=True)),
        "leg_r": outline(limb(9, 18, foot=True)),
    }


def biped_template() -> dict:
    """빌트인 2족 캐릭터 리그(파트 그림 포함 '_image') + walk/idle/wave 클립.

    자체 완결 데모이자 사용자 리그 저작의 시작점. 외부 에셋 불필요.
    """
    imgs = _biped_parts()
    return _biped_spec(imgs)


def _biped_spec(imgs: dict) -> dict:
    return {
        "canvas": [52, 60],
        "parts": {
            "leg_l": {"image": "leg_l.png", "pivot": [5, 2], "joint": "hip_l", "z": 1, "_image": imgs["leg_l"]},
            "leg_r": {"image": "leg_r.png", "pivot": [5, 2], "joint": "hip_r", "z": 1, "_image": imgs["leg_r"]},
            "arm_l": {"image": "arm_l.png", "pivot": [5, 2], "joint": "sh_l", "z": 2, "_image": imgs["arm_l"]},
            "torso": {"image": "torso.png", "pivot": [11, 5], "joint": "spine", "z": 3, "_image": imgs["torso"]},
            "arm_r": {"image": "arm_r.png", "pivot": [5, 2], "joint": "sh_r", "z": 4, "_image": imgs["arm_r"]},
            "head": {"image": "head.png", "pivot": [12, 17], "joint": "neck", "z": 5, "_image": imgs["head"]},
        },
        "skeleton": {
            "root": {"parent": None, "offset": [26, 36]},
            "spine": {"parent": "root", "offset": [0, -2]},
            "neck": {"parent": "spine", "offset": [0, -4]},
            "sh_l": {"parent": "spine", "offset": [-8, -2]},
            "sh_r": {"parent": "spine", "offset": [8, -2]},
            "hip_l": {"parent": "root", "offset": [-5, 2]},
            "hip_r": {"parent": "root", "offset": [5, 2]},
        },
        "clips": {
            "walk": {"fps": 12, "tracks": {
                "hip_l": {"rotation": [[0, 26], [0.5, -26], [1, 26]]},
                "hip_r": {"rotation": [[0, -26], [0.5, 26], [1, -26]]},
                "sh_l": {"rotation": [[0, -20], [0.5, 20], [1, -20]]},
                "sh_r": {"rotation": [[0, 20], [0.5, -20], [1, 20]]},
                "root": {"offset_y": [[0, 0], [0.25, -2], [0.5, 0], [0.75, -2], [1, 0]]},
                "spine": {"rotation": [[0, 3], [0.5, -3], [1, 3]]},
            }},
            "idle": {"fps": 8, "tracks": {
                "spine": {"rotation": [[0, 0], [0.5, 2.5], [1, 0]]},
                "root": {"offset_y": [[0, 0], [0.5, -1], [1, 0]]},
                "sh_l": {"rotation": [[0, 4], [0.5, 8], [1, 4]]},
                "sh_r": {"rotation": [[0, -4], [0.5, -8], [1, -4]]},
            }},
            "wave": {"fps": 12, "tracks": {
                "sh_r": {"rotation": [[0, -20], [0.15, 160], [0.35, 145], [0.55, 172], [0.75, 145], [0.9, 160], [1, -20]]},
                "spine": {"rotation": [[0, 0], [0.5, -2], [1, 0]]},
                "root": {"offset_y": [[0, 0], [0.5, -1], [1, 0]]},
            }},
        },
    }


# ---------- 옆모습 휴머노이드 리그(2관절 팔다리) ----------

def _humanoid_parts() -> dict[str, Image.Image]:
    OUT_C = (34, 40, 58)
    SKIN, SKIN_D = (224, 178, 150), (200, 150, 120)
    ARMOR, ARMOR_L = (70, 110, 180), (120, 165, 225)
    PANTS, PANTS_D, BOOT = (54, 64, 92), (44, 52, 76), (40, 46, 66)

    def outline(im):
        return color.add_outline(im, color=OUT_C, width=1, style="solid")

    def capsule(w, h, col, cap=False):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((1, 1, w - 2, h - 2), radius=(w - 2) // 2, fill=col)
        if cap:
            d.ellipse((0, h - 7, w - 1, h - 1), fill=BOOT)
        return outline(im)

    torso = Image.new("RGBA", (20, 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(torso)
    d.rounded_rectangle((2, 1, 17, 28), radius=6, fill=ARMOR)
    d.rounded_rectangle((4, 1, 15, 10), radius=4, fill=ARMOR_L)

    head = Image.new("RGBA", (18, 18), (0, 0, 0, 0))
    d = ImageDraw.Draw(head)
    d.ellipse((2, 2, 15, 16), fill=SKIN)
    d.ellipse((4, 3, 15, 9), fill=(60, 70, 95))
    d.ellipse((11, 8, 13, 11), fill=OUT_C)

    return {
        "torso": outline(torso),
        "head": outline(head),
        "uarm_f": capsule(7, 14, ARMOR_L), "uarm_b": capsule(7, 14, ARMOR),
        "farm_f": capsule(6, 14, SKIN), "farm_b": capsule(6, 14, SKIN_D),
        "thigh_f": capsule(8, 16, PANTS), "thigh_b": capsule(8, 16, PANTS_D),
        "shin_f": capsule(8, 17, PANTS, cap=True), "shin_b": capsule(8, 17, PANTS_D, cap=True),
    }


def humanoid_side_template() -> dict:
    """옆모습 2족 휴머노이드 리그(팔꿈치·무릎 굽힘) + idle/walk/run/punch 클립.

    2관절 팔다리라 진짜 gait(무릎 굽힘·팔 스윙)가 나온다. 사용자 리그 저작의
    기준 규격 — 이 파츠 슬롯에 맞춰 아트를 그리거나 생성하면 리그가 자동으로 물린다.
    """
    P = _humanoid_parts()

    def pv(part, fx=0.5, fy=0.0):
        im = P[part]
        return [round(im.width * fx), round(im.height * fy)]

    return {
        "canvas": [72, 96],
        "view": "side",
        "parts": {
            "thigh_b": {"image": "thigh_b.png", "pivot": pv("thigh_b"), "joint": "hip_b", "z": 0, "_image": P["thigh_b"]},
            "shin_b": {"image": "shin_b.png", "pivot": pv("shin_b"), "joint": "kn_b", "z": 0, "_image": P["shin_b"]},
            "uarm_b": {"image": "uarm_b.png", "pivot": pv("uarm_b"), "joint": "sh_b", "z": 1, "_image": P["uarm_b"]},
            "farm_b": {"image": "farm_b.png", "pivot": pv("farm_b"), "joint": "el_b", "z": 1, "_image": P["farm_b"]},
            "torso": {"image": "torso.png", "pivot": [10, 28], "joint": "spine", "z": 2, "_image": P["torso"]},
            "head": {"image": "head.png", "pivot": [9, 16], "joint": "neck", "z": 3, "_image": P["head"]},
            "thigh_f": {"image": "thigh_f.png", "pivot": pv("thigh_f"), "joint": "hip_f", "z": 4, "_image": P["thigh_f"]},
            "shin_f": {"image": "shin_f.png", "pivot": pv("shin_f"), "joint": "kn_f", "z": 4, "_image": P["shin_f"]},
            "uarm_f": {"image": "uarm_f.png", "pivot": pv("uarm_f"), "joint": "sh_f", "z": 5, "_image": P["uarm_f"]},
            "farm_f": {"image": "farm_f.png", "pivot": pv("farm_f"), "joint": "el_f", "z": 5, "_image": P["farm_f"]},
        },
        "skeleton": {
            "root": {"parent": None, "offset": [36, 54]},
            "spine": {"parent": "root", "offset": [0, 0]},
            "neck": {"parent": "spine", "offset": [0, -27]},
            "sh_f": {"parent": "spine", "offset": [1, -25]},
            "el_f": {"parent": "sh_f", "offset": [0, 12]},
            "sh_b": {"parent": "spine", "offset": [-1, -25]},
            "el_b": {"parent": "sh_b", "offset": [0, 12]},
            "hip_f": {"parent": "root", "offset": [2, 0]},
            "kn_f": {"parent": "hip_f", "offset": [0, 15]},
            "hip_b": {"parent": "root", "offset": [-2, 0]},
            "kn_b": {"parent": "hip_b", "offset": [0, 15]},
        },
        "clips": {
            "idle": {"fps": 8, "tracks": {
                "spine": {"rotation": [[0, 3], [0.5, 5], [1, 3]]},
                "root": {"offset_y": [[0, 0], [0.5, -1], [1, 0]]},
                "sh_f": {"rotation": [[0, 2], [0.5, 5], [1, 2]]},
                "sh_b": {"rotation": [[0, -2], [0.5, -5], [1, -2]]},
                "head": {"rotation": [[0, 0], [0.5, 1], [1, 0]]},
            }},
            "walk": {"fps": 10, "tracks": {
                "hip_f": {"rotation": [[0, 28], [0.5, -24], [1, 28]]},
                "kn_f": {"rotation": [[0, 8], [0.15, 45], [0.4, 8], [0.5, 2], [1, 8]]},
                "hip_b": {"rotation": [[0, -24], [0.5, 28], [1, -24]]},
                "kn_b": {"rotation": [[0, 2], [0.5, 8], [0.65, 45], [0.9, 8], [1, 2]]},
                "sh_f": {"rotation": [[0, -20], [0.5, 20], [1, -20]]},
                "el_f": {"rotation": [[0, 12], [0.5, 20], [1, 12]]},
                "sh_b": {"rotation": [[0, 20], [0.5, -20], [1, 20]]},
                "el_b": {"rotation": [[0, 20], [0.5, 12], [1, 20]]},
                "root": {"offset_y": [[0, 0], [0.25, -2], [0.5, 0], [0.75, -2], [1, 0]]},
                "spine": {"rotation": [[0, 4], [1, 4]]},
            }},
            "run": {"fps": 12, "tracks": {
                "hip_f": {"rotation": [[0, 42], [0.5, -36], [1, 42]]},
                "kn_f": {"rotation": [[0, 20], [0.15, 75], [0.45, 15], [0.5, 8], [1, 20]]},
                "hip_b": {"rotation": [[0, -36], [0.5, 42], [1, -36]]},
                "kn_b": {"rotation": [[0, 8], [0.5, 20], [0.65, 75], [0.9, 20], [1, 8]]},
                "sh_f": {"rotation": [[0, -42], [0.5, 42], [1, -42]]},
                "el_f": {"rotation": [[0, 55], [0.5, 70], [1, 55]]},
                "sh_b": {"rotation": [[0, 42], [0.5, -42], [1, 42]]},
                "el_b": {"rotation": [[0, 70], [0.5, 55], [1, 70]]},
                "root": {"offset_y": [[0, -2], [0.25, -5], [0.5, -2], [0.75, -5], [1, -2]]},
                "spine": {"rotation": [[0, 14], [1, 14]]},
            }},
            "punch": {"fps": 12, "tracks": {
                "sh_f": {"rotation": [[0, -10], [0.25, -95], [0.4, -100], [0.7, -80], [1, -10]]},
                "el_f": {"rotation": [[0, 40], [0.25, 5], [0.4, 0], [0.7, 30], [1, 40]]},
                "sh_b": {"rotation": [[0, 10], [0.3, 40], [1, 10]]},
                "spine": {"rotation": [[0, 3], [0.25, -6], [0.45, -8], [0.7, 2], [1, 3]]},
                "root": {"offset_x": [[0, 0], [0.35, 3], [0.6, 1], [1, 0]]},
            }},
        },
    }


def rest_transforms(rig: dict) -> dict:
    """rest(무동작) 관절 월드 변환 — 배치 가이드 계산용."""
    return _world_transforms(rig["skeleton"], {"tracks": {}}, 0.0)


def render_rig_guide(rig: dict, scale: int = 6) -> Image.Image:
    """리그 배치 가이드 — 각 파츠 슬롯의 rest 위치/크기/피벗을 라벨링한 계약서 이미지.

    아티스트가 '어떤 파츠를 어디에 얼마 크기로, 피벗은 어디' 그려야 하는지 한눈에 본다.
    """
    W, H = rig["canvas"]
    tf = rest_transforms(rig)
    base = render_frame(rig, {"tracks": {}}, 0.0, (W, H)).convert("RGBA")
    # 반투명 실루엣 + 격자
    img = Image.new("RGBA", (W * scale, H * scale), (250, 250, 252, 255))
    ghost = base.resize((W * scale, H * scale), Image.NEAREST)
    ghost.putalpha(ghost.getchannel("A").point(lambda a: a // 3))
    img.alpha_composite(ghost)
    d = ImageDraw.Draw(img)
    for name, part in sorted(rig["parts"].items(), key=lambda kv: kv[1].get("z", 0)):
        im = part["_image"]
        ang, jx, jy = tf[part["joint"]]
        px, py = part["pivot"]
        x0, y0 = (jx - px) * scale, (jy - py) * scale
        x1, y1 = x0 + im.width * scale, y0 + im.height * scale
        d.rectangle((x0, y0, x1, y1), outline=(90, 130, 210, 255), width=1)
        d.text((x0 + 2, y0 + 1), name, fill=(40, 60, 110, 255))
        # 피벗(관절) 마커
        d.ellipse((jx * scale - 2, jy * scale - 2, jx * scale + 2, jy * scale + 2), fill=(220, 60, 60, 255))
    d.text((4, H * scale - 12), f"rig slots ({len(rig['parts'])} parts) — red dot = pivot/joint", fill=(80, 80, 90, 255))
    return img


def part_prompts(rig: dict, character: str = "a character") -> dict[str, str]:
    """파츠별 AI 생성 프롬프트(사용자 nano/일러 파이프라인용). 슬롯 크기·피벗 포함."""
    tf = rest_transforms(rig)
    view = rig.get("view", "side")
    out = {}
    for name, part in rig["parts"].items():
        im = part.get("_image")
        w, h = (im.width, im.height) if im is not None else ("?", "?")
        px, py = part["pivot"]
        limb = name.replace("_f", " (front)").replace("_b", " (back)")
        out[name] = (
            f"isolated {limb} of {character}, {view} view, on fully transparent background, "
            f"consistent art style/palette with the reference sheet, drawn slightly past the joint "
            f"so rotation shows no gap. target ~{w}x{h}px. pivot(joint) at local ({px},{py})."
        )
    return out
