import os
import json
import urllib.request
import yfinance as yf

SLACK_WEBHOOK_URL = os.environ["SLACK_WEBHOOK_URL"]

def get_ticker_stats(symbol: str):
    ticker = yf.Ticker(symbol)
    hist = ticker.history(period="1y")
    if hist.empty or len(hist) < 2:
        raise ValueError(f"{symbol} 데이터를 불러오지 못했습니다.")

    current = float(hist["Close"].iloc[-1])
    prev = float(hist["Close"].iloc[-2])
    pct_change = ((current - prev) / prev) * 100.0

    high_52w = float(hist["High"].max())
    low_52w = float(hist["Low"].min())
    mid_52w = (high_52w + low_52w) / 2.0
    return current, pct_change, high_52w, low_52w, mid_52w

def diagnose_flow(krw_chg: float, dxy_chg: float, jpy_chg: float, eur_chg: float) -> str:
    # 1. USD/KRW vs DXY 방향 비교 (기본 진단)
    if krw_chg > 0 and dxy_chg > 0:
        main_flow = "달러 강세 주도 (글로벌 달러 상승)"
    elif krw_chg > 0 and dxy_chg <= 0:
        main_flow = "원화 독자 약세 (국내 요인·수급 영향)"
    elif krw_chg < 0 and dxy_chg < 0:
        main_flow = "달러 약세 주도 (글로벌 달러 하락)"
    elif krw_chg < 0 and dxy_chg >= 0:
        main_flow = "원화 독자 강세 (국내 호재·외국인 수급 등)"
    else:
        main_flow = "보합세 (뚜렷한 방향성 없음)"

    # 2. 원/엔(JPY/KRW) + 원/유로(EUR/KRW) 교차 검증
    if krw_chg > 0 and jpy_chg > 0 and eur_chg > 0:
        sub_note = "원/엔·원/유로 모두 상승 → 전반적 원화 약세 확실"
    elif krw_chg < 0 and jpy_chg < 0 and eur_chg < 0:
        sub_note = "원/엔·원/유로 모두 하락 → 전반적 원화 강세 확실"
    elif krw_chg > 0 and jpy_chg <= 0 and eur_chg <= 0:
        sub_note = "원/엔·원/유로 보합/하락 → 달러만의 독자 강세"
    elif krw_chg < 0 and jpy_chg >= 0 and eur_chg >= 0:
        sub_note = "원/엔·원/유로 보합/상승 → 달러만의 독자 약세"
    else:
        sub_note = "엔·유로 방향 엇갈림 → 통화별 개별 요인 혼재"

    return f"{main_flow}\n• *교차 검증(엔·유로):* {sub_note}"

def main():
    # 1. 시장 데이터 수집 (원/달러, 달러 인덱스, 원/엔, 원/유로)
    krw_cur, krw_chg, krw_high, krw_low, krw_mid = get_ticker_stats("KRW=X")
    dxy_cur, dxy_chg, dxy_high, dxy_low, dxy_mid = get_ticker_stats("DX-Y.NYB")
    jpy_cur, jpy_chg, _, _, _ = get_ticker_stats("JPYKRW=X")
    eur_cur, eur_chg, _, _, _ = get_ticker_stats("EURKRW=X")

    # 2. 52주 평균 달러 갭 비율 계산 (중간값 기준 - nan 원천 차단)
    avg_gap_ratio = (dxy_mid / krw_mid) * 100

    # 3. 4대 핵심 지표 계산
    cur_gap_ratio = (dxy_cur / krw_cur) * 100
    fair_rate = (dxy_cur / avg_gap_ratio) * 100
    krw_percentile = ((krw_cur - krw_low) / (krw_high - krw_low)) * 100

    # 4. 매수/매도 판정 로직
    sig_gap = cur_gap_ratio > avg_gap_ratio
    sig_fair = krw_cur < fair_rate
    sig_krw_mid = krw_cur < krw_mid
    sig_dxy_mid = dxy_cur < dxy_mid
    sig_pct = krw_percentile <= 30.0

    buy_count = sum([sig_gap, sig_fair, sig_krw_mid, sig_dxy_mid, sig_pct])
    if buy_count == 5:
        verdict = "🟢 적극 매수 구간 (Strong Buy)"
    elif buy_count >= 3:
        verdict = f"🟡 조건부 분할 매수 구간 ({buy_count}개 매수 / {5 - buy_count}개 주의)"
    elif buy_count == 2:
        verdict = "🟠 관망 및 보유 구간 (Hold)"
    else:
        verdict = "🔴 분할 매도·고점 경계 구간 (Sell)"

    # 5. 오늘의 강약세 진단
    flow_diagnosis = diagnose_flow(krw_chg, dxy_chg, jpy_chg, eur_chg)
    jpy_100 = jpy_cur * 100  # 100엔당 원화로 변환

    # 6. Slack 메시지 포맷팅
    text = f"""*📊 일일 원/달러(USD/KRW) 매수·매도 판정 리포트*
• *현재 환율:* `{krw_cur:,.2f}원` ({krw_chg:+.2f}%) | 52주: {krw_low:,.2f} ~ {krw_high:,.2f}
• *현재 DXY:* `{dxy_cur:,.2f}` ({dxy_chg:+.2f}%) | 52주: {dxy_low:,.2f} ~ {dxy_high:,.2f}
• *원/엔(100엔):* `{jpy_100:,.2f}원` ({jpy_chg:+.2f}%) | *원/유로:* `{eur_cur:,.2f}원` ({eur_chg:+.2f}%)

*🧭 오늘의 흐름 (강·약세 진단):* *{flow_diagnosis}*

*종합 판정 결과:* *{verdict}*
━━━━━━━━━━━━━━━━━━━━
1️⃣ *달러 갭 비율:* `{cur_gap_ratio:.4f}` (평균 `{avg_gap_ratio:.4f}`) → {"🟢 매수" if sig_gap else "🔴 주의"}
2️⃣ *적정 환율:* `{fair_rate:,.2f}원` (괴리 `{krw_cur - fair_rate:+,.2f}원`) → {"🟢 매수" if sig_fair else "🔴 주의"}
3️⃣ *원/달러 중간값:* `{krw_mid:,.2f}원` → {"🟢 매수" if sig_krw_mid else "🔴 주의"}
3️⃣ *DXY 중간값:* `{dxy_mid:,.2f}` → {"🟢 매수" if sig_dxy_mid else "🔴 주의"}
4️⃣ *52주 백분위:* `{krw_percentile:.2f}%` (기준 30% 이하) → {"🟢 매수" if sig_pct else "🟠 보통/고점"}
"""

    payload = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        SLACK_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        print("Slack 전송 완료:", resp.status)

if __name__ == "__main__":
    main()
