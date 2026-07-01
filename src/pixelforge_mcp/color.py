"""색 공간 / 리샘플링 코어 — 픽셀화 품질을 좌우하는 부분.

핵심 원칙:
- 다운스케일은 **선형광(linear light)** 에서 해야 한다. sRGB 값을 그대로 평균하면
  색이 어두워지고 탁해진다(머디 헤일로). 감마 디코드 → 리샘플 → 감마 인코드.
- 알파는 **프리멀티플라이** 후 리샘플해야 가장자리에 검은/투명 띠가 안 생긴다.
"""

from __future__ import annotations

import numpy as np
from PIL import Image


def srgb_to_linear(c: np.ndarray) -> np.ndarray:
    """sRGB(0..1) → 선형광(0..1)."""
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c: np.ndarray) -> np.ndarray:
    """선형광(0..1) → sRGB(0..1)."""
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1 / 2.4)) - 0.055)


def linear_to_oklab(lin: np.ndarray) -> np.ndarray:
    """선형광 RGB(...,3) → OKLab(...,3). 지각적으로 균일한 색 거리용.

    OKLab 에서의 유클리드 거리는 '사람이 보기에 비슷한 색'과 잘 맞아, 빨강이
    보라로 매핑되는 식의 색상 드리프트를 막는다.
    """
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack([
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    ], axis=-1)


def oklab_to_linear(lab: np.ndarray) -> np.ndarray:
    """OKLab(...,3) → 선형광 RGB(...,3). k-means 중심을 색으로 되돌릴 때 사용."""
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return np.stack([
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    ], axis=-1)


def srgb_to_oklab(srgb: np.ndarray) -> np.ndarray:
    """sRGB(0..1) → OKLab."""
    return linear_to_oklab(srgb_to_linear(srgb))


# --- 4x4 Bayer 정렬 디더 매트릭스 (0..1) ---
_BAYER4 = np.array([
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
], dtype=np.float32) / 16.0


def _bayer_offset(shape: tuple[int, int]) -> np.ndarray:
    h, w = shape
    tiled = np.tile(_BAYER4, (h // 4 + 1, w // 4 + 1))[:h, :w]
    return tiled - 0.5  # -0.5..0.5


def _kmeans(pts: np.ndarray, k: int, iters: int, seed: int) -> np.ndarray:
    """OKLab 점들(N,3)에 대해 k-means++ 초기화 + Lloyd 반복 → 중심(k,3)."""
    rng = np.random.default_rng(seed)
    n = len(pts)
    k = min(k, n)
    # k-means++
    first = int(rng.integers(n))
    centers = [pts[first]]
    d2 = ((pts - centers[0]) ** 2).sum(1)
    for _ in range(1, k):
        total = d2.sum()
        if total <= 0:
            centers.append(pts[int(rng.integers(n))])
            continue
        idx = int(rng.choice(n, p=d2 / total))
        centers.append(pts[idx])
        d2 = np.minimum(d2, ((pts - pts[idx]) ** 2).sum(1))
    C = np.array(centers, dtype=np.float32)
    # Lloyd
    for _ in range(iters):
        d = ((pts[:, None, :] - C[None, :, :]) ** 2).sum(2)
        assign = d.argmin(1)
        newC = C.copy()
        for j in range(len(C)):
            m = assign == j
            if m.any():
                newC[j] = pts[m].mean(0)
        if np.allclose(newC, C, atol=1e-5):
            C = newC
            break
        C = newC
    return C


def quantize_oklab(
    img: Image.Image,
    colors: int,
    dither: float = 0.0,
    iters: int = 12,
    seed: int = 0,
) -> Image.Image:
    """OKLab k-means 팔레트 양자화(MEDIANCUT 대비 지각적으로 더 정확한 팔레트).

    dither>0 이면 Bayer 정렬 디더(선형광에서 오프셋)로 밴딩을 완화 — 스프라이트
    스케일에서 FS 오차확산 같은 컨페티가 아니라 규칙적 패턴으로 들어간다.
    """
    arr = to_float_rgba(img)
    a = arr[..., 3]
    lin = srgb_to_linear(arr[..., :3])
    mask = a > 0.5
    if not mask.any():
        return img.convert("RGBA")

    lab_pts = linear_to_oklab(lin[mask])
    centers = _kmeans(lab_pts, colors, iters, seed)

    work = lin.copy()
    if dither > 0:
        off = _bayer_offset(lin.shape[:2]) * dither
        work = np.clip(work + off[..., None], 0.0, 1.0)
    lab_all = linear_to_oklab(work).reshape(-1, 3)
    idx = _nearest_oklab(lab_all, centers).reshape(lin.shape[:2])

    pal_srgb = np.clip(linear_to_srgb(oklab_to_linear(centers)), 0, 1)
    pal_u8 = (pal_srgb * 255).round().astype(np.uint8)
    out_rgb = pal_u8[idx]
    out = np.dstack([out_rgb, (a * 255).round().astype(np.uint8)])
    return Image.fromarray(out, "RGBA")


def _ortho_neighbor_count(mask: np.ndarray) -> np.ndarray:
    c = np.zeros(mask.shape, dtype=np.int8)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        c += np.roll(np.roll(mask, dy, 0), dx, 1).astype(np.int8)
    return c


def clean_silhouette(img: Image.Image, despeckle: bool = True, fill_holes: bool = True) -> Image.Image:
    """실루엣 정리 — 축소 리샘플이 남기는 튀는 픽셀/재기/1px 구멍을 없앤다.

    '축소한 일러' 티를 지우고 '의도된 도트'로 읽히게 하는 핵심 후처리.
    - despeckle: 직교 이웃이 1개 이하인 고립/가시 픽셀 제거.
    - fill_holes: 직교 이웃이 3개 이상인 투명 구멍을 이웃 평균색으로 메움.
    """
    arr = np.array(img.convert("RGBA"))
    if despeckle:
        a = arr[..., 3] > 0
        remove = a & (_ortho_neighbor_count(a) <= 1)
        arr[remove, 3] = 0
    if fill_holes:
        a = arr[..., 3] > 0
        cnt = _ortho_neighbor_count(a)
        fill = (~a) & (cnt >= 3)
        ys, xs = np.where(fill)
        h, w = a.shape
        for y, x in zip(ys.tolist(), xs.tolist()):
            acc = []
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and arr[ny, nx, 3] > 0:
                    acc.append(arr[ny, nx, :3])
            if acc:
                arr[y, x, :3] = np.mean(acc, axis=0).astype(np.uint8)
                arr[y, x, 3] = 255
    return Image.fromarray(arr, "RGBA")


def to_float_rgba(img: Image.Image) -> np.ndarray:
    """PIL 이미지를 float32 RGBA 배열(H,W,4) 0..1 로."""
    return np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0


def to_image(arr: np.ndarray) -> Image.Image:
    """float RGBA(0..1) 배열을 PIL RGBA 이미지로."""
    return Image.fromarray((np.clip(arr, 0, 1) * 255).round().astype(np.uint8), "RGBA")


def resize_linear_premult(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """선형광 + 프리멀티플라이 알파로 고품질 리샘플(LANCZOS).

    이게 naive `img.resize()` 대비 가장 큰 품질 차이를 만든다.
    """
    arr = to_float_rgba(img)
    rgb = arr[..., :3]
    a = arr[..., 3]

    lin = srgb_to_linear(rgb)
    premult = lin * a[..., None]  # 투명 영역이 색을 오염시키지 않도록

    # 각 채널을 32bit float('F') 이미지로 LANCZOS 리샘플
    def rs(plane: np.ndarray) -> np.ndarray:
        return np.asarray(Image.fromarray(plane, "F").resize(size, Image.LANCZOS), dtype=np.float32)

    pm = np.stack([rs(premult[..., i]) for i in range(3)], axis=-1)
    a2 = rs(a)

    with np.errstate(divide="ignore", invalid="ignore"):
        lin2 = np.where(a2[..., None] > 1e-6, pm / a2[..., None], 0.0)

    srgb = linear_to_srgb(lin2)
    out = np.dstack([srgb, a2])
    return to_image(out)


def hard_alpha(img: Image.Image, threshold: int = 128) -> Image.Image:
    """반투명 가장자리를 제거(하드 컷) — 도트 스프라이트의 또렷한 윤곽."""
    arr = np.array(img.convert("RGBA"))
    a = arr[..., 3]
    arr[..., 3] = np.where(a >= threshold, 255, 0).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def remove_orphan_pixels(img: Image.Image, min_neighbors: int = 1) -> Image.Image:
    """이웃 없는 고립 픽셀 제거(다운스케일에서 생기는 점 노이즈 정리)."""
    arr = np.asarray(img.convert("RGBA")).copy()
    mask = arr[..., 3] > 0
    neigh = np.zeros(mask.shape, dtype=np.int8)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        neigh += np.roll(np.roll(mask, dy, 0), dx, 1).astype(np.int8)
    orphan = mask & (neigh < min_neighbors)
    arr[orphan, 3] = 0
    return Image.fromarray(arr, "RGBA")


def _dilate(mask: np.ndarray, diagonal: bool = True) -> np.ndarray:
    """1px 팽창(8-이웃 기본)."""
    out = mask.copy()
    offsets = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    if diagonal:
        offsets += [(-1, -1), (-1, 1), (1, -1), (1, 1)]
    for dy, dx in offsets:
        out |= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


def add_outline(
    img: Image.Image,
    color: tuple[int, int, int] | None = None,
    width: int = 1,
    diagonal: bool = True,
    style: str = "selout",
    darken: float = 0.45,
) -> Image.Image:
    """피사체 바깥쪽에 아웃라인을 두른다.

    - style="solid": 단색 아웃라인. color=None 이면 이미지에서 가장 어두운 색 자동 선택.
    - style="selout": 선택적 아웃라인 — 각 테두리 픽셀을 '맞닿은 실루엣 색을 어둡게'
      칠한다(OKLab 에서 명도만 낮춰 색상 유지). 프로 스프라이트의 특징으로, 균일
      검정보다 훨씬 자연스럽고 캐릭터의 색감을 살린다.

    캔버스가 부족하면 width 만큼 패딩을 추가한다.
    """
    pad = width
    base = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    base.alpha_composite(img.convert("RGBA"), (pad, pad))
    arr = np.array(base)
    a = arr[..., 3]
    mask = a > 0

    grown = mask.copy()
    for _ in range(width):
        grown = _dilate(grown, diagonal=diagonal)
    border = grown & ~mask

    if style == "selout":
        h, w = mask.shape
        rgb = arr[..., :3].astype(np.float32)
        offsets = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
        ys, xs = np.where(border)
        for y, x in zip(ys.tolist(), xs.tolist()):
            acc = []
            for dy, dx in offsets:
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx]:
                    acc.append(rgb[ny, nx])
            if not acc:
                continue
            avg = np.mean(acc, axis=0) / 255.0
            lab = srgb_to_oklab(avg[None, :])[0]
            lab[0] *= darken  # 명도만 낮춰 색상/채도 유지
            out = np.clip(linear_to_srgb(oklab_to_linear(lab[None, :])[0]), 0, 1)
            arr[y, x, :3] = (out * 255).round().astype(np.uint8)
            arr[y, x, 3] = 255
    else:
        if color is None:
            opaque = arr[..., :3].astype(np.float32)[mask]
            if len(opaque):
                lum = opaque @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
                color = tuple(int(v) for v in opaque[int(np.argmin(lum))])
            else:
                color = (0, 0, 0)
        arr[border, 0], arr[border, 1], arr[border, 2] = color
        arr[border, 3] = 255

    return Image.fromarray(arr, "RGBA")


def quantize_rgb(
    img: Image.Image,
    colors: int,
    dither: bool = False,
    method: int = Image.MEDIANCUT,
) -> Image.Image:
    """알파를 보존한 채 RGB 만 팔레트 양자화(MEDIANCUT 기본 — FASTOCTREE 보다 고품질)."""
    rgba = img.convert("RGBA")
    a = rgba.getchannel("A")
    rgb = rgba.convert("RGB")
    q = rgb.quantize(
        colors=colors,
        method=method,
        dither=Image.FLOYDSTEINBERG if dither else Image.NONE,
    ).convert("RGBA")
    q.putalpha(a)
    return q


def extract_palette(img: Image.Image, colors: int) -> list[tuple[int, int, int]]:
    """이미지의 대표 팔레트(불투명 영역 기준)를 추출."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba)
    mask = arr[..., 3] > 0
    if not mask.any():
        return []
    flat = Image.fromarray(arr[mask][np.newaxis, :, :3].astype(np.uint8), "RGB")
    pal = flat.quantize(colors=colors, method=Image.MEDIANCUT)
    raw = pal.getpalette()[: colors * 3]
    used = sorted(int(i) for i in np.unique(np.asarray(pal)))
    return [(raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2]) for i in used]


def _nearest_oklab(pixels_lab: np.ndarray, pal_lab: np.ndarray) -> np.ndarray:
    """OKLab 픽셀들(N,3)에 대해 팔레트(K,3) 최근접 인덱스(N,)."""
    d = ((pixels_lab[:, None, :] - pal_lab[None, :, :]) ** 2).sum(axis=2)
    return d.argmin(axis=1)


def extract_palette_kmeans(img: Image.Image, colors: int, seed: int = 0) -> list[tuple[int, int, int]]:
    """OKLab k-means 로 대표 팔레트를 추출(불투명 영역 기준). MEDIANCUT 보다 정확."""
    arr = to_float_rgba(img)
    mask = arr[..., 3] > 0.5
    if not mask.any():
        return []
    lin = srgb_to_linear(arr[..., :3])[mask]
    centers = _kmeans(linear_to_oklab(lin), colors, iters=12, seed=seed)
    pal_srgb = np.clip(linear_to_srgb(oklab_to_linear(centers)), 0, 1)
    pal_u8 = (pal_srgb * 255).round().astype(np.uint8)
    return [tuple(int(v) for v in c) for c in pal_u8]


def snap_to_palette(
    img: Image.Image,
    palette: list[tuple[int, int, int]],
    dither: bool = False,
) -> Image.Image:
    """각 픽셀을 고정 팔레트의 최근접 색으로 매핑(OKLab 지각 거리 기준).

    프로젝트 공통 팔레트로 여러 에셋을 통일할 때 사용(아트 코히어런스).
    선형 RGB 거리 대신 OKLab 을 써서 색상 드리프트(빨강→보라)를 막는다.
    dither=True 면 Floyd-Steinberg 오차확산으로 그라데이션의 띠/노이즈를 완화.
    """
    if not palette:
        return img.convert("RGBA")
    arr = to_float_rgba(img)
    a = arr[..., 3]
    pal_srgb = np.array(palette, dtype=np.float32) / 255.0
    pal_lin = srgb_to_linear(pal_srgb)
    pal_lab = linear_to_oklab(pal_lin)
    pal_u8 = np.array(palette, dtype=np.uint8)

    if not dither:
        lab = linear_to_oklab(srgb_to_linear(arr[..., :3])).reshape(-1, 3)
        idx = _nearest_oklab(lab, pal_lab).reshape(arr.shape[:2])
        out_rgb = pal_u8[idx]
    else:
        # 선형광에서 오차확산, 색 선택은 OKLab 최근접
        work = srgb_to_linear(arr[..., :3]).astype(np.float32).copy()
        h, w = work.shape[:2]
        out_rgb = np.zeros((h, w, 3), dtype=np.uint8)
        for y in range(h):
            for x in range(w):
                old = work[y, x]
                k = int(_nearest_oklab(linear_to_oklab(old[None, :]), pal_lab)[0])
                out_rgb[y, x] = pal_u8[k]
                err = old - pal_lin[k]
                if x + 1 < w:
                    work[y, x + 1] += err * (7 / 16)
                if y + 1 < h:
                    if x > 0:
                        work[y + 1, x - 1] += err * (3 / 16)
                    work[y + 1, x] += err * (5 / 16)
                    if x + 1 < w:
                        work[y + 1, x + 1] += err * (1 / 16)

    out = np.dstack([out_rgb, (a * 255).round().astype(np.uint8)])
    return Image.fromarray(out, "RGBA")
