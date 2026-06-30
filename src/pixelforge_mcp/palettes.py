"""큐레이션된 레트로 팔레트 — 고정 팔레트로 스냅하면 즉시 '진짜 픽셀아트' 톤이 난다.

각 팔레트는 커뮤니티 표준(CC0/퍼블릭). 헥스 문자열 리스트로 정의.
"""

from __future__ import annotations

PALETTES: dict[str, list[str]] = {
    # PICO-8 공식 16색
    "pico8": [
        "000000", "1D2B53", "7E2553", "008751", "AB5236", "5F574F", "C2C3C7", "FFF1E8",
        "FF004D", "FFA300", "FFEC27", "00E436", "29ADFF", "83769C", "FF77A8", "FFCCAA",
    ],
    # Sweetie 16 (GrafxKid, CC0)
    "sweetie16": [
        "1A1C2C", "5D275D", "B13E53", "EF7D57", "FFCD75", "A7F070", "38B764", "257179",
        "29366F", "3B5DC9", "41A6F6", "73EFF7", "F4F4F4", "94B0C2", "566C86", "333C57",
    ],
    # DawnBringer 16
    "db16": [
        "140C1C", "442434", "30346D", "4E4A4E", "854C30", "346524", "D04648", "757161",
        "597DCE", "D27D2C", "8595A1", "6DAA2C", "D2AA99", "6DC2CA", "DAD45E", "DEEED6",
    ],
    # Endesga 32 (EDG32)
    "edg32": [
        "BE4A2F", "D77643", "EAD4AA", "E4A672", "B86F50", "733E39", "3E2731", "A22633",
        "E43B44", "F77622", "FEAE34", "FEE761", "63C74D", "3E8948", "265C42", "193C3E",
        "124E89", "0099DB", "2CE8F5", "FFFFFF", "C0CBDC", "8B9BB4", "5A6988", "3A4466",
        "262B44", "181425", "FF0044", "68386C", "B55088", "F6757A", "E8B796", "C28569",
    ],
}


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def get_palette(name: str) -> list[tuple[int, int, int]]:
    """이름으로 RGB 튜플 리스트 반환."""
    key = name.lower()
    if key not in PALETTES:
        raise KeyError(f"알 수 없는 팔레트 '{name}'. 사용 가능: {', '.join(PALETTES)}")
    return [hex_to_rgb(h) for h in PALETTES[key]]


def list_palettes() -> dict[str, int]:
    """{이름: 색 수} 맵."""
    return {name: len(cols) for name, cols in PALETTES.items()}
