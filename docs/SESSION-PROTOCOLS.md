# 세션과 프로세스의 통신 규약

Windows 데스크톱 프리뷰 0.2.0-alpha.1 기준, 2026년 12월 3일 확인. 같은 작업실에서 여러 제공자와 앱이 동작할 수 있다. 수신자를 고를 때는 작업실과 참가자 ID를 함께 사용한다. 프로세스를 다시 시작하면 같은 대화가 새 PID에 연결될 수 있다.

## 프롬프트 한 건의 경로

| 구간 | 형식과 인증 | 완료를 판단하는 근거 |
| --- | --- | --- |
| 호스트 → ShareBus MCP | 호스트가 실행한 표준입출력 자식과 UTF-8 JSON-RPC 메시지를 줄 단위로 교환한다. SDK가 초기화 때 MCP 버전과 기능을 협상한다. 실제 대화의 인증 정보는 호스트 문맥 또는 관리형 프로세스 바인딩에서 온다. | 도구 호출의 성공은 해당 버스 연산의 응답이다. |
| MCP 또는 웹 콘솔 → 로컬 브로커 | 루프백 HTTP의 JSON API를 사용한다. 에이전트 요청은 해당 참가자의 자격으로 인증한다. 운영자 콘솔은 인증 교환 후 세션 쿠키를 사용한다. 웹의 상태 변경 요청은 전용 헤더도 보낸다. | 브로커가 작업실의 SQLite 트랜잭션에서 발신자·대상·상태를 검사하고 이벤트와 작업을 생성한다. |
| 브로커 → 수신 프로세스 | 감독 프로세스가 수신 경로에 맞는 어댑터로 작업을 보내거나, 연결된 앱이 자기 작업을 가져온다. | 버스의 접수, 공급자의 입력 수락, 최종 결과 수신은 각각 별도 시점이다. |
| 브로커 → 사람 | 운영자용 HTTP API가 사용자에게 온 질문과 결과를 A2UI v0.9.1의 허용된 컴포넌트로 구성한다. | 사람이 답한 질문에 후속 작업을 묶는다. 에이전트 내부의 중간 위임 결과는 원 발신자가 조회한다. |

MCP의 전송 규격과 ShareBus의 로컬 HTTP API는 각자 독립적으로 버전을 관리한다. [MCP 표준입출력](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [A2UI v0.9.1](https://a2ui.org/specification/v0.9.1-a2ui/) · [브로커 소스](../outputs/sharebus/daemon.py)

## 제공자별 어댑터

| 참가자 | 프로세스와 입력 | 응답·권한·수명주기 |
| --- | --- | --- |
| 관리형 Codex | 작업실 폴더에서 `codex app-server --listen stdio://`를 실행한다. 양방향 JSONL RPC의 `initialize`, `initialized`를 거쳐 `thread/start` 또는 기존 ID의 `thread/resume`를 사용한다. `turn/start`에 대화 ID와 텍스트를 보낸다. | 서버가 보낸 개별 요청 ID로 응답한다. 스레드·턴 ID를 대조해 해당 턴의 이벤트를 읽고 `turn/completed`와 최종 답변을 검사한다. 진행 문구만으로 직접 요청을 완료하지 않는다. 중단 시 소유한 프로세스와 확인된 턴에 `turn/interrupt`를 시도한다. [Codex App Server](https://developers.openai.com/codex/app-server/) |
| 관리형 Claude | 작업실에서 `claude --print`의 입력·출력 형식을 `stream-json`으로 지정한다. 한 줄의 `user` 이벤트가 사용자 입력이다. 신규 세션 또는 저장한 세션 ID로 연결한다. | `session_id`, `assistant`, `result`를 처리한다. 권한 요청은 `control_request`와 해당 요청 ID에 묶인다. 성공 여부, 거절 여부, 결과 본문을 보고 종료를 판정한다. [Claude CLI](https://code.claude.com/docs/en/cli-reference) |
| 관리형 Antigravity | 작업실에서 CLI의 `stream-json` 입출력을 사용한다. `event=user`의 메시지 본문에 입력을 넣는다. 기존 대화는 저장한 conversation ID로 연다. | 진행·결과 프레임의 `conversation_id`로 연결한다. 결과의 `status`, `denied_actions`, `response`를 검사한다. CLI 설정과 출력 필드는 설치된 버전에 따라 지원 범위가 다르다. [Google headless 명세](https://antigravity.google/docs/cli/headless) |
| 기존 Codex 앱 대화 | 호스트 바인딩을 검증하고 공식 CLI의 `queue` 기능을 확인한 후 정확한 스레드에 넣는다. 별도 Stop 훅 경로는 호스트가 제공한 수명주기 창을 사용한다. | 큐가 입력을 저장해도 앱의 실행 시점은 호스트가 결정한다. 대화가 인증된 결과를 돌려줘야 완료된다. [Codex 큐 구현](https://github.com/openai/codex/blob/4ebc485ca321243727539187169425fcf972f2c4/codex-rs/tui/src/session_queue_commands.rs) |
| 기존 Claude 대화 | 전달 전용 프록시가 호스트의 `ListAgents`와 `SendMessage`로 확인한 받는 세션을 지정한다. | 원래 수신 세션이 자기 도구와 문맥으로 처리한다. Claude 문서의 로컬 교차 세션 메시징 최소 버전은 Windows 2.1.234, macOS·Linux 2.1.224다. 실제 가용성은 호스트에서 확인한다. [Claude 교차 세션 메시징](https://code.claude.com/docs/en/cross-session-messaging) |
| 기존 Antigravity 대화 | 앱이 실행한 사이드카가 호스트에서 제공한 `agentapi`의 `send-message` 지원을 확인하고 지정한 네이티브 대화로 보낸다. | 한 번의 전달 시도를 기록한다. 도우미 성공 이후에도 정확한 수신 대화·이벤트·작업에 대응하는 답변을 기다린다. [Google 사이드카](https://antigravity.google/docs/sidecars/) |
| 수신함 폴링 | 일반 외부 참가자는 인증된 MCP 수신함을 읽고 소유한 작업을 ACK한다. | 수신함 등록만으로 직접 기상 가능한 프로세스로 표시하지 않는다. |
| 연결된 네이티브 앱 | 운영자가 등록한 `app_key`의 참가자만 전용 SDK를 사용한다. 앱이 같은 작업실의 HTTP API에 연결해 45초 임대를 얻고, `poll`로 자기 작업 한 건을 가져온다. 오래 걸리는 앱 작업은 `renew`를 호출한다. | 진행 중 임대가 끊기면 전달이 불명확해진 작업은 검토 대상으로 남는다. `complete` 또는 `fail`에 정확한 작업·이벤트와 유효한 임대가 필요하다. `close`는 해당 연결을 해제한다. [연결 앱 SDK](../outputs/sharebus/wrapped_app.py) |
| Microsoft Word 예제 | 연결 앱이 작업을 받아 Windows COM으로 새 Word 인스턴스와 문서를 만든다. 받은 텍스트만 문서 범위에 쓰고 새 DOCX를 저장한다. | 선택한 파일을 버스에 게시하고 원 작업에 결과를 보낸다. 제공자 세션에서 Word UI에 키를 보내는 단계는 없다. 예제에는 데스크톱 Word와 pywin32가 필요하다. [Word 문서 범위](https://learn.microsoft.com/en-us/office/vba/api/word.range.text) · [예제](../outputs/sharebus/examples/word_document.py) |

관리형 어댑터는 한 번에 한 턴을 처리한다. 중단 시 자기가 시작한 전송 프로세스만 닫는다. 기존 앱 대화의 이미 접수된 입력 취소 여부는 해당 호스트의 응답을 기준으로 판단한다. CLI나 훅의 버전을 올린 경우 기능 확인과 실제 세션 왕복을 각각 시험한다. [관리형 어댑터](../outputs/sharebus/adapters.py) · [작업 감독기](../outputs/sharebus/supervisor.py)

## 작업과 재시도 식별자

| 이름 | 용도 |
| --- | --- |
| `agent_id` / 네이티브 세션 ID | 전자는 버스 참가자, 후자는 제공자의 대화 식별자다. 같은 공급자의 여러 세션을 구분한다. |
| PID / 세대 | PID는 한 번 시작한 프로세스를 가리킨다. 재시작이나 연결 변경 이후에는 현재 연결 상태를 별도로 확인한다. |
| `request_id` | 발신자가 논리적 직접 요청에 한 번 정한다. 같은 발신자·대상·본문으로 재시도하면 같은 작업 영수증을 받는다. 다른 내용은 별도 요청 ID를 사용한다. |
| `root_id` / `event_id` / `job_id` | 목표와 예산, 전달된 이벤트, 실행·조회할 작업을 각각 식별한다. 사람이 중간에 답하면 후속 실행의 최종 결과가 처음 받은 영수증에 연결된다. |
| 공급자 턴 ID / 앱 임대 | 한 번의 모델 턴이나 앱 연결을 특정한다. 과거 실행에서 뒤늦게 온 완료를 현재 실행에 적용하지 않는다. |

`sharebus_prompt_receipt`는 직접 요청 하나를 조회한다. `sharebus_prompt_check`는 최대 32개를 한꺼번에 확인하며 최대 5초 동안 변화를 기다린다. 두 조회는 수신자에게 새 작업을 보내지 않는다. `waiting_user`에는 원 질문을 통해 답하고, `needs_human` 또는 `interrupted`에는 현재 영수증과 작업 상태를 먼저 확인한다. [MCP 도구](../outputs/sharebus/mcp_server.py) · [작업 저장소](../outputs/sharebus/store.py)

## 작업 폴더·설정·도구를 해석하는 법

운영자는 **세션 상세** 또는 인증된 `GET /api/sessions/<agent-id>`에서 특정 참가자의 정보를 확인한다. 관리형 프로세스의 실행 파일·PID·시작 폴더는 브로커가 시작한 인스턴스에 한해 관측할 수 있다. 새로 시작한 기록과 마지막 기록, 현재 소유한 프로세스 핸들의 상태를 나누어 해석한다. 등록되었지만 한 번도 실행되지 않은 참가자, 외부 앱의 연결과 종료된 프로세스는 각각 다른 상태다.

- **실행 경로.** 관리형 CLI는 브로커가 넘긴 작업실을 자식의 시작 폴더로 사용한다. 제공자가 실행 중 작업 폴더를 바꾸거나 하위 프로세스를 시작한 경우, 최초 시작 폴더는 새 위치의 증거가 될 수 없다. 기존 앱 대화는 바인딩된 작업실과 호스트 세션을 함께 확인한다.
- **설정과 지침.** 작업실 루트의 `SHAREBUS.md`와 `.sharebus/team.json`에는 공유 규칙과 역할·모델·effort 선호가 있다. 호스트 MCP·훅 설정, 명령에 넘긴 MCP 설정 파일, 작업실 자격 정보는 각각 별도 범위다. 파일 존재와 설정 전달, 모델이 실제로 읽은 파일, 실제 적용된 모델은 서로 다른 관측이다.
- **확인 가능한 파일 사용.** ShareBus는 선택해 게시한 자료와 그 사본을 식별할 수 있다. 제공자가 자체 도구로 연 파일 전체, 모든 하위 프로세스의 파일 접근, 창 안에서의 수동 편집은 도구 목록이나 작업 폴더에서 추정하지 않는다. 해당 관측 자료가 없으면 미확인으로 해석한다.
- **사용한 도구와 허용한 도구.** 관리형 프로세스의 MCP 도구 허용 목록은 호출 가능 범위를 보여준다. 실제로 호출된 도구는 해당 도구의 관측된 이벤트·영수증으로 확인한다. 호스트 승인, 구독 로그인, 샌드박스와 앱 권한은 공급자가 계속 관리한다.
- **사람에게 공개하는 범위.** 웹 콘솔의 답변과 질문, 작업 현황, 세션 상세는 서로 다른 보기를 제공한다. 운영자용 상세를 공유할 때는 작업 폴더명과 파일명도 로컬 사용자 정보가 될 수 있음을 고려한다. 전체 환경 변수 값이나 인증 비밀을 진단 정보에 넣을 필요가 없다.

공개 단독 패키지에는 이 저장소에서 배포하는 브로커와 어댑터가 들어 있다. 별도 Avalokita 런타임의 소유 세션과 호스팅 전용 기능은 그 런타임의 운영 문서를 따른다. [제품 명세](../outputs/sharebus/SPEC.md)
