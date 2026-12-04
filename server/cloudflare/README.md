# BookChive Cloudflare Worker

app.py가 꺼져 있어도 your-domain.example이 동작하는 오프라인 접수함 레이어.

---

## 일상 사용법 (비개발자용)

### your-domain.example이 하는 일

PC가 꺼져 있거나 집 밖에 있어도 your-domain.example에 접속할 수 있습니다.
단, **책 본문**은 PC(app.py)가 켜져 있을 때만 읽을 수 있습니다.
PC가 꺼진 상태에서도 할 수 있는 것은 아래와 같습니다.

| 기능 | PC 꺼짐 | PC 켜짐 |
|---|---|---|
| 책 목록 보기 | ✅ | ✅ |
| 책 본문 읽기 | ❌ (Tunnel 미설정) / ✅ (Tunnel 설정 시) | ✅ |
| 읽기 진행상황 저장 | ✅ | ✅ |
| 새 링크 추가 요청 | ✅ (나중에 처리) | ✅ (즉시 처리) |
| 관리자 페이지 | ❌ | ✅ |

---

### 외부 폰에서 책 본문 읽기 (Cloudflare Tunnel 설정)

기본 상태에서는 PC가 켜져 있어도 **같은 네트워크(집 Wi-Fi)** 에서만 본문을 읽을 수 있습니다.
외부 네트워크(모바일 데이터 등)에서 본문을 읽으려면 Cloudflare Tunnel을 설정하세요.

#### 1회 설정 (최초 1회만)

```bash
# cloudflared 설치 (없으면)
# Windows: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
# 또는: winget install Cloudflare.cloudflared

# Tunnel URL 등록 (터미널에서 실행)
cd <repo>\server\cloudflare
npx wrangler secret put LOCAL_ORIGIN
# 프롬프트가 뜨면 아래 단계에서 얻은 URL 입력
```

#### 매번 사용할 때 (PC에서 app.py 실행 후)

```bash
# 터미널 새 탭에서 실행 (app.py와 별도)
cloudflared tunnel --url http://localhost:8764
```

출력 예시:
```
2026-06-03T... INF +----------------------------+
2026-06-03T... INF |  Your quick Tunnel has been  |
2026-06-03T... INF | https://abc-xyz.trycloudflare.com |
```

이 URL을 `wrangler secret put LOCAL_ORIGIN`에 입력합니다.

> **주의:** `trycloudflare.com` URL은 실행할 때마다 바뀝니다. URL이 바뀌면 시크릿을 다시 등록해야 합니다.
> 고정 URL을 원하면 **Named Tunnel** 방식을 사용하세요 (아래 참고).

#### Named Tunnel으로 URL 고정 (선택 사항)

```bash
# 1. 터널 생성 (최초 1회)
cloudflared tunnel create bookchive

# 2. 설정 파일 생성 (출력된 tunnel ID 사용)
#    경로: %USERPROFILE%\.cloudflared\config.yml
# tunnel: <tunnel-id>
# credentials-file: %USERPROFILE%\.cloudflared\<tunnel-id>.json
# ingress:
#   - service: http://localhost:8764

# 3. DNS 레코드 연결 (your-domain.example 도메인 필요, 서브도메인 권장)
cloudflared tunnel route dns bookchive local.your-domain.example

# 4. 실행
cloudflared tunnel run bookchive

# 5. 시크릿 등록 (최초 1회, URL 고정됨)
npx wrangler secret put LOCAL_ORIGIN
# 입력값: https://local.your-domain.example
```

#### Tunnel 해제

외부 접속이 필요 없을 때 시크릿을 삭제하면 D1 기본 동작으로 돌아갑니다.

```bash
cd <repo>\server\cloudflare
npx wrangler secret delete LOCAL_ORIGIN
```

---

### 읽기 진행상황 동기화

your-domain.example에서 읽은 진행상황은 자동으로 저장됩니다.
PC가 켜지면 PC 앱과 자동으로 동기화됩니다. 별도로 할 일이 없습니다.

---

### 외부에서 새 책 링크 추가하기

집 밖에서 읽고 싶은 글을 발견했을 때:

1. 브라우저에서 **your-domain.example** 접속
2. 하단 **＋ (Add)** 버튼 탭
3. URL 붙여넣기 → **Add** 버튼

> PC가 꺼져 있으면 요청이 대기열에 저장됩니다.
> PC가 켜지면 자동으로 크롤링이 시작됩니다. (대기 시간: PC 재시작 후 수분 이내)

---

### 관리자 페이지 접속

관리자 페이지는 **PC(app.py)가 켜져 있을 때만** 사용할 수 있습니다.

- **로컬**: `http://localhost:8764/admin`
- **외부**: `https://your-domain.example/admin` ← PC 켜져 있을 때만 작동

> your-domain.example/admin에서 흰 화면이 뜨면 PC가 꺼진 것입니다.
> 라이브러리 화면 우측 상단 ⚙️ 아이콘을 눌러도 이동할 수 있습니다.

---

### Browser sign-in (Cloudflare Access)

your-domain.example sits behind Cloudflare Access (Zero Trust). A browser signs in with Google or a one-time PIN
(30-day session); no token or cookie is set by hand. The Worker verifies the `Cf-Access-Jwt-Assertion` header
(`src/access_auth.js`) and accepts it for writes. Required Worker secrets: `ACCESS_TEAM_DOMAIN`, `ACCESS_AUD`.

Machines (app.py sync) cannot do an interactive login, so they send a Cloudflare Access service token
(`CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET` in `.env`) plus `Authorization: Bearer <SYNC_TOKEN>`.

3. 페이지 새로고침

토큰 값은 로컬 PC의 `.env` 파일에서 `CF_SYNC_TOKEN=` 뒤에 있는 값입니다.

> 한 번 등록하면 1년간 유지됩니다. 기기마다 1회씩 설정이 필요합니다.

---

### 문제 해결

**링크를 추가했는데 며칠째 책이 안 생겼어요**

1. PC에서 app.py 실행 여부 확인
2. `http://localhost:8764/admin` → 크롤 탭 → 로그 확인
3. 오류 메시지가 있으면 URL이 지원되지 않는 사이트일 수 있습니다

**your-domain.example에 접속이 안 돼요**

Cloudflare Worker 배포 상태 확인:
- [Cloudflare 대시보드](https://dash.cloudflare.com) → Workers & Pages → bookchive

**진행상황이 PC랑 달라요**

your-domain.example에서 읽은 후 PC app이 꺼져 있었다면, 다음에 PC app을 켤 때 자동 동기화됩니다. 수동으로 강제 동기화하려면 라이브러리 화면에서 새로고침 버튼을 누르세요.

---

## 기술 문서 (개발자용)

### 구조

- **Worker + D1**: 읽기 진행상황, 북마크, 크롤링 큐, fandom/pairing 수정 요청
- **정적 파일**: `web/` 디렉토리 (ASSETS 바인딩 — Workers Static Assets 방식)
- **책 본문**: 로컬 app.py만 서빙 (D1에는 인덱스/메타만 저장)

### 최초 배포 순서

```bash
# 1. wrangler 설치 (없으면)
npm install -g wrangler
wrangler login

# 2. D1 생성 → database_id를 wrangler.toml에 입력
wrangler d1 create bookchive

# 3. 스키마 적용
wrangler d1 execute bookchive --file=schema.sql --remote

# 4. 시크릿 등록 (아무 문자열 32자 이상 권장)
wrangler secret put SYNC_TOKEN

# 5. 로컬 .env 에 동일한 값 추가
echo CF_SYNC_TOKEN=위에서입력한값 >> ../.env

# 6. 배포
wrangler deploy
```

### 일상 배포 순서 (항상 이 순서로)

```powershell
# 프로젝트 루트에서
npm.cmd run typecheck           # 타입 오류 없는지 먼저 확인
npm.cmd run deploy              # 빌드(web/assets/ 재생성) + wrangler deploy 한 번에
python manage.py push-r2        # 변경된 책 R2 업로드 (인덱스 갱신 후)
python manage.py push-r2 --force  # 강제 전체 재업로드 (내용 변경 시)
```

> `npm run deploy` = `npm run build` + `wrangler deploy -c cloudflare/wrangler.toml`
> `npm run build` 없이 `wrangler deploy`만 하면 **이전 빌드 파일**이 배포됩니다.

### DNS 설정

your-domain.example → Cloudflare Workers (Cloudflare 대시보드 → Workers & Pages → bookchive → Routes)

### 인증

- **GET 요청**: 토큰 불필요 (목록 조회, 상태 읽기)
- **POST/DELETE writes**: `Authorization: Bearer <SYNC_TOKEN>` (machines) or a valid Cloudflare Access JWT (browsers)

### 큐 상태 흐름

```
pending       → D1에 저장됨 (앱 꺼진 상태에서 추가)
picked_up     → app.py 시작 시 links.txt에 추가됨 (크롤링 대기)
done          → 크롤링 성공 후 mark_queue_done 호출 시
```

### 로컬 .env 필요 변수

```
CF_SYNC_TOKEN=<SYNC_TOKEN과 동일>
CF_WORKER_URL=https://your-domain.example   # 기본값, 바꿀 필요 없음
```

### Worker 시크릿 목록

| 시크릿 | 필수 | 설명 |
|---|---|---|
| `SYNC_TOKEN` | ✅ 필수 | 쓰기 API 인증 토큰. `wrangler secret put SYNC_TOKEN` |
| `LOCAL_ORIGIN` | 선택 | Cloudflare Tunnel URL. 설정 시 모든 `/api/` 요청을 로컬 app.py로 프록시. 예: `https://abc.trycloudflare.com` |

`LOCAL_ORIGIN` 동작:
- 설정됨 + Tunnel 실행 중: your-domain.example에서 책 본문 읽기 가능 (외부 네트워크 포함)
- 설정됨 + Tunnel 중지: 프록시 실패 → R2 캐시 확인 → D1 fallback
- 미설정: R2 캐시 확인 → D1 기본 동작 (책 목록 OK, 미캐시 본문은 offline)

---

### R2 본문 캐시 설정

한 번 읽은 책은 R2에 자동 캐시됩니다. 이후 랩탑이 꺼져 있어도 재독 가능합니다.

#### 최초 설정 (1회)

```bash
# 1. R2 버킷 생성
cd cloudflare
npx wrangler r2 bucket create bookchive-books

# 2. 배포 (wrangler.toml에 R2 바인딩이 이미 포함됨)
npx wrangler deploy
```

#### 캐시 동작 흐름

```
첫 읽기 (랩탑 ON):
  R2 miss → LOCAL_ORIGIN 프록시 → 응답 반환 + R2 백그라운드 저장

재독 (랩탑 OFF):
  R2 hit → 즉시 반환 ✅

미캐시 책 (랩탑 OFF):
  R2 miss → proxy 실패 → offline:true ❌
```

#### 캐시 강제 갱신 (재크롤 후 내용 변경된 경우)

```bash
# 특정 책 캐시 삭제
curl -X POST https://your-domain.example/api/r2/purge \
  -H "Authorization: Bearer <SYNC_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"id": "[작가] 제목.txt"}'

# 전체 캐시 초기화
curl -X POST https://your-domain.example/api/r2/purge \
  -H "Authorization: Bearer <SYNC_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"all": true}'

# 또는 브라우저 URL에 ?refresh=1 추가 (한 권만 재캐시)
# /reader/api/book?id=...&refresh=1
```

#### 용량 확인

```bash
npx wrangler r2 bucket list
# 무료 티어: 10GB / 읽기 1천만 회/월
# 한국 소설 txt 기준 수백 권 = 수백 MB 이내
```
