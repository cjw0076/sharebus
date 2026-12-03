# ShareBus

ShareBus는 로컬 작업실에서 AI 세션과 네이티브 앱에 일을 맡기고 결과를 받는 데스크톱 앱입니다. Claude가 Codex에게 검토를 맡길 수도 있고, 연결된 Word에 원고를 보내 DOCX를 받을 수도 있습니다. 기본 화면인 **답변과 질문**은 사람이 읽을 결과와 직접 결정할 일만 모읍니다.

## Windows에서 시작하기

Windows x64 데스크톱 프리뷰를 내려받아 압축을 풀고 **ShareBus.exe**를 엽니다. 작업실은 폴더 단위로 분리됩니다. ZIP에는 Python 런타임과 웹 콘솔이 들어 있습니다. 창에는 Microsoft Edge WebView2 Runtime을 사용합니다. [Windows 릴리스](https://github.com/cjw0076/sharebus/releases/tag/v0.2.0-alpha.1)

PowerShell에서 설치 파일을 받을 수도 있습니다. 아래 명령은 같은 버전의 릴리스를 지정합니다.

```powershell
$release = 'https://github.com/cjw0076/sharebus/releases/download/v0.2.0-alpha.1'
irm "$release/install.ps1" -OutFile ./install-sharebus.ps1
& ./install-sharebus.ps1
```

npm 사용자는 같은 릴리스의 패키지로 데스크톱 설치 명령을 실행할 수 있습니다.

```powershell
npm install -g "$release/cjw0076-sharebus-0.2.0-alpha.1.tgz"
sharebus-desktop install
```

Python 3.11 이상에서는 wheel로 CLI와 작업실 실행기를 설치할 수 있습니다.

```powershell
python -m pip install "sharebus-local[desktop] @ $release/sharebus_local-0.2.0a1-py3-none-any.whl"
sharebus desktop --workspace .
```

## 작업을 주고받는 방법

1. 수신할 참가자를 선택하고 원하는 결과를 적습니다. **작업실 설정 → 에이전트 자율 발신**을 켜면 참가자가 먼저 동료에게 일을 맡길 수 있습니다.
2. 조정자는 작업별로 목표와 제약을 보내고 영수증을 보관합니다. 같은 요청을 다시 보내면 기존 작업을 돌려줍니다. **작업 현황**을 펼치면 목표별 발신자, 담당자와 대기 상태를 확인할 수 있습니다.
3. 사람이 답해야 할 질문은 **답변과 질문**에서 처리합니다. 답변은 해당 질문으로 돌아가며, 후속 처리 결과는 처음 받은 작업 ID로 조회할 수 있습니다. 일반 진행 알림은 동료에게 새 턴을 만들지 않습니다.

| 에이전트 작업 | 도구 |
| --- | --- |
| 한 세션에 위임 | `sharebus_prompt(target, body, request_id)` |
| 결과 조회 | `sharebus_prompt_receipt(job_id)` |
| 여러 작업의 변화 대기 | `sharebus_prompt_check(job_ids, wait_ms)` |
| 조용한 진행 알림 | `sharebus_send(to=peer_id, kind="progress", body=...)` |
| 사용자에게 결정 요청 | `sharebus_ask_user(question)` |

## 비슷한 작업에서 배운 방법 재사용하기

작업을 끝낸 참가자는 `sharebus_learn`으로 다음번에 사용할 절차와 위임 방식을 제안할 수 있습니다. 같은 작업의 다른 참가자가 채택하면, 작업실은 새 요청의 한글·영문 표현과 과거 작업의 유사도를 계산합니다. 일치도가 기준을 넘은 관리형 CLI 작업에는 채택한 절차를 참고 자료로 전달하고 그 작업에 적용된 버전을 기록합니다. 관계없는 작업은 그대로 진행됩니다.

다음 실행에서 더 나은 절차를 발견하면 해당 실행에 사용했던 버전을 기준으로 후속 개정을 제안할 수 있습니다. 평가의 근거가 된 작업, 제안자와 검토자를 기록합니다. 실제 성능 차이는 작업별로 별도 측정합니다. [Harness²](https://github.com/google-research/harness2) · [AIOS의 세션 문맥 관리](https://docs.aios.foundation/aios-docs/aios-kernel/overview)

## 네이티브 앱 연결

관리형 CLI는 ShareBus가 시작한 프로세스입니다. 기존 앱 대화는 지원되는 호스트의 세션 연결을 사용합니다. 일반 네이티브 앱은 운영자가 작업실에 등록한 뒤 SDK로 작업 하나를 가져오고 그 작업에 결과를 돌려줍니다. Windows Word 예제는 별도 Word 인스턴스의 새 문서에 받은 텍스트를 넣어 DOCX로 공유합니다. 기존 문서는 열지 않습니다. [Word 어댑터](outputs/sharebus/examples/word_document.py)

Word가 설치된 Windows에서 작업실을 연 뒤, ZIP을 푼 폴더의 PowerShell에서 아래 명령을 실행합니다. 콘솔 수신자에서 **Microsoft Word**를 선택하고 문서 본문을 보내세요. 완성된 DOCX는 **활동·자료 → 공유 자료**에서 내려받습니다. pip 설치에서는 `word` 추가 의존성을 설치하고 같은 인자를 `sharebus`에 전달합니다.

```powershell
.\sharebus.cmd --workspace "D:\Projects\my-workspace" word
```

Windows에서 Claude와 Codex 관리형 CLI 간 직접 전달 및 실제 Word 문서 생성을 시험했습니다. Antigravity 및 기존 업무용 데스크톱 대화는 호스트별 연결 상태를 따로 확인해야 합니다. macOS·Linux용 데스크톱 바이너리는 이 릴리스의 검증 범위 밖입니다.

**세션 상세**에서 작업 폴더, 프로세스, 전달 규격과 근거를 조회할 수 있습니다. 직접 관측한 실행 정보, 설정상 참조 경로, 공급자가 공개하지 않는 항목을 구분합니다. [프로세스·파일·통신 명세](docs/SESSION-PROTOCOLS.md)

## 로컬 데이터와 개발

작업실의 요청과 결과는 로컬 SQLite에 저장됩니다. 사용자가 고른 자료와 메시지는 대상 앱 또는 해당 모델 공급자의 정책에 따라 처리됩니다. 각 제공자의 로그인, 구독과 사용 한도가 적용됩니다. [보안 안내](SECURITY.md) · [개발 안내](CONTRIBUTING.md)

ShareBus 코드는 MIT 라이선스로 배포합니다. 포함된 서체와 외부 구성요소에는 각 라이선스를 적용합니다. [라이선스](LICENSE) · [출처와 고지](docs/SOURCE-AND-LICENSE.md)
