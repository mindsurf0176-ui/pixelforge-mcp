"""게임 픽셀아트 에셋 파이프라인 — 순수 PIL 함수 (MCP 비의존, 단위 테스트 대상).

AI 생성 일러스트를 인게임 도트 스프라이트로 바꾸는 반복 작업을 함수로 코드화한 것.
설계 의도: server.py 의 MCP 툴은 이 함수들의 얇은 래퍼일 뿐이라, 파이프라인 로직을
MCP 런타임 없이 직접 테스트/실행할 수 있다.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter


def _load_rgba(path: str | Path) -> Image.Image:
    """이미지를 RGBA 로 로드."""
    img = Image.open(path)
    return img.convert("RGBA")


def autocrop(src: str | Path, dst: str | Path, padding: int = 0) -> dict:
    """투명 여백을 잘라낸다. 알파 채널의 bounding box 기준.

    AI 생성물은 캔버스 가운데 작게 박혀 나오는 경우가 많아, 픽셀화 전에
    피사체만 남기지 않으면 해상도가 낭비된다.
    """
    img = _load_rgba(src)
    alpha = img.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None:
        # 완전 투명 — 원본 그대로 저장
        img.save(dst)
        return {"cropped": False, "size": img.size, "output": str(dst)}

    left, top, right, bottom = bbox
    if padding:
        left = max(0, left - padding)
        top = max(0, top - padding)
        right = min(img.width, right + padding)
        bottom = min(img.height, bottom + padding)

    out = img.crop((left, top, right, bottom))
    out.save(dst)
    return {"cropped": True, "size": out.size, "output": str(dst)}


def remove_background_floodfill(
    src: str | Path,
    dst: str | Path,
    tolerance: int = 42,
    blur: float = 1.2,
) -> dict:
    """네 모서리에서 시작하는 flood fill 로 배경을 투명화한다.

    배경제거 전용 모델/MCP 가 실패하거나 없을 때의 신뢰 가능한 PIL 폴백.
    오프화이트/단색 배경의 AI 일러스트에 특히 잘 맞는다. 모서리 색과
    tolerance 안에 드는 연결 영역을 알파 0 으로 만든다.
    """
    from collections import deque

    img = _load_rgba(src)
    w, h = img.size
    px = img.load()

    def close(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
        return all(abs(a[i] - b[i]) <= tolerance for i in range(3))

    seeds = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    transparent = [[False] * w for _ in range(h)]
    q: deque[tuple[int, int]] = deque()

    for sx, sy in seeds:
        bg = px[sx, sy][:3]
        if not transparent[sy][sx]:
            transparent[sy][sx] = True
            q.append((sx, sy, bg))  # type: ignore[arg-type]

        while q:
            x, y, ref = q.popleft()  # type: ignore[misc]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and not transparent[ny][nx]:
                    if close(px[nx, ny][:3], ref):
                        transparent[ny][nx] = True
                        q.append((nx, ny, ref))  # type: ignore[arg-type]

    alpha = img.getchannel("A")
    alpha_px = alpha.load()
    cleared = 0
    for y in range(h):
        for x in range(w):
            if transparent[y][x]:
                alpha_px[x, y] = 0
                cleared += 1

    if blur:
        alpha = alpha.filter(ImageFilter.GaussianBlur(blur))
    img.putalpha(alpha)
    img.save(dst)
    return {
        "output": str(dst),
        "cleared_pixels": cleared,
        "total_pixels": w * h,
    }


def pixelize(
    src: str | Path,
    dst: str | Path,
    target_height: int = 64,
    colors: int = 32,
    dither: bool = False,
) -> dict:
    """일러스트를 크리스피 도트 스프라이트로 변환.

    핵심 레시피(실전 검증): autocrop → LANCZOS 다운샘플 → FASTOCTREE 팔레트
    양자화 → 하드 알파 보존. 업스케일은 호출측이 nearest 로 하면 된다.
    """
    img = _load_rgba(src)

    # autocrop (인메모리)
    bbox = img.getchannel("A").getbbox()
    if bbox:
        img = img.crop(bbox)

    w, h = img.size
    if h == 0:
        raise ValueError("빈 이미지")
    scale = target_height / h
    target_w = max(1, round(w * scale))
    small = img.resize((target_w, target_height), Image.LANCZOS)

    # 알파 분리 후 RGB 만 양자화 (하드 알파 유지)
    alpha = small.getchannel("A")
    rgb = small.convert("RGB")
    quant = rgb.quantize(
        colors=colors,
        method=Image.FASTOCTREE,
        dither=Image.FLOYDSTEINBERG if dither else Image.NONE,
    ).convert("RGB")

    out = quant.convert("RGBA")
    # 알파 하드 컷 (반투명 가장자리 제거 → 도트 느낌)
    hard = alpha.point(lambda a: 255 if a >= 128 else 0)
    out.putalpha(hard)
    out.save(dst)
    return {
        "output": str(dst),
        "size": out.size,
        "colors": colors,
        "target_height": target_height,
    }


def pixelize_pair(
    frame0: str | Path,
    frame1: str | Path,
    dst0: str | Path,
    dst1: str | Path,
    target_height: int = 64,
    colors: int = 32,
) -> dict:
    """2프레임 애니메이션을 깜빡임 없이 함께 도트화.

    실전 교훈: 두 프레임을 따로 픽셀화하면 스케일·팔레트가 어긋나 깜빡인다.
    해결책 — 두 프레임의 bbox 를 합쳐 공통 스케일을 잡고, frame0 의 팔레트를
    frame1 에 공유해 양자화한다. idle/숨쉬기 같은 루프 애니에 필수.
    """
    img0 = _load_rgba(frame0)
    img1 = _load_rgba(frame1)

    b0 = img0.getchannel("A").getbbox()
    b1 = img1.getchannel("A").getbbox()
    if b0 and b1:
        left = min(b0[0], b1[0])
        top = min(b0[1], b1[1])
        right = max(b0[2], b1[2])
        bottom = max(b0[3], b1[3])
        box = (left, top, right, bottom)
        img0 = img0.crop(box)
        img1 = img1.crop(box)

    w, h = img0.size
    scale = target_height / h
    target_w = max(1, round(w * scale))

    def down(im: Image.Image) -> tuple[Image.Image, Image.Image]:
        s = im.resize((target_w, target_height), Image.LANCZOS)
        return s.convert("RGB"), s.getchannel("A")

    rgb0, a0 = down(img0)
    rgb1, a1 = down(img1)

    # frame0 으로 팔레트 생성 → frame1 에 동일 팔레트 적용 (공유 양자화)
    pal = rgb0.quantize(colors=colors, method=Image.FASTOCTREE, dither=Image.NONE)
    q0 = pal.convert("RGB")
    q1 = rgb1.quantize(palette=pal, dither=Image.NONE).convert("RGB")

    def finish(rgb: Image.Image, alpha: Image.Image, path: str | Path) -> None:
        out = rgb.convert("RGBA")
        out.putalpha(alpha.point(lambda a: 255 if a >= 128 else 0))
        out.save(path)

    finish(q0, a0, dst0)
    finish(q1, a1, dst1)
    return {
        "outputs": [str(dst0), str(dst1)],
        "size": (target_w, target_height),
        "shared_palette": True,
    }


def build_spritesheet(
    frames: list[str],
    dst: str | Path,
    columns: int = 0,
    cell_padding: int = 0,
) -> dict:
    """여러 프레임을 격자 스프라이트시트 한 장으로 묶는다.

    셀 크기는 가장 큰 프레임 기준으로 통일하고, 각 프레임을 셀 안에서
    중앙 정렬한다(엔진의 균일 셀 슬라이싱과 호환).
    """
    if not frames:
        raise ValueError("프레임이 비어 있음")

    imgs = [_load_rgba(f) for f in frames]
    cell_w = max(i.width for i in imgs) + cell_padding * 2
    cell_h = max(i.height for i in imgs) + cell_padding * 2

    n = len(imgs)
    cols = columns if columns > 0 else n
    rows = (n + cols - 1) // cols

    sheet = Image.new("RGBA", (cell_w * cols, cell_h * rows), (0, 0, 0, 0))
    for idx, im in enumerate(imgs):
        r, c = divmod(idx, cols)
        ox = c * cell_w + (cell_w - im.width) // 2
        oy = r * cell_h + (cell_h - im.height) // 2
        sheet.alpha_composite(im, (ox, oy))

    sheet.save(dst)
    return {
        "output": str(dst),
        "frames": n,
        "grid": {"cols": cols, "rows": rows},
        "cell": {"w": cell_w, "h": cell_h},
        "sheet_size": sheet.size,
    }


def quantize_palette(
    src: str | Path,
    dst: str | Path,
    colors: int = 16,
    dither: bool = False,
) -> dict:
    """해상도는 유지한 채 색 수만 줄인다(팔레트 통일/용량 절감용)."""
    img = _load_rgba(src)
    alpha = img.getchannel("A")
    rgb = img.convert("RGB")
    quant = rgb.quantize(
        colors=colors,
        method=Image.FASTOCTREE,
        dither=Image.FLOYDSTEINBERG if dither else Image.NONE,
    ).convert("RGBA")
    quant.putalpha(alpha)
    quant.save(dst)
    return {"output": str(dst), "colors": colors, "size": img.size}
