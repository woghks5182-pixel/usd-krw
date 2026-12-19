import os
import json
import urllib.request
import yfinance as yf
import pandas as pd

SLACK_WEBHOOK_URL = os.environ["SLACK_WEBHOOK_URL"]

def get_ticker_stats(symbol: str):
    ticker = yf.Ticker(symbol)
    hist = ticker.history(period="1y")
    if hist.empty:
        raise ValueError(f"{symbol} 데이터를 불러오지 못했습니다.")

    current = float(hist["Close"].iloc[-1])
    high_52w = float(hist["High"].max())
    low_52w = float(hist["Low"].min())
    mid_52w = (high_52w + low_52w) / 2.0
    return current, high_52w, low_52w, mid_52w, hist["Close"]

def main():
    # 1. 시장 데이터 수집 (원/달러 환율, DXY 달러 인덱스)
    krw_cur, krw_high, krw_low, krw_mid, krw_series = get_ticker_stats("KRW=X")
    dxy_cur, dxy_high, dxy_low, dxy_mid, dxy_series = get_ticker_stats("DX-Y.NYB")

    # 2. 52주 평균 달러 갭 비율 계산 (타임존 제거 후 순수 날짜 기준 병합)
    krw_s = krw_series.copy()
    dxy_s = dxy_series.copy()
    krw_s.index = krw_s.index.tz_localize(None).normalize()
    dxy_s.index = dxy_s.index.tz_localize(None).normalize()

    df = pd.DataFrame({"krw": krw_s, "dxy": dxy_s}).dropna()
    if df.empty:
        raise ValueError("원/달러와 DXY의 공통 날짜 데이터가 없습니다.")

    avg_gap_ratio = float(((df["dxy"] / df["krw"]) * 100).mean())

    # 3. 4대 핵심 지표 계산
    cur_gap_ratio = (dxy_cur / krw_cur) * 100
    fair_rate = (dxy_cur / avg_gap_ratio) * 100
    krw_percentile = ((krw_cur - krw_low) / (krw_high - krw_low)) * 100

    # 4. 판정 로직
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

    # 5. Slack 메시지 포맷팅
    text = f"""*📊 일일 원/달러(USD/KRW) 매수·매도 판정 리포트*
• *현재 환율:* `{krw_cur:,.2f}원` (52주 범위: {krw_low:,.2f} ~ {krw_high:,.2f})
• *현재 DXY:* `{dxy_cur:,.2f}` (52주 범위: {dxy_low:,.2f} ~ {dxy_high:,.2f})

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
