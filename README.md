# moim-vote — 외부 공개 참석·미참석 투표

피클 앱이 없는 사람(당근마켓·밴드 등)도 **링크만 누르면 이름을 입력해 참석 / 미참석 투표**를 하고 실시간 현황(비율 바 + 명단)을 볼 수 있는 공개 투표 페이지와 API.

## 구성

| 경로 | 무엇 | 어디에 배포 |
| --- | --- | --- |
| `docs/index.html` | 모바일 우선 공개 투표 페이지 (`?p=<poll_id>`) | GitHub Pages (main /docs) |
| `server/app.py` | 투표 API (Flask + SQLite `/tmp/moim_vote.db`) | Render Free Web Service `moim-vote-api` |

- 공개 페이지: https://planbibi77-star.github.io/moim-vote/?p=POLL_ID
- API: https://moim-vote-api.onrender.com

## API

- `GET /healthz` → `{"ok": true}`
- `POST /api/polls` `{ title, date, place, mapUrl, groupName }` → `{ ok, pollId, poll }`
- `GET /api/polls/<poll_id>` → 일정 정보 + `{ yes: [...], no: [...], yesCount, noCount }`
- `POST /api/polls/<poll_id>/vote` `{ name, status: "yes" | "no" }` → 같은 이름은 상태 변경(upsert) 후 최신 현황 반환

## Render 설정

- Runtime: Python
- Root Directory: `server`
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn app:app`
- Plan: Free

> Render 무료 인스턴스는 유휴 시 절전되고, 저장소(`/tmp`)는 재시작 시 비워질 수 있다. 투표는 짧은 기간 열어 두는 모임 참석 확인용이다.
