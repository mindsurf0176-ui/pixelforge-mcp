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
