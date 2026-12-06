데모 GIF 자리: `docs/demo.gif` (아직 촬영하지 않음).

# StackChan 에이전트 알림기

Grok Build가 작업 중인지, 끝났는지, 확인이 필요한지 책상 위 로봇의 얼굴·에이전트
이름 칩·말풍선·고개 동작으로 알려 줍니다. Claude Code와 Codex도 연결할 수 있습니다.
같은 LAN에서 동작하며 기본 알림에는 클라우드가 필요 없습니다.

- 준비: M5Stack CoreS3 / StackChan K151, 2.4 GHz Wi-Fi, Python 3.9 이상.
  서보가 없어도 `cores3-screen` 빌드로 화면 알림을 사용할 수 있습니다.
- 빌드: 가상환경에 `platformio==6.1.18`을 설치하고 `pio test -e native`,
  `pio run -e cores3`를 실행합니다. 굽기는 직접 선택하는 별도 단계입니다.
- 설정: 기기 화면의 Wi-Fi QR을 폰 카메라로 찍거나 16자리 숫자 암호로 AP에 접속해 Wi-Fi를 입력합니다. 기기에서 생성한
  토큰은 화면에 한 번만 표시됩니다. 저장 후 화면을 터치해 숨깁니다.
- 짝짓기: `/ABSOLUTE/PATH/host/stackchan-notify pair`에서 앞부분을 실제 절대 경로로 바꿉니다.
  설정은 `~/.config/stackchan-agent-notifier/config.toml`에 소유자 전용 600으로 저장합니다.
  토큰을 잃어버리면 부팅 중 화면을 5초 눌러 초기화합니다.
- 연결: `hooks/grok.json`은 `~/.grok/hooks/`에 수동 복사합니다. Claude 예시는 기존
  설정에 병합하고, Codex는 기존 notify 명령을 보존하는 래퍼를 사용합니다.
  Grok·Claude 예시의 `/ABSOLUTE/PATH/host/stackchan-notify`를 모두 절대 경로로 바꾸고,
  공백이 있는 경로는 따옴표로 감쌉니다. 훅에서는 PATH 검색에 의존하지 않습니다.
  Codex 래퍼는 기존 프로그램에 넘기는 환경 사본에서 `XAI_API_KEY`를 제거합니다.
- API: 포트 80의 `GET /status`, `POST /event`, Bearer 인증, 본문 최대 1 KiB.
  제목 40자·ID 64자이며 최근 ID 32개를 중복 제거합니다. 화면 터치는 말풍선 확인입니다.

일반 알림은 실패해도 종료코드 0과 stderr 한 줄로 끝납니다. `--strict`에서만 실패
코드를 반환합니다. 사설 IP·`.local`만 허용하며 DNS를 포함해 최대 1초를 기다립니다.
HTTP 평문이므로 신뢰하는 LAN에서만 사용하세요.

Grok 훅 형식과 이벤트 이름은 [공식 문서](https://docs.x.ai/build/features/hooks)에서
2026-12-06 확인했습니다. 실제 Grok 실행·권한 대기마다 Notification 발생 여부·응답
필드명은 **미확인**입니다. Codex 기본 notify 연결은 완료 알림만 제공합니다.

`--summarize`를 켜면 **마지막 응답 앞 4,000자까지 xAI로 전송**합니다. 기본은 꺼져
있고 `XAI_API_KEY` 환경변수와 명시한 모델 설정이 필요합니다. 기본 모델명은 미확인으로
남겨 두었습니다. 실패하면 원래 제목을 사용합니다.
요약에 최대 1.2초, 기기 전송(DNS 포함)에 최대 0.6초를 배정하고 전체는 1.9초로
제한해 훅의 2초 제한 안에서 끝냅니다. 요약이 지연돼도 원래 제목으로 전송을 시도합니다.
Wi-Fi 설정은 마지막 완료 마커와 전체 값을 부팅 때 검증하며, 불완전하면 설정 모드로
돌아갑니다. 초기화는 키와 Wi-Fi 정보 삭제를 다시 확인해야 성공을 표시하고,
삭제나 Wi-Fi 활성화 실패 시 토큰을 사용하지 않고 실패 화면에서 중단합니다.

호스트 시험은 `python3 -m unittest discover -s host/tests`, 기기 없는 데모는
`host/fake-device`입니다. 실기 굽기·서보·화면·터치·실제 에이전트 연결은 미확인입니다.
자세한 절차는 [English README](README.md), [API](docs/API.md), [보안](SECURITY.md),
[제3자 라이선스](THIRD_PARTY_NOTICES.md)를 참조하세요. 프로젝트 라이선스는 [MIT](LICENSE)입니다.
