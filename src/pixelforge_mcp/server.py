"""PixelForge MCP — 게임 픽셀아트 에셋 파이프라인을 MCP 툴로 노출.

AI 생성 일러스트를 인게임 도트 스프라이트로 바꾸는 반복 작업(배경제거 →
픽셀화/양자화 → 프레임 페어 도트화 → 스프라이트시트 패킹)을 Claude/Cursor 같은
에이전트가 Tool-use 로 직접 호출할 수 있게 한다.

실행:
    uv run pixelforge-mcp        # stdio transport (Claude Desktop / Claude Code)
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from . import pipeline

mcp = FastMCP("pixelforge")


@mcp.tool()
def autocrop(src: str, dst: str, padding: int = 0) -> dict:
    """투명 여백을 잘라 피사체만 남긴다.

    Args:
        src: 입력 이미지 경로 (PNG 권장).
        dst: 출력 경로.
        padding: 잘라낸 뒤 사방에 남길 여백 픽셀.
    """
    return pipeline.autocrop(src, dst, padding=padding)


@mcp.tool()
def remove_background(src: str, dst: str, tolerance: int = 42, blur: float = 1.2) -> dict:
    """네 모서리 flood fill 로 단색/오프화이트 배경을 투명화한다.

    배경제거 전용 모델이 없거나 실패할 때의 신뢰 가능한 폴백.

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로(RGBA PNG).
        tolerance: 배경으로 간주할 색 차이 임계값(0-255).
        blur: 알파 가장자리 가우시안 블러 반경(0 이면 끔).
    """
    return pipeline.remove_background_floodfill(src, dst, tolerance=tolerance, blur=blur)


@mcp.tool()
def pixelize(src: str, dst: str, target_height: int = 64, colors: int = 32, dither: bool = False) -> dict:
    """일러스트를 크리스피 도트 스프라이트로 변환(autocrop+LANCZOS+팔레트 양자화).

    Args:
        src: 입력 이미지 경로.
        dst: 출력 경로.
        target_height: 도트 스프라이트 높이(px). 폭은 비율 유지.
        colors: 팔레트 색 수.
        dither: 디더링 적용 여부(도트룩은 보통 False).
    """
    return pipeline.pixelize(src, dst, target_height=target_height, colors=colors, dither=dither)


@mcp.tool()
def pixelize_pair(
    frame0: str,
    frame1: str,
    dst0: str,
    dst1: str,
    target_height: int = 64,
    colors: int = 32,
) -> dict:
    """2프레임 애니메이션을 공통 스케일·공유 팔레트로 함께 도트화(깜빡임 방지).

    idle/숨쉬기 같은 루프 애니의 두 프레임을 따로 픽셀화하면 깜빡인다.
    이 툴은 두 프레임 bbox 를 합쳐 스케일을 통일하고 frame0 팔레트를 공유한다.

    Args:
        frame0: 첫 프레임 경로.
        frame1: 둘째 프레임 경로(같은 캐릭터, 다른 포즈).
        dst0: 첫 프레임 출력 경로.
        dst1: 둘째 프레임 출력 경로.
        target_height: 도트 높이(px).
        colors: 공유 팔레트 색 수.
    """
    return pipeline.pixelize_pair(
        frame0, frame1, dst0, dst1, target_height=target_height, colors=colors
    )


@mcp.tool()
def build_spritesheet(frames: list[str], dst: str, columns: int = 0, cell_padding: int = 0) -> dict:
    """여러 프레임을 균일 격자 스프라이트시트 한 장으로 패킹(엔진 슬라이싱 호환).

    Args:
        frames: 프레임 이미지 경로 리스트(순서 = 시트 순서).
        dst: 출력 스프라이트시트 경로.
        columns: 열 수(0 이면 한 줄로 가로 배치).
        cell_padding: 각 셀 안쪽 여백 픽셀.
    """
    return pipeline.build_spritesheet(frames, dst, columns=columns, cell_padding=cell_padding)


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


def main() -> None:
    """stdio MCP 서버 엔트리포인트."""
    mcp.run()


if __name__ == "__main__":
    main()
