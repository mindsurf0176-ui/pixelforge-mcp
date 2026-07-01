"""절차적 스프라이트 애니메이션 — 정적 도트 한 장에서 루프 애니를 자동 생성.

추가 아트 없이 고전 스프라이트 애니 기법(bob/breathe/sway/wave/hop/pulse)을
결정적 픽셀 그리드 변형으로 적용한다. 픽셀아트라 모든 변형은 정수 오프셋 +
nearest 리샘플로 유지해 색·엣지가 뭉개지지 않는다.

각 모션은 위상 t∈[0,1) 에서 매끄럽게 루프하도록 설계됨.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image

from . import export


def _to_arr(img: Image.Image) -> np.ndarray:
    return np.array(img.convert("RGBA"))


def _crop_content(arr: np.ndarray) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    a = arr[..., 3] > 0
    ys, xs = np.where(a)
    if len(ys) == 0:
        return arr, (0, 0, arr.shape[1], arr.shape[0])
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    return arr[y0:y1, x0:x1], (x0, y0, x1, y1)


def _blank(h: int, w: int) -> np.ndarray:
    return np.zeros((h, w, 4), dtype=np.uint8)


def _paste(canvas: np.ndarray, sprite: np.ndarray, ox: int, oy: int) -> None:
    """sprite 의 불투명 픽셀만 canvas 에 정수 오프셋으로 합성(투명 보존)."""
    ch, cw = canvas.shape[:2]
    sh, sw = sprite.shape[:2]
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(cw, ox + sw), min(ch, oy + sh)
    if x1 <= x0 or y1 <= y0:
        return
    sx0, sy0 = x0 - ox, y0 - oy
    sub = sprite[sy0:sy0 + (y1 - y0), sx0:sx0 + (x1 - x0)]
    m = sub[..., 3] > 0
    canvas[y0:y1, x0:x1][m] = sub[m]


def _vscale(sprite: np.ndarray, sy: float) -> np.ndarray:
    """세로만 nearest 스케일(부피 보존 위해 가로도 반대로 살짝). 팔레트 유지."""
    h, w = sprite.shape[:2]
    nh = max(1, round(h * sy))
    nw = max(1, round(w / max(sy, 1e-3) ** 0.5))  # 살짝만 반대 보정
    im = Image.fromarray(sprite, "RGBA").resize((nw, nh), Image.NEAREST)
    return np.array(im)


def _row_shift(sprite: np.ndarray, dx_of_row) -> np.ndarray:
    """행마다 x 를 정수만큼 이동(웨이브/시어용)."""
    h, w = sprite.shape[:2]
    out = _blank(h, w)
    for y in range(h):
        dx = int(round(dx_of_row(y)))
        if dx == 0:
            out[y] = sprite[y]
        elif dx > 0:
            out[y, dx:] = sprite[y, : w - dx]
        else:
            out[y, : w + dx] = sprite[y, -dx:]
    return out


# --- 모션 리그: (content_sprite, t) -> (transformed_sprite, offset_x, offset_y) ---

def _bob(sp, t, amp):
    return sp, 0, -int(round(amp * math.sin(2 * math.pi * t)))


def _breathe(sp, t, amp):
    sy = 1.0 + (amp / max(sp.shape[0], 1)) * math.sin(2 * math.pi * t) * 4
    scaled = _vscale(sp, sy)
    # 발끝(바닥) 고정
    dy = sp.shape[0] - scaled.shape[0]
    dx = (sp.shape[1] - scaled.shape[1]) // 2
    return scaled, dx, dy


def _sway(sp, t, amp):
    h = sp.shape[0]
    ang = amp * math.sin(2 * math.pi * t)
    return _row_shift(sp, lambda y: ang * (h - 1 - y) / max(h - 1, 1)), 0, 0


def _wave(sp, t, amp):
    h = sp.shape[0]
    wavelength = max(h / 1.5, 2)
    return _row_shift(sp, lambda y: amp * math.sin(2 * math.pi * (t + y / wavelength))), 0, 0


def _pulse(sp, t, amp):
    sy = 1.0 + (amp * 0.04) * math.sin(2 * math.pi * t)
    im = Image.fromarray(sp, "RGBA").resize(
        (max(1, round(sp.shape[1] * sy)), max(1, round(sp.shape[0] * sy))), Image.NEAREST
    )
    scaled = np.array(im)
    dy = (sp.shape[0] - scaled.shape[0]) // 2
    dx = (sp.shape[1] - scaled.shape[1]) // 2
    return scaled, dx, dy


def _hop(sp, t, amp):
    # 한 사이클에 한 번 점프(위로) + 착지 시 살짝 스쿼시
    lift = math.sin(math.pi * t)  # 0→1→0
    oy = -int(round(amp * lift))
    squash = 1.0 - 0.12 * (1 - lift)  # 바닥 근처에서 납작
    scaled = _vscale(sp, squash)
    dy = sp.shape[0] - scaled.shape[0]
    dx = (sp.shape[1] - scaled.shape[1]) // 2
    return scaled, dx, oy + dy


_RIGS = {
    "bob": _bob,
    "float": _bob,
    "breathe": _breathe,
    "sway": _sway,
    "wave": _wave,
    "pulse": _pulse,
    "hop": _hop,
}


def motions() -> list[str]:
    return sorted(set(_RIGS) - {"float"}) + ["float"]


def generate_frames(
    sprite: Image.Image,
    motion: str = "breathe",
    frames: int = 8,
    amplitude: float = 2.0,
) -> list[Image.Image]:
    """정적 스프라이트에서 루프 애니 프레임들을 생성(전부 같은 캔버스 크기)."""
    if motion not in _RIGS:
        raise KeyError(f"알 수 없는 모션 '{motion}'. 사용 가능: {', '.join(motions())}")
    rig = _RIGS[motion]

    arr = _to_arr(sprite)
    content, _ = _crop_content(arr)
    ch, cw = content.shape[:2]

    # 최대 변위를 담을 패딩 계산(모든 프레임 동일 캔버스)
    pad = int(math.ceil(amplitude)) + 2
    H, W = ch + pad * 2, cw + pad * 2

    out = []
    for i in range(frames):
        t = i / frames
        sp, ox, oy = rig(content, t, amplitude)
        canvas = _blank(H, W)
        # 콘텐츠를 바닥 기준으로 중앙 배치 후 리그 오프셋 적용
        base_x = (W - sp.shape[1]) // 2
        base_y = (H - pad) - sp.shape[0]  # 바닥에서 pad 만큼 띄움
        _paste(canvas, sp, base_x + ox, base_y + oy)
        out.append(Image.fromarray(canvas, "RGBA"))
    return out


def shared_palette(frames: list[Image.Image], max_colors: int = 255) -> list[tuple[int, int, int]]:
    """여러 프레임의 불투명 색 합집합(≤max_colors)."""
    cols = set()
    for f in frames:
        arr = np.array(f.convert("RGBA"))
        m = arr[..., 3] > 0
        for c in np.unique(arr[m][:, :3].reshape(-1, 3), axis=0):
            cols.add(tuple(int(v) for v in c))
    return list(cols)[:max_colors]


def render_gif(frames: list[Image.Image], dst: str, fps: int = 12, upscale: int = 1) -> dict:
    """프레임들을 투명 배경 루프 GIF 로 저장(공유 팔레트, 인덱스 0=투명)."""
    pal = shared_palette(frames)
    p_frames = []
    for f in frames:
        if upscale > 1:
            f = f.resize((f.width * upscale, f.height * upscale), Image.NEAREST)
        p_img, _ = export.to_indexed(f, pal)
        p_frames.append(p_img)
    duration = max(20, int(round(1000 / max(fps, 1))))
    p_frames[0].save(
        dst,
        save_all=True,
        append_images=p_frames[1:],
        duration=[duration] * len(p_frames),  # per-frame → 중복 프레임 병합 방지
        loop=0,
        transparency=0,
        disposal=2,
        optimize=False,
    )
    return {"output": dst, "frames": len(frames), "fps": fps, "size": p_frames[0].size}
