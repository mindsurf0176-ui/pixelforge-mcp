# PixelForge MCP

AI 생성 일러스트를 **인게임 도트 스프라이트로 자동 변환**하는 파이프라인을 [MCP](https://modelcontextprotocol.io)(Model Context Protocol) 서버로 노출한 도구입니다. Claude·Cursor 같은 AI 에이전트가 Tool-use 로 직접 호출해, 배경제거 → 픽셀화/양자화 → 프레임 페어 도트화 → 스프라이트시트 패킹을 자동화합니다.

여러 게임/앱 프로젝트에서 손으로 반복하던 "AI 일러 → 도트 스프라이트" 작업을 재사용 가능한 MCP 툴로 코드화한 것입니다. 아트 파이프라인 자동화 = TA(테크니컬 아트) 업무의 핵심 반복작업입니다.

![before / after](examples/sample/before_after.png)

*왼쪽: 입력 일러스트 · 오른쪽: 배경제거 + 48px/12색 도트화 결과 (nearest 업스케일). `uv run python examples/demo.py` 로 재생성.*

## 왜 MCP 인가

같은 PIL 스크립트를 매번 복붙하는 대신 MCP 서버로 만들면, AI 에이전트가 **대화 중에 직접** "이 일러스트 64px 도트로 만들고 8프레임 시트로 묶어줘" 같은 요청을 툴 호출로 수행합니다. 에이전트 워크플로우 안에서 아트 파이프라인이 한 단계로 흡수됩니다.

## 제공 툴

| 툴 | 하는 일 |
|---|---|
| `autocrop` | 투명 여백을 잘라 피사체만 남김 |
| `remove_background` | 네 모서리 flood fill 로 단색/오프화이트 배경 투명화 (배경제거 모델 폴백) |
| `pixelize` | 일러스트 → 크리스피 도트 스프라이트 (autocrop + LANCZOS + 팔레트 양자화 + 하드 알파) |
| `pixelize_pair` | 2프레임 애니를 **공통 스케일·공유 팔레트**로 함께 도트화 (깜빡임 방지) |
| `build_spritesheet` | 여러 프레임을 균일 격자 스프라이트시트로 패킹 |
| `quantize_palette` | 해상도 유지한 채 색 수만 축소 (팔레트 통일/용량 절감) |

## 설치 & 실행

```bash
# 의존성 설치 + 테스트
uv sync
uv run pytest -q

# MCP 서버 실행 (stdio)
uv run pixelforge-mcp
```

### Claude Desktop / Claude Code 에 등록

`examples/claude_desktop_config.json` 참고:

```json
{
  "mcpServers": {
    "pixelforge": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/pixelforge-mcp", "run", "pixelforge-mcp"]
    }
  }
}
```

등록 후 에이전트에게 이렇게 시킬 수 있습니다:

> `~/art/slime_raw.png` 배경 제거하고 48px 도트 스프라이트로 만들어줘. idle 프레임 `slime_raw_b.png` 도 같이 페어로 도트화하고 스프라이트시트로 묶어줘.

에이전트가 `remove_background` → `pixelize_pair` → `build_spritesheet` 를 순서대로 호출합니다.

## 설계

- `src/pixelforge_mcp/pipeline.py` — **순수 PIL 함수** (MCP 비의존). 파이프라인 로직은 여기에만 있고 단위 테스트 대상입니다.
- `src/pixelforge_mcp/server.py` — FastMCP 로 위 함수들을 툴로 노출하는 얇은 래퍼.

이 분리 덕분에 파이프라인을 MCP 런타임 없이 직접 실행·테스트할 수 있고, 다른 곳(CLI·CI)에서도 재사용됩니다.

## 실전 노하우 (코드에 반영됨)

- **하드 알파**: 양자화 전 알파를 분리하고, 다운샘플 후 128 임계로 하드 컷 → 반투명 가장자리 없는 도트룩.
- **공유 팔레트 페어링**: 루프 애니 두 프레임을 따로 픽셀화하면 색이 어긋나 깜빡임 → frame0 팔레트를 frame1 에 강제 공유.
- **flood-fill 배경제거**: 배경제거 전용 모델이 없거나 실패할 때, 모서리 시드 flood fill 이 단색 AI 일러스트에 신뢰성 높은 폴백.

## 라이선스

MIT
