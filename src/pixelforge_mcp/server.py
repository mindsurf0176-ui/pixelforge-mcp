"""PixelForge MCP — 게임 픽셀아트 에셋 파이프라인을 MCP 툴로 노출.

AI 생성 일러스트를 인게임 도트 스프라이트로 바꾸는 반복 작업(배경제거 →
감마보정 픽셀화/양자화 → 아웃라인 → 팔레트 통일 → 스프라이트시트 패킹)을
Claude/Cursor 같은 에이전트가 Tool-use 로 직접 호출할 수 있게 한다.

실행:
    uv run pixelforge-mcp        # stdio transport
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from . import palettes, pipeline

mcp = FastMCP("pixelforge")


@mcp.tool()
def autocrop(src: str, dst: str, padding: int = 0) -> dict:
    """투명 여백을 잘라 피사체만 남긴다.

    Args:
        src: 입력 이미지 경로(PNG 권장).
        dst: 출력 경로.
        padding: 잘라낸 뒤 사방에 남길 여백 픽셀.
    """
    return pipeline.autocrop(src, dst, padding=padding)


@mcp.tool()
def remove_background(src: str, dst: str, tolerance: int = 42, feather: float = 0.6) -> dict:
    """네 모서리 flood fill 로 단색/오프화이트 배경을 투명화(배경제거 모델 폴백).

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로(RGBA PNG).
        tolerance: 배경으로 간주할 색 차이 임계값(0-255).
        feather: 경계 한 줄의 알파 감쇠(0=칼같이, 1=완전투명).
    """
    return pipeline.remove_background_floodfill(src, dst, tolerance=tolerance, feather=feather)


@mcp.tool()
def pixelize(
    src: str,
    dst: str,
    target_height: int = 64,
    colors: int = 24,
    dither: bool = False,
    outline: bool = False,
    outline_width: int = 1,
    clean: bool = True,
    snap_palette: str | None = None,
    upscale: int = 1,
) -> dict:
    """일러스트를 고품질 도트 스프라이트로 변환.

    감마보정 선형광 다운스케일 + 프리멀티플라이 알파 + 팔레트 양자화(또는 고정
    팔레트 스냅) + 하드 알파 + 고립픽셀 정리. 옵션으로 볼드 아웃라인과 nearest 업스케일.

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로.
        target_height: 도트 스프라이트 높이(px). 폭은 비율 유지.
        colors: 팔레트 색 수(snap_palette 미지정 시).
        dither: 디더링 여부(도트룩은 보통 False).
        outline: 볼드 아웃라인 추가 여부.
        outline_width: 아웃라인 두께(px).
        clean: 고립 픽셀 정리 여부.
        snap_palette: 큐레이션 팔레트로 스냅(pico8/sweetie16/db16/edg32). 지정 시 colors 무시.
        upscale: 저장 전 nearest 정수배 업스케일(표시용, 1=원본 도트 해상도).
    """
    return pipeline.pixelize(
        src, dst,
        target_height=target_height, colors=colors, dither=dither,
        outline=outline, outline_width=outline_width, clean=clean,
        snap_palette=snap_palette, upscale=upscale,
    )


@mcp.tool()
def pixelize_pair(
    frame0: str, frame1: str, dst0: str, dst1: str,
    target_height: int = 64, colors: int = 24, outline: bool = False,
) -> dict:
    """2프레임 애니를 공통 스케일·공유 팔레트로 함께 도트화(깜빡임 방지).

    Args:
        frame0: 첫 프레임 경로.
        frame1: 둘째 프레임 경로(같은 캐릭터, 다른 포즈).
        dst0: 첫 프레임 출력 경로.
        dst1: 둘째 프레임 출력 경로.
        target_height: 도트 높이(px).
        colors: 공유 팔레트 색 수.
        outline: 볼드 아웃라인 추가 여부.
    """
    return pipeline.pixelize_pair(
        frame0, frame1, dst0, dst1, target_height=target_height, colors=colors, outline=outline
    )


@mcp.tool()
def build_spritesheet(
    frames: list[str], dst: str, columns: int = 0, cell_padding: int = 0, write_metadata: bool = True
) -> dict:
    """여러 프레임을 균일 격자 스프라이트시트로 패킹 + JSON 메타데이터(엔진 임포트용).

    Args:
        frames: 프레임 이미지 경로 리스트(순서 = 시트 순서).
        dst: 출력 스프라이트시트 경로.
        columns: 열 수(0이면 한 줄로 가로 배치).
        cell_padding: 각 셀 안쪽 여백 픽셀.
        write_metadata: 프레임 좌표 JSON 동시 저장 여부.
    """
    return pipeline.build_spritesheet(
        frames, dst, columns=columns, cell_padding=cell_padding, write_metadata=write_metadata
    )


@mcp.tool()
def quantize_palette(src: str, dst: str, colors: int = 16, dither: bool = False) -> dict:
    """해상도 유지한 채 색 수만 줄인다(팔레트 통일/용량 절감).

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로.
        colors: 목표 색 수.
        dither: 디더링 여부.
    """
    return pipeline.quantize_palette(src, dst, colors=colors, dither=dither)


@mcp.tool()
def extract_palette(src: str, colors: int = 16, swatch: str | None = None) -> dict:
    """이미지에서 대표 팔레트(헥스 리스트)를 추출 + 옵션 스와치 PNG 저장.

    추출한 팔레트를 snap_to_palette 의 기준으로 삼아 여러 에셋을 통일할 수 있다.

    Args:
        src: 입력 이미지 경로.
        colors: 추출할 색 수.
        swatch: 지정 시 팔레트 스와치 PNG 저장 경로.
    """
    return pipeline.extract_palette(src, colors=colors, swatch=swatch)


@mcp.tool()
def snap_to_palette(src: str, dst: str, palette: str, dither: bool = False) -> dict:
    """이미지를 큐레이션 팔레트로 스냅(OKLab 지각 거리, 아트 코히어런스).

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로.
        palette: 팔레트 이름(pico8/sweetie16/db16/edg32). list_palettes 로 확인.
        dither: Floyd-Steinberg 디더링으로 그라데이션 띠/노이즈 완화.
    """
    return pipeline.snap_to_palette(src, dst, palette=palette, dither=dither)


@mcp.tool()
def list_palettes() -> dict:
    """내장 큐레이션 팔레트 목록과 각 색 수를 반환."""
    return palettes.list_palettes()


@mcp.tool()
def batch_pixelize(
    src_dir: str, dst_dir: str, pattern: str = "*.png",
    target_height: int = 64, colors: int = 24, outline: bool = False, snap_palette: str | None = None,
) -> dict:
    """폴더 전체를 동일 설정으로 픽셀화(아트 일관성 일괄 적용).

    Args:
        src_dir: 입력 폴더.
        dst_dir: 출력 폴더(자동 생성).
        pattern: 파일 글롭 패턴.
        target_height: 도트 높이(px).
        colors: 팔레트 색 수.
        outline: 볼드 아웃라인 추가 여부.
        snap_palette: 큐레이션 팔레트로 스냅(지정 시 colors 무시).
    """
    return pipeline.batch_pixelize(
        src_dir, dst_dir, pattern=pattern,
        target_height=target_height, colors=colors, outline=outline, snap_palette=snap_palette,
    )


def main() -> None:
    """stdio MCP 서버 엔트리포인트."""
    mcp.run()


if __name__ == "__main__":
    main()
