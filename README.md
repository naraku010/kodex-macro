# Kodex Macro

[마영전 코덱스](https://heroes.ko-dex.com)에서 만든 마비노기 영웅전용 키 입력 도우미입니다.

![screenshot](docs/screenshot.png)

## 기능
- 시작 / 정지 단축키 지정 (기본 **Pause**) — 키보드 키 또는 마우스 버튼(휠 클릭, 사이드 버튼 등). `변경` 누르고 원하는 키를 누르면 끝, Esc는 취소
  - Shift, 1, F1, 마우스 왼쪽은 매크로가 직접 누르거나 클릭에 쓰여서 지정 불가
- 설정(단축키·속도·옵션)은 `%APPDATA%\KodexMacro\config.json` 에 저장되어 다음 실행 때 유지
- 동작 중 `Shift → 1 → F1` 을 순서대로 빠르게 반복 입력
- 키 누름 시간 / 키 간격 / 사이클 휴식 시간 조절
- **마영전 창에서만 입력**: 앞에 떠 있는 창이 마영전 클라이언트(`heroes_x64.exe`)일 때만 키를 보내고, 다른 창으로 가면 자동으로 대기
- **백그라운드 모드 (실험)**: 켜면 알트탭으로 마영전이 뒤에 있어도 게임 창에 키 메시지를 직접 보냄. 게임이 이런 입력을 무시할 수 있고, 안티치트에 감지될 위험이 일반 입력보다 큼
- **오버레이**: 동작 중일 때 게임 화면 위쪽에 작게 "● 매크로 동작 중" 표시 (클릭 통과, 창 모드/전체 창 모드에서 표시)
- 코덱스 일러스트 3장을 랜덤으로 표시, 클릭하면 코덱스로 이동
- **인게임 인연 선물**: 캐릭터와 대화하면 초상화 옆에 그 캐릭터가 좋아하는 선물 두 가지를 표시 (클릭 통과, 창 모드/전체 창 모드, 2026-07 기준). 28명 전체 목록을 화면 왼쪽이나 오른쪽에 띄우거나 끌 수도 있음
  - 화면 왼쪽 아래를 캡처해 대화창의 이름을 알아봅니다. 캡처한 화면은 저장하거나 전송하지 않습니다
- **자동 업데이트**: 실행 시 GitHub 최신 릴리스를 확인하고, 새 버전이 있으면 묻고 내려받아 교체·재실행
  (내려받은 파일은 릴리스의 SHA256과 일치할 때만 적용)

## 새 버전 배포 (개발자용)
```powershell
git tag v1.0.1
git push origin v1.0.1
```
태그를 올리면 Actions가 버전을 기록해 빌드하고 릴리스를 만듭니다. 기존 사용자는 다음 실행 때 업데이트 안내를 받습니다.

## 다운로드
[Releases](../../releases/latest) 에서 `KodexMacro.exe` 를 받아 실행하세요.
게임이 관리자 권한으로 실행되기 때문에, 키 입력이 전달되도록 실행 시 관리자 권한을 요청합니다.

## 안전한 파일인지 확인하는 방법
- exe는 이 저장소의 소스로 **GitHub Actions가 직접 빌드**합니다. 릴리스 노트에 빌드 로그 링크가 있습니다.
- 릴리스에 함께 올라간 `SHA256.txt` 와 받은 파일의 해시를 비교하세요.
  ```powershell
  Get-FileHash .\KodexMacro.exe -Algorithm SHA256
  ```
- 릴리스 노트의 VirusTotal 링크로 해시 검사 결과를 볼 수 있습니다.
- PyInstaller로 만든 exe는 코드 서명이 없어 일부 백신이 오탐(false positive)할 수 있습니다.
  의심되면 아래처럼 소스에서 직접 실행하세요.

## 소스에서 실행 / 빌드
```powershell
pip install -r requirements.txt
python kodex_macro.py
```
```powershell
pip install pyinstaller
pyinstaller --onefile --noconsole --uac-admin --name KodexMacro --version-file version_info.txt --add-data "assets;assets" kodex_macro.py
```

## 주의
게임 내 매크로 사용은 게임 운영 정책에 따라 제재 대상이 될 수 있습니다. 사용에 대한 책임은 사용자에게 있습니다.

## License
MIT
